"""Connect a Twilio account to a deployed ScamSpar.

  python scripts/setup_twilio.py --check                 show what is and isn't ready; changes nothing
  python scripts/setup_twilio.py --number +15551234567   point that number at PUBLIC_HOST and turn on browser calls

Reads .env (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, PUBLIC_HOST). The second form changes the number's
voice webhook, creates a TwiML App and an API key if .env has none, and saves their IDs to .env.
"""
import argparse
import os
import sys
import urllib.request
from pathlib import Path

from dotenv import load_dotenv, set_key
from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

ENV = Path(__file__).parent.parent / ".env"


def healthy(host: str) -> bool:
    try:
        with urllib.request.urlopen(f"https://{host}/health", timeout=10) as r:
            return r.status == 200
    except OSError:
        return False


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--number", help="a number you own, like +15551234567")
    a = p.parse_args()

    load_dotenv(ENV)
    needed = ("ANTHROPIC_API_KEY", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "PUBLIC_HOST")
    missing = [k for k in needed if not os.getenv(k)]
    if missing:
        print("Missing from .env:", ", ".join(missing))
        return 1

    host = os.environ["PUBLIC_HOST"].removeprefix("https://").rstrip("/")
    voice_url = f"https://{host}/voice"
    client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"])
    try:
        account = client.api.accounts(client.account_sid).fetch()
        numbers = client.incoming_phone_numbers.list()
    except TwilioRestException as e:
        print(f"Twilio refused the account details: {e.msg}")
        return 1

    if a.check:
        print(f"Account: {account.status}, {account.type}" + ("" if account.type == "Full" else
              "  <- trial accounts can't use Conversation Relay"))
        for n in numbers:
            print(f"Number {n.phone_number}: " + ("ready" if n.voice_url == voice_url else f"rings {n.voice_url or 'nothing'}"))
        if not numbers:
            print("Number: none yet. Buy one in the Twilio Console.")
        browser = all(os.getenv(k) for k in ("TWILIO_APP_SID", "TWILIO_API_KEY_SID", "TWILIO_API_KEY_SECRET"))
        print("Browser calls:", "configured" if browser else "not set up")
        print(f"Server https://{host}/health:", "ok" if healthy(host) else "not answering")
        return 0

    number = next((n for n in numbers if n.phone_number == a.number), None)
    if number is None:
        print(f"{a.number} isn't in this account. It has: {', '.join(n.phone_number for n in numbers) or 'no numbers'}")
        return 1
    if number.voice_url and number.voice_url != voice_url:
        print(f"Replacing this number's current webhook: {number.voice_url}")
    number.update(voice_url=voice_url, voice_method="POST")
    print(f"{a.number} now rings ScamSpar.")
    set_key(ENV, "PHONE_NUMBER", a.number)

    if os.getenv("TWILIO_APP_SID"):
        client.applications(os.environ["TWILIO_APP_SID"]).update(voice_url=voice_url, voice_method="POST")
    else:
        app = client.applications.create(friendly_name="ScamSpar web", voice_url=voice_url, voice_method="POST")
        set_key(ENV, "TWILIO_APP_SID", app.sid)
    if not (os.getenv("TWILIO_API_KEY_SID") and os.getenv("TWILIO_API_KEY_SECRET")):
        key = client.new_keys.create(friendly_name="ScamSpar web")
        set_key(ENV, "TWILIO_API_KEY_SID", key.sid)
        set_key(ENV, "TWILIO_API_KEY_SECRET", key.secret)
    ENV.chmod(0o600)
    print("Browser calls are configured in .env. Copy the new values to your host and restart it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
