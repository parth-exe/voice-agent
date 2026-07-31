"""
Call your phone number directly. This initiates the link between Twilio & FastAPI server. 
Phone number MUST be in the verified list in your Twilio settings.

Created by Parth
"""
import os
from dotenv import load_dotenv
from twilio.rest import Client

load_dotenv()

ACCOUNT_SID = os.environ["TWILIO_ACCOUNT_SID"]
AUTH_TOKEN = os.environ["TWILIO_AUTH_TOKEN"]
TWILIO_NUMBER = os.environ["TWILIO_PHONE_NUMBER"]   

YOUR_PHONE_NUMBER = os.environ.get("VERIFIED_PHONE_NUMBER")  # Set this in your .env file 
NGROK_URL = os.environ.get("NGROK_URL")  # Set this in your .env file

client = Client(ACCOUNT_SID, AUTH_TOKEN)

call = client.calls.create(
    to=YOUR_PHONE_NUMBER,
    from_=TWILIO_NUMBER,
    url=f"{NGROK_URL}/incoming-call",  
)

print(f"Call started: {call.sid}")
print("Your phone should ring shortly.")