"""Checks the exact requests sent to Claude, against a stubbed API."""
import asyncio
import json

import anthropic
import httpx2
import pytest

from app import prompts
from app.brain import ClaudeBrain, Refused


def brain(handler):
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return ClaudeBrain("claude-haiku-5-5", anthropic.AsyncAnthropic(api_key="test", http_client=http, max_retries=0))


def sse(stop):
    usage = {"input_tokens": 1, "output_tokens": 1}
    events = [
        {"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "content": [],
         "model": "claude-haiku-5-5", "stop_reason": None, "stop_sequence": None, "usage": usage}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hello "}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "there"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": usage},
        {"type": "message_stop"}]
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)


def test_reply_streams_and_sends_the_note_last():
    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        return sse("end_turn")

    async def go():
        b = brain(handler)
        return [t async for t in b.reply("sys", [{"role": "user", "content": "hi"}], "note")]

    assert asyncio.run(go()) == ["Hello ", "there"]
    assert seen["messages"][-1] == {"role": "system", "content": "note"}
    assert seen["thinking"] == {"type": "disabled"} and "temperature" not in seen


def test_refusal_is_raised():
    async def go():
        async for _ in brain(lambda r: sse("refusal")).reply("s", [{"role": "user", "content": "hi"}]):
            pass
    with pytest.raises(Refused):
        asyncio.run(go())


@pytest.mark.parametrize("move,ok", [("refused", True), ("made_up", False)])
def test_classifier_output_is_validated(move, ok):
    def handler(req):
        return httpx2.Response(200, json={
            "id": "m", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
            "content": [{"type": "text", "text": json.dumps({"caller_move": move, "tactic": "fear"})}],
            "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})
    call = brain(handler).classify("s", "t", {"caller_move": prompts.MOVES, "tactic": None})
    if ok:
        assert asyncio.run(call)["caller_move"] == "refused"
    else:
        with pytest.raises(ValueError):
            asyncio.run(call)
