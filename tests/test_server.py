import json
import xml.etree.ElementTree as ET

import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

from app.brain import ScriptedBrain
from app.config import Settings
from app.limits import DailyLimit
from app.server import create_app

HOST, TOKEN = "demo.example.com", "test-token"
SETTINGS = Settings(public_host=HOST, twilio_auth_token=TOKEN)


def client(**kw):
    return TestClient(create_app(Settings(**{**SETTINGS.__dict__, **kw}), ScriptedBrain()))


def sign(url, params=None):
    return {"X-Twilio-Signature": RequestValidator(TOKEN).compute_signature(url, params or {})}


def test_refuses_to_start_without_a_token():
    with pytest.raises(RuntimeError):
        create_app(Settings(), ScriptedBrain())


def test_voice_twiml_and_signature():
    c, form = client(), {"CallSid": "CA1", "From": "+15550100"}
    assert c.post("/voice", data=form).status_code == 403
    r = c.post("/voice", data=form, headers=sign(f"https://{HOST}/voice", form))
    relay = ET.fromstring(r.text).find("Connect/ConversationRelay")
    assert relay.get("url") == f"wss://{HOST}/ws" and relay.get("turnDetection") == "true"
    assert relay.find("Parameter").get("value") == "practice"


def test_decoy_is_off_by_default():
    h = sign(f"https://{HOST}/decoy")
    assert client().post("/decoy", headers=h).status_code == 404
    assert "kettle" in client(decoy_enabled=True).post("/decoy", headers=h).text


def test_busy_line():
    r = client(max_concurrent_calls=0).post("/voice", headers=sign(f"https://{HOST}/voice"))
    assert "busy" in r.text and "ConversationRelay" not in r.text


def test_unsigned_socket_is_rejected():
    with pytest.raises(WebSocketDisconnect):
        with client().websocket_connect("/ws"):
            pass


def read_until(ws, needle):
    said = ""
    while needle not in said:
        m = json.loads(ws.receive_text())
        said += m.get("token", "")
    return said


def test_call_over_socket_survives_a_reconnect():
    c, h = client(), sign(f"wss://{HOST}/ws")
    setup = {"type": "setup", "sessionId": "VX1", "customParameters": {"mode": "practice"}}
    with c:
        with c.websocket_connect("/ws", headers=h) as ws:
            ws.send_text(json.dumps(setup))
            ws.send_text("not json")
            ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "bank", "last": True}))
            read_until(ws, "authorise that?")
        with c.websocket_connect("/ws", headers=h) as ws:
            ws.send_text(json.dumps({**setup, "connectionType": "reconnect"}))
            ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "goodbye", "last": True}))
            read_until(ws, "the scene is over")


WEB = dict(twilio_account_sid="AC1", twilio_api_key_sid="SK1", twilio_api_key_secret="s" * 32, twilio_app_sid="AP1",
           phone_number="+1 555 010 0000")


def ring(c, **form):
    return c.post("/voice", data=form, headers=sign(f"https://{HOST}/voice", form)).text


def test_daily_limits_by_caller_and_overall():
    c = client(max_calls_per_caller=2, max_calls_per_day=4)
    a = {"From": "+15550100"}
    assert ["ConversationRelay" in ring(c, **a) for _ in range(3)] == [True, True, False]
    assert "ConversationRelay" in ring(c, From="anonymous")
    assert "ConversationRelay" in ring(c, From="anonymous")   # withheld numbers share only the overall limit
    assert "practice limit" in ring(c, From="+15550199")


def test_limits_do_not_keep_phone_numbers():
    limit = DailyLimit(5, 5)
    limit.allow("+15550100")
    assert "5550100" not in repr(vars(limit))


def test_page_and_info():
    c = client(**WEB)
    r = c.get("/")
    assert "Practise hanging up" in r.text and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    info = c.get("/api/info").json()
    assert info["browser_calls"] and info["phone"] == WEB["phone_number"] and len(info["scams"]) == 12
    assert not client().get("/api/info").json()["browser_calls"]
    for path in ("app.js", "style.css", "icon.svg", "twilio-voice-2.19.2.min.js"):
        assert c.get(f"/web/{path}").status_code == 200


def test_token_is_only_for_our_page_and_is_limited():
    c, ours = client(**WEB, max_calls_per_caller=1), {"Origin": f"https://{HOST}"}
    assert c.post("/api/token").status_code == 403
    assert c.post("/api/token", headers={"Origin": "https://evil.example"}).status_code == 403
    body = c.post("/api/token", headers={**ours, "X-Forwarded-For": "1.1.1.1, 9.9.9.9"}).json()
    claims = jwt.decode(body["token"], options={"verify_signature": False})
    assert claims["grants"]["voice"]["outgoing"]["application_sid"] == "AP1"
    # Inventing an earlier address does not get around the limit.
    assert c.post("/api/token", headers={**ours, "X-Forwarded-For": "2.2.2.2, 9.9.9.9"}).status_code == 429
    assert client().post("/api/token", headers=ours).status_code == 404


def test_web_call_picks_the_scam_and_streams_captions():
    c = client(**WEB)
    with c:
        key = c.post("/api/token", headers={"Origin": f"https://{HOST}"}).json()["watch"]
        xml = ring(c, From="client:web-1", scenario="tax", watch=key)
        params = {p.get("name"): p.get("value") for p in ET.fromstring(xml).iter("Parameter")}
        assert params == {"mode": "practice", "scenario": "tax", "watch": key}
        with c.websocket_connect(f"/watch/{key}") as page:
            with pytest.raises(WebSocketDisconnect):
                with c.websocket_connect(f"/watch/{key}") as second:
                    second.receive_text()
            with c.websocket_connect("/ws", headers=sign(f"wss://{HOST}/ws")) as ws:
                ws.send_text(json.dumps({"type": "setup", "sessionId": "VX2", "customParameters": params}))
                read_until(ws, "able to talk?")
                ws.send_text(json.dumps({"type": "dtmf", "digit": "#"}))
                read_until(ws, "the scene is over")
                events = []
                while not events or events[-1]["type"] != "report":
                    events.append(json.loads(page.receive_text()))
        assert events[0]["who"] == "coach" and events[-1]["outcome"] == "hung_up"


def test_phone_callers_cannot_inject_page_options():
    xml = ring(client(), From="+15550100", scenario="tax", watch="x")
    assert [p.get("name") for p in ET.fromstring(xml).iter("Parameter")] == ["mode"]
