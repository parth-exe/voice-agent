# AI voice agent (Twilio + Groq + Deepgram)



## 1. Install dependencies

```bash
python3 -m venv .venv
source venv/bin/activate
pip install -r requirements.txt
```

## 2. Set API keys

```bash
cp .env.example .env
```

Fill in:
- `GROQ_API_KEY` — from console.groq.com
- `DEEPGRAM_API_KEY` — from console.deepgram.com
- `TWILIO SID` - from console.twilio.com
- `TWILIO_AUTH_TOKEN` - from console.twilio.com
- `TWILIO_PHONE_NUMBER`- from console.twilio.com
- `VERIFIED_PHONE_NUMBER` - your own number added to console.twilio.com/us1/develop/phone-numbers/manage/verified
- `NGROK_URL` - from running the commands below
## 3. Run the server

```bash
uvicorn main:app --host 0.0.0.0 --port 8000
```

## 4. Expose it to the internet

Twilio needs to reach your server, so tunnel it using ngrok or your own cloud instance:

```bash
ngrok http 8000
```

Copy the `https://xxxx.ngrok-free.app` URL it gives you.

## 5. Configure your Twilio number

1. Buy/use a Twilio phone number (Console -> Phone Numbers).
2. Under that number's config, "A call comes in" -> Webhook ->
   `https://xxxx.ngrok-free.app/incoming-call`, HTTP method `POST`.
3. Save.

## 6. Call it / Run call_number.py

Dial the number or run call_number.py file

