"""HTTP and WebSocket endpoints for Twilio."""
import asyncio
import json
import logging
import secrets
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import quoteattr

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from twilio.jwt.access_token import AccessToken
from twilio.jwt.access_token.grants import VoiceGrant
from twilio.request_validator import RequestValidator

from .brain import Brain, ClaudeBrain
from . import prompts
from .config import Settings
from .limits import DailyLimit
from .scenarios import BY_KEY, SCENARIOS
from .session import Session
from .watch import Watches

log = logging.getLogger("scamspar.server")
RECONNECT_GRACE = 20  # seconds to keep a call's state after its socket drops
TOKEN_SECONDS = 600
WEB = Path(__file__).parent.parent / "web"
TWILIO_WEB = "https://*.twilio.com wss://*.twilio.com https://media.twiliocdn.com"
SECURITY_HEADERS = {
    "Content-Security-Policy": f"default-src 'self'; connect-src 'self' {TWILIO_WEB}; "
                               f"media-src 'self' mediastream: blob: {TWILIO_WEB}; "
                               "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}

HINTS = ("surprise me,bank,family emergency,parcel,tech support,tax office,mobile money,investment,romance,"
         "job offer,prize,power company,boss,I'm hanging up,stop the scene,again,another,Alex Morgan")


def twiml(settings: Settings, mode: str, scenario: str = "", watch: str = "") -> str:
    greeting = Session(None, settings, mode, first=BY_KEY.get(scenario)).greeting
    attrs = {
        "url": f"wss://{settings.public_host}/ws",
        "welcomeGreeting": greeting,
        "language": "en-US",
        "ttsProvider": "ElevenLabs",
        "voice": settings.engine_voice(settings.decoy_voice if mode == "decoy" else settings.coach_voice),
        "transcriptionProvider": "Deepgram",
        "speechModel": "nova-3-general",
        "hints": HINTS,
        "interruptible": "any",
        "turnDetection": "true",
        "ignoreBackchannel": "true",
        "echoPromptFiltering": "true",
        "dtmfDetection": "true",
        "applicationReconnect": "true",
    }
    params = {"mode": mode, "scenario": scenario, "watch": watch}
    rendered_params = "".join(f"<Parameter name={quoteattr(k)} value={quoteattr(v)}/>" for k, v in params.items() if v)
    rendered = " ".join(f"{k}={quoteattr(v)}" for k, v in attrs.items())
    return (f'<?xml version="1.0" encoding="UTF-8"?><Response><Connect><ConversationRelay {rendered}>'
            f'{rendered_params}</ConversationRelay></Connect></Response>')


def create_app(settings: Settings | None = None, brain: Brain | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    if not settings.allow_unsigned and not (settings.twilio_auth_token and settings.public_host):
        raise RuntimeError("Set TWILIO_AUTH_TOKEN and PUBLIC_HOST (or ALLOW_UNSIGNED=true for local testing only).")
    brain = brain or ClaudeBrain(settings.model)
    validator = RequestValidator(settings.twilio_auth_token)
    sessions: dict[str, Session] = {}
    calls = DailyLimit(settings.max_calls_per_caller, settings.max_calls_per_day)
    tokens = DailyLimit(settings.max_calls_per_caller, settings.max_calls_per_day * 2)
    watches = Watches()
    app = FastAPI(title="ScamSpar", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.sessions = sessions

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    def signed(urls: list[str], params: dict, signature: str) -> bool:
        return settings.allow_unsigned or any(validator.validate(u, params, signature) for u in urls)

    async def answer(request: Request, mode: str) -> Response:
        form = dict(await request.form())
        url = f"https://{settings.public_host}{request.url.path}"
        if not signed([url], form, request.headers.get("X-Twilio-Signature", "")):
            return Response("Invalid signature", status_code=403)
        if len(sessions) >= settings.max_concurrent_calls:
            busy = "Sorry, every line is busy at the moment. Please ring back in a few minutes."
            return Response(f"<Response><Say>{busy}</Say></Response>", media_type="application/xml")
        caller = str(form.get("From", ""))
        if not calls.allow(caller if any(ch.isdigit() for ch in caller) else ""):
            log.warning("daily limit reached")
            return Response(f"<Response><Say>{prompts.LIMIT_REACHED}</Say></Response>", media_type="application/xml")
        scenario = watch = ""
        if caller.startswith("client:"):  # from our web page, which may choose the scam and show captions
            scenario = str(form.get("scenario", "")) if form.get("scenario") in BY_KEY else ""
            watch = str(form.get("watch", "")) if watches.get(str(form.get("watch", ""))) else ""
        return Response(twiml(settings, mode, scenario, watch), media_type="application/xml")

    @app.get("/", include_in_schema=False)
    async def page():
        return FileResponse(WEB / "index.html")

    @app.get("/api/info")
    async def info():
        return {"phone": settings.phone_number, "browser_calls": settings.browser_calls,
                "scams": [{"key": s.key, "title": s.title, "who": s.role, "giveaway": s.giveaway}
                          for s in SCENARIOS]}

    def client_ip(request: Request) -> str:
        # The last address is the one our own proxy added. Earlier ones can be made up by the visitor.
        forwarded = request.headers.get(settings.client_ip_header, "").split(",")[-1].strip()
        return forwarded or (request.client.host if request.client else "")

    @app.post("/api/token")
    async def token(request: Request):
        """A short-lived pass that lets this page ring ScamSpar, and nothing else."""
        if not settings.browser_calls:
            return JSONResponse({"error": "Calling from the browser isn't set up here."}, 404)
        origin = urlsplit(request.headers.get("origin", "")).netloc
        if not settings.allow_unsigned and origin != settings.public_host:
            return JSONResponse({"error": "Please use the ScamSpar page."}, 403)
        if not tokens.allow(client_ip(request)):
            return JSONResponse({"error": "That's the practice limit for today. Please come back tomorrow."}, 429)
        jwt = AccessToken(settings.twilio_account_sid, settings.twilio_api_key_sid, settings.twilio_api_key_secret,
                          identity=f"web-{secrets.token_hex(8)}", ttl=TOKEN_SECONDS)
        jwt.add_grant(VoiceGrant(outgoing_application_sid=settings.twilio_app_sid, incoming_allow=False))
        return JSONResponse({"token": jwt.to_jwt(), "watch": watches.create()}, headers={"Cache-Control": "no-store"})

    @app.websocket("/watch/{key}")
    async def watch_call(ws: WebSocket, key: str):
        watch = watches.get(key)
        if watch is None or watch.watching:
            return await ws.close(code=1008)
        watch.watching = True
        await ws.accept()
        left = asyncio.create_task(ws.receive())
        try:
            while True:
                event = asyncio.create_task(watch.queue.get())
                await asyncio.wait({event, left}, return_when=asyncio.FIRST_COMPLETED)
                if left.done():
                    event.cancel()
                    break
                await ws.send_text(json.dumps(event.result()))
                if event.result()["type"] == "closed":
                    await ws.close()
                    break
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            left.cancel()
            watches.drop(key)

    @app.get("/health")
    async def health():
        return {"ok": True, "calls": len(sessions)}

    @app.post("/voice")
    async def voice(request: Request):
        return await answer(request, "practice")

    @app.post("/decoy")
    async def decoy(request: Request):
        if not settings.decoy_enabled:
            return Response(status_code=404)
        return await answer(request, "decoy")

    async def forget_later(sid: str, session: Session, send) -> None:
        await asyncio.sleep(RECONNECT_GRACE)
        if session.send is send and sessions.get(sid) is session:
            sessions.pop(sid).close()

    @app.websocket("/ws")
    async def relay(ws: WebSocket):
        urls = [f"wss://{settings.public_host}/ws", f"https://{settings.public_host}/ws"]
        if not signed(urls, {}, ws.headers.get("X-Twilio-Signature", "")):
            return await ws.close(code=1008)
        await ws.accept()
        sid, session = None, None

        async def send(message: dict) -> None:
            await ws.send_text(json.dumps(message))

        try:
            while True:
                try:
                    event = json.loads(await ws.receive_text())
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("type") == "setup":
                    sid = str(event.get("sessionId", ""))
                    session = sessions.get(sid)
                    if session is not None:
                        session.send = send
                        session._watch_silence(0)
                    else:
                        params = event.get("customParameters") or {}
                        mode, watch = params.get("mode"), watches.get(params.get("watch"))
                        mode = "decoy" if mode == "decoy" and settings.decoy_enabled else "practice"
                        session = sessions[sid] = Session(
                            brain, settings, mode, first=BY_KEY.get(params.get("scenario", "")),
                            publish=watch.publish if watch else None)
                        if watch:
                            watch.calls += 1
                        log.info("call started mode=%s web=%s", mode, bool(watch))
                        session.send = send
                        session.begin_call()
                elif session:
                    await session.handle(event)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            if session and session.send is send:
                session.disconnected()
                lat = sorted(session.latencies_ms)
                log.info("socket closed mode=%s turns=%d first_token_ms_median=%s",
                         session.mode, session.turn, lat[len(lat) // 2] if lat else "n/a")
                if session.ended:
                    sessions.pop(sid, None)
                    session.close()
                else:
                    cleanup = asyncio.create_task(forget_later(sid, session, send))
                    app.state.cleanup = cleanup

    app.mount("/web", StaticFiles(directory=WEB), name="web")
    return app
