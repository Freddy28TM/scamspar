"""Settings, all from environment variables (see .env.example)."""
import os
from dataclasses import dataclass


def _flag(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    public_host: str = ""            # e.g. my-app.example.com, no scheme
    twilio_auth_token: str = ""
    allow_unsigned: bool = False     # local development only
    model: str = "claude-haiku-5-5"
    decoy_enabled: bool = False
    max_call_seconds: int = 600
    max_concurrent_calls: int = 10
    max_calls_per_day: int = 150
    max_calls_per_caller: int = 12   # per day, by phone number or web address
    client_ip_header: str = "x-forwarded-for"
    phone_number: str = ""           # shown on the web page
    # Only needed to ring from the web page. scripts/setup_twilio.py creates them.
    twilio_account_sid: str = ""
    twilio_api_key_sid: str = ""
    twilio_api_key_secret: str = ""
    twilio_app_sid: str = ""
    coach_voice: str = "UgBBYS2sOqTuMpoF3BR0"      # Twilio's en-US default
    expressive_voices: bool = True   # ElevenLabs v4, which performs the director's delivery notes
    decoy_voice: str = "9Ft9sm9dzvprPILZmLJl"      # Twilio's en-AU default

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        host = os.getenv("PUBLIC_HOST", "").strip()
        host = host.removeprefix("https://").removeprefix("wss://").rstrip("/")
        return cls(
            public_host=host,
            twilio_auth_token=os.getenv("TWILIO_AUTH_TOKEN", ""),
            allow_unsigned=_flag("ALLOW_UNSIGNED"),
            model=os.getenv("CLAUDE_MODEL") or d.model,
            decoy_enabled=_flag("DECOY_ENABLED"),
            max_call_seconds=int(os.getenv("MAX_CALL_SECONDS") or d.max_call_seconds),
            max_concurrent_calls=int(os.getenv("MAX_CONCURRENT_CALLS") or d.max_concurrent_calls),
            max_calls_per_day=int(os.getenv("MAX_CALLS_PER_DAY") or d.max_calls_per_day),
            max_calls_per_caller=int(os.getenv("MAX_CALLS_PER_CALLER") or d.max_calls_per_caller),
            client_ip_header=(os.getenv("CLIENT_IP_HEADER") or d.client_ip_header).lower(),
            phone_number=os.getenv("PHONE_NUMBER", "").strip(),
            twilio_account_sid=os.getenv("TWILIO_ACCOUNT_SID", ""),
            twilio_api_key_sid=os.getenv("TWILIO_API_KEY_SID", ""),
            twilio_api_key_secret=os.getenv("TWILIO_API_KEY_SECRET", ""),
            twilio_app_sid=os.getenv("TWILIO_APP_SID", ""),
            coach_voice=os.getenv("COACH_VOICE") or d.coach_voice,
            expressive_voices=_flag("EXPRESSIVE_VOICES", d.expressive_voices),
            decoy_voice=os.getenv("DECOY_VOICE") or d.decoy_voice,
        )

    @property
    def browser_calls(self) -> bool:
        return all((self.twilio_account_sid, self.twilio_api_key_sid, self.twilio_api_key_secret, self.twilio_app_sid))

    def engine_voice(self, voice: str) -> str:
        return f"{voice}-v4" if self.expressive_voices and "-" not in voice else voice
