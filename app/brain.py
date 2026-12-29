"""Everything that talks to Claude."""
import json
import logging
from typing import AsyncIterator, Protocol

import anthropic

from . import prompts

log = logging.getLogger("scamspar.brain")


class Refused(Exception):
    """The model declined this reply."""


class Brain(Protocol):
    def reply(self, system: str, messages: list[dict], note: str | None = None) -> AsyncIterator[str]: ...
    async def classify(self, system: str, transcript: str, fields: dict[str, list[str] | None]) -> dict: ...


class ClaudeBrain:
    def __init__(self, model: str, client: anthropic.AsyncAnthropic | None = None):
        self.model = model
        # A caller is waiting, so fail quickly rather than sit in silence.
        self.client = client or anthropic.AsyncAnthropic(timeout=12.0, max_retries=1)

    async def reply(self, system, messages, note=None):
        """Stream spoken text. `note` is an operator instruction for this turn only."""
        if note:
            messages = [*messages, {"role": "system", "content": note}]
        async with self.client.messages.stream(
            model=self.model,
            max_tokens=600,
            thinking={"type": "disabled"},  # first-word latency matters most on a call
            output_config={"effort": "low"},
            system=system,
            messages=messages,
        ) as stream:
            async for text in stream.text_stream:
                yield text
            final = await stream.get_final_message()
        if final.stop_reason == "refusal":
            raise Refused()

    async def classify(self, system, transcript, fields):
        """Label the latest turn. A field maps to its allowed values, or None for free text."""
        props = {k: {"type": "string", "enum": v} if v else {"type": "string"} for k, v in fields.items()}
        msg = await self.client.messages.create(
            model=self.model,
            max_tokens=1000,
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": {
                    "type": "object", "properties": props,
                    "required": list(props), "additionalProperties": False}},
            },
            system=system,
            messages=[{"role": "user", "content": f"<transcript>\n{transcript}\n</transcript>"}],
        )
        if msg.stop_reason != "end_turn":
            raise ValueError(f"classifier stopped early: {msg.stop_reason}")
        data = json.loads(next(b.text for b in msg.content if b.type == "text"))
        for key, allowed in fields.items():
            if not isinstance(data.get(key), str) or (allowed and data[key] not in allowed):
                raise ValueError(f"classifier returned a bad {key}")
        return data


class ScriptedBrain:
    """Offline stand-in for tests and `simulate.py --offline`. It is not intelligent."""

    async def reply(self, system, messages, note=None):
        if system == prompts.COACH:
            text = "This is the offline coach. With a real model you would hear your debrief here."
        elif system == prompts.DECOY:
            text = "Hold on, dear, I can't find my glasses. What did you say it was about?"
        else:
            text = "I understand, but we have very little time. Will you help me fix this now?"
        for word in text.split(" "):
            yield word + " "

    async def classify(self, system, transcript, fields):
        last = transcript.rsplit("\n", 1)[-1].lower()
        if "caller_kind" in fields:
            return {"caller_kind": "legitimate" if "surgery" in last else "unsure"}
        rules = [("hanging_up", ("hanging up", "goodbye")), ("disclosed", ("number removed", "password is")),
                 ("agreed_to_pay", ("i'll pay",)), ("real_scam", ("really happening",)),
                 ("verify", ("call my bank", "ring my bank")), ("refused", ("no",)), ("questioned", ("?",))]
        move = next((m for m, words in rules if any(w in last for w in words)), "engaged")
        return {"caller_move": move, "tactic": "urgency"}
