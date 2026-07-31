"""
A simple FastAPI app creates a voice agent that uses -
1) Twilio Voice fo SIP Trunking and media streaming to FastAPI backend server.
2) Groq Whisper STT for speech-to-text transcription.
3) Groq LLM for generating a concise reply.
4) Deepgram TTS for text-to-speech synthesis.
5) Ngrok for exposing the local FastAPI server to the public internet.

TwiML is used to initiate the media stream from Twilio to FastAPI server. It uses XML tags like <Connect> and <Stream> to establish the connection which is Bi-directional.
Twilio sends audio frames to FastAPI and FastAPI sends audio frames back to Twilio.

This code utilises a simple VAD to detect speech, PCM16 conversion to measure loudness using Root Mean Squared (RMS).

File format for telephony is MuLaw @ 8kHz.

Context history is maintained in-memory for the duration of call. Can be substituted with a database like MongoDB, SQL based, etc.

Created by Parth 
"""
import os
import json
import base64
import audioop
import asyncio
import io
import wave
import logging

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import PlainTextResponse
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("voice-agent")

GROQ_API_KEY = os.environ["GROQ_API_KEY"]
DEEPGRAM_API_KEY = os.environ["DEEPGRAM_API_KEY"]

groq_client = Groq(api_key=GROQ_API_KEY)

app = FastAPI()

SAMPLE_RATE = 8000         
FRAME_BYTES = 160           # 20ms of mulaw audio = 160 bytes (1 byte/sample @ 8kHz)
SILENCE_RMS_THRESHOLD = 400
SILENCE_MS_TO_END_TURN = 700
MIN_SPEECH_MS = 300
SYSTEM_PROMPT = (
    "You are a helpful, concise voice assistant on a phone call. Your name is Parth"
    "Keep replies short (1-3 sentences) since this is spoken audio, not text. "
)

GREETING_TEXT = "Hi, thanks for calling! How can I help you today?"

class CallState:
    """Call Tracker"""

    def __init__(self, stream_sid: str):
        self.stream_sid = stream_sid
        self.audio_buffer = bytearray()   
        self.silence_ms = 0
        self.speech_ms = 0
        self.is_speaking = False
        self.history = [{"role": "system", "content": SYSTEM_PROMPT}]


@app.post("/incoming-call")
async def incoming_call(request: Request):
    """Webhook for incoming call"""
    host = request.headers.get("host")
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <Response>
        <Connect>
            <Stream url="wss://{host}/media-stream" />
        </Connect>
    </Response>"""
    return PlainTextResponse(content=twiml, media_type="application/xml")


@app.websocket("/media-stream")
async def media_stream(ws: WebSocket):
    await ws.accept()
    state: CallState | None = None

    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            event = msg.get("event")

            if event == "start":
                stream_sid = msg["start"]["streamSid"]
                state = CallState(stream_sid)
                asyncio.create_task(send_greeting(ws, state))

                log.info("Call started: %s", stream_sid)

            elif event == "media" and state is not None:
                await handle_audio_frame(ws, state, msg["media"]["payload"])

            elif event == "stop":
                log.info("Call ended: %s", state.stream_sid if state else "?")
                break

    except WebSocketDisconnect:
        log.info("WebSocket disconnected")


async def handle_audio_frame(ws: WebSocket, state: CallState, payload_b64: str):
    """Process 20ms of mulaw audio"""
    mulaw_chunk = base64.b64decode(payload_b64)

    # Convert to linear PCM16 just to measure loudness (VAD). 
    pcm_chunk = audioop.ulaw2lin(mulaw_chunk, 2)
    rms = audioop.rms(pcm_chunk, 2)

    frame_ms = 20  # Twilio sends 20ms frames

    if rms > SILENCE_RMS_THRESHOLD:
        # speech detected
        state.is_speaking = True
        state.silence_ms = 0
        state.speech_ms += frame_ms
        state.audio_buffer.extend(mulaw_chunk)
    else:
        if state.is_speaking:
            state.silence_ms += frame_ms
            state.audio_buffer.extend(mulaw_chunk)  

            if (
                state.silence_ms >= SILENCE_MS_TO_END_TURN
                and state.speech_ms >= MIN_SPEECH_MS
            ):
                buffer_copy = bytes(state.audio_buffer)
                state.audio_buffer.clear()
                state.is_speaking = False
                state.silence_ms = 0
                state.speech_ms = 0
                asyncio.create_task(process_turn(ws, state, buffer_copy))
                

async def send_greeting(ws: WebSocket, state: CallState):
    """Greeting synthesis"""
    try:
        greeting_audio = await synthesize_speech(GREETING_TEXT)
        await send_audio_to_twilio(ws, state.stream_sid, greeting_audio)
        state.history.append({"role": "assistant", "content": GREETING_TEXT})
    except Exception:
        log.exception("Error sending greeting")


async def process_turn(ws: WebSocket, state: CallState, mulaw_audio: bytes):
    """Transcribe -> think -> speak."""
    try:
        user_text = await transcribe(mulaw_audio)
        if not user_text.strip():
            return
        log.info("User said: %s", user_text)

        state.history.append({"role": "user", "content": user_text})
        reply_text = await generate_reply(state.history)
        state.history.append({"role": "assistant", "content": reply_text})
        log.info("Agent replies: %s", reply_text)

        reply_audio_mulaw = await synthesize_speech(reply_text)
        await send_audio_to_twilio(ws, state.stream_sid, reply_audio_mulaw)

    except Exception:
        log.exception("Error processing turn")


async def transcribe(mulaw_audio: bytes) -> str:
    """Groq Whisper STT"""
    # GROQ DOES NOT ACCEPT MULAW DIRECTLY, hence we convert MuLaw -> PCM16 -> WAV
    pcm16 = audioop.ulaw2lin(mulaw_audio, 2)

    wav_buffer = io.BytesIO()
    with wave.open(wav_buffer, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm16)
    wav_buffer.seek(0)

    def _call_groq():
        return groq_client.audio.transcriptions.create(
            file=("turn.wav", wav_buffer.read()),
            model="whisper-large-v3-turbo",
        )

    result = await asyncio.to_thread(_call_groq)
    return result.text


async def generate_reply(history: list[dict]) -> str:
    def _call_groq():
        completion = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=history,
        )
        return completion.choices[0].message.content

    return await asyncio.to_thread(_call_groq)


async def synthesize_speech(text: str) -> bytes:
    """Deepgram TTS"""
    url = (
        "https://api.deepgram.com/v1/speak"
        "?model=aura-2-thalia-en&encoding=mulaw&sample_rate=8000&container=none"
    )
    headers = {
        "Authorization": f"Token {DEEPGRAM_API_KEY}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient() as client:
        resp = await client.post(url, headers=headers, json={"text": text}, timeout=30)
        resp.raise_for_status()
        return resp.content


async def send_audio_to_twilio(ws: WebSocket, stream_sid: str, mulaw_audio: bytes):
    """Push audio back to Twilio"""
    for i in range(0, len(mulaw_audio), FRAME_BYTES):
        chunk = mulaw_audio[i : i + FRAME_BYTES]
        payload_b64 = base64.b64encode(chunk).decode("ascii")
        await ws.send_text(json.dumps({
            "event": "media",
            "streamSid": stream_sid,
            "media": {"payload": payload_b64},
        }))
        await asyncio.sleep(0.02)

    await ws.send_text(json.dumps({
        "event": "mark",
        "streamSid": stream_sid,
        "mark": {"name": "reply-complete"},
    }))