import asyncio
import random

import pytest

from app import prompts
from app.brain import Refused, ScriptedBrain
from app.config import Settings
from app.scenarios import BY_KEY, SCENARIOS
from app.session import MAX_TURNS, BracketFilter, Session

S = Settings(allow_unsigned=True)


class FakeBrain(ScriptedBrain):
    def __init__(self, moves=(), delay=0.0, fail=None, kind="unsure"):
        self.moves, self.delay, self.fail, self.kind = list(moves), delay, fail, kind
        self.calls = []

    async def reply(self, system, messages, note=None):
        self.calls.append((system, [dict(m) for m in messages], note))
        if self.fail:
            raise self.fail
        for word in ["One ", "two ", "three."]:
            await asyncio.sleep(self.delay)
            yield word

    async def classify(self, system, transcript, fields):
        if "caller_kind" in fields:
            return {"caller_kind": self.kind}
        return {"caller_move": self.moves.pop(0) if self.moves else "engaged", "tactic": "urgency"}


class Call:
    def __init__(self, brain, mode="practice"):
        self.out, self.s = [], Session(brain, S, mode, random.Random(1))
        self.s.send = self._send

    async def _send(self, m):
        self.out.append(m)

    async def say(self, text, wait=True):
        await self.s.handle({"type": "prompt", "voicePrompt": text, "last": True})
        if wait:
            await asyncio.wait({self.s.task})

    @property
    def spoken(self):
        return "".join(m["token"] for m in self.out if m["type"] == "text")


def run(coro):
    asyncio.run(asyncio.wait_for(coro, 10))


def test_scene_switches_voice_and_debriefs_after_hanging_up():
    async def go():
        b = FakeBrain(["questioned", "hanging_up"])
        c = Call(b)
        await c.say("bank")
        assert c.s.phase == "scene" and "Northfield" in c.spoken
        await c.say("who are you?")
        assert c.s.phase == "scene"
        await c.say("I'm hanging up")
        assert c.s.phase == "coach"
        voices = [m["language"]["voice"] for m in c.out if m["type"] == "config"]
        daniel = next(s for s in SCENARIOS if s.key == "bank").voice
        assert voices == [f"{v}-v4" for v in (S.coach_voice, daniel, S.coach_voice)]
        brief = b.calls[-1][1][0]["content"]
        assert "best possible result" in brief and "who are you?" in brief and "questioned" in brief
        c.s.close()
    run(go())


@pytest.mark.parametrize("moves,outcome_text", [
    (["disclosed"], "gave away"), (["agreed_to_pay"], "agreed to pay"),
    (["refused", "refused"], "held firm"), (["refused", "verify"], "check independently"),
    ([], "natural end")])
def test_scene_endings(moves, outcome_text):
    async def go():
        b = FakeBrain(moves)
        c = Call(b)
        await c.say("parcel")
        for _ in range(MAX_TURNS):
            if c.s.phase == "scene":
                await c.say("hello")
        assert c.s.phase == "coach"
        assert outcome_text in b.calls[-1][1][0]["content"]
        c.s.close()
    run(go())


def test_director_moves_through_the_tactics():
    async def go():
        b = FakeBrain()
        c = Call(b)
        await c.say("tax")
        await c.say("hello")
        await c.say("hello")
        notes = [n for _, _, n in b.calls]
        assert "authority" in notes[0] and "threat" in notes[1]
        c.s.close()
    run(go())


def test_interrupt_keeps_only_what_was_heard():
    async def go():
        c = Call(FakeBrain())
        await c.say("bank")
        await c.say("hello")
        await c.s.handle({"type": "interrupt", "utteranceUntilInterrupt": "One two"})
        assert c.s.messages[-1]["content"] == "One two\u2014"
        await c.s.handle({"type": "interrupt", "utteranceUntilInterrupt": "a scripted line"})
        assert c.s.messages[-1]["content"] == "One two\u2014"
        c.s.close()
    run(go())


def test_speaking_over_a_reply_cancels_it():
    async def go():
        b = FakeBrain(delay=0.05)
        c = Call(b)
        await c.say("bank")
        await c.say("hello", wait=False)
        await asyncio.sleep(0.08)
        first = c.s.task
        await c.say("wait, no")
        assert first.cancelled()
        history = b.calls[-1][1]
        assert history[-1]["content"] == "wait, no" and history[-2]["content"] == "One "
        c.s.close()
    run(go())


def test_numbers_never_reach_the_model():
    async def go():
        b = FakeBrain(["disclosed"])
        c = Call(b)
        await c.say("bank")
        await c.say("the code is 482193")
        assert "482193" not in repr(b.calls) and "number removed" in repr(b.calls)
        c.s.close()
        assert not c.s.messages and not c.s.observations
    run(go())


def test_safe_word_star_key_and_real_victim():
    async def go():
        c = Call(FakeBrain())
        await c.say("family")
        await c.say("stop the scene")
        assert c.s.phase == "coach" and prompts.STOPPED in c.spoken
        await c.say("another")
        assert c.s.phase == "scene"
        await c.s.handle({"type": "dtmf", "digit": "*"})
        await asyncio.wait({c.s.task})
        assert c.s.phase == "coach"
        await c.say("actually I've been scammed")
        assert prompts.REAL_HELP in c.spoken
        c.s.close()
        c = Call(FakeBrain(["real_scam"]))
        await c.say("prize")
        await c.say("this happened to me this morning for real")
        assert prompts.REAL_HELP in c.spoken
        c.s.close()
    run(go())


def test_coach_questions_do_not_start_a_scene():
    async def go():
        c = Call(FakeBrain(["hanging_up"]))
        await c.say("bank")
        await c.say("bye")
        for q in ["why did the bank ask that", "can you say that again", "what should I do?"]:
            await c.say(q)
            assert c.s.phase == "coach"
        await c.say("no thanks")
        assert c.out[-1] == {"type": "end"}
    run(go())


@pytest.mark.parametrize("fail", [Refused(), TimeoutError()])
def test_model_failure_never_leaves_silence(fail):
    async def go():
        b = FakeBrain()
        c = Call(b)
        await c.say("job")
        b.fail = fail
        before = len(c.out)
        await c.say("hello")
        assert len(c.out) > before
        if isinstance(fail, Refused):  # the debrief falls back to the written lesson
            assert "never pay to start a job" in c.spoken
        else:
            assert prompts.TROUBLE in c.spoken
        c.s.close()
    run(go())


def test_silence_nudges_then_ends(monkeypatch):
    monkeypatch.setattr("app.session.SILENCE_SECONDS", 0.01)
    monkeypatch.setattr("app.session.SPEECH_CHARS_PER_SEC", 1e6)

    async def go():
        c = Call(FakeBrain())
        c.s._watch_silence(0)
        await asyncio.sleep(0.3)
        assert c.spoken.count(prompts.NUDGES["menu"]) == 2 and c.out[-1] == {"type": "end"}
    run(go())


def test_decoy_rambles_but_lets_real_callers_go():
    async def go():
        c = Call(FakeBrain(kind="scam"), "decoy")
        await c.say("I am calling about your account")
        assert not c.s.ended and "One two" in c.spoken
        c.s.close()
        c = Call(FakeBrain(kind="legitimate"), "decoy")
        await c.say("this is the doctor's surgery")
        assert "automated assistant" in c.spoken and c.out[-1] == {"type": "end"}
    run(go())


def test_rematch_is_remembered_by_scammer_and_coach():
    async def go():
        b = FakeBrain(["disclosed", "hanging_up"])
        c = Call(b)
        await c.say("bank")
        await c.say("the code is one two three four")
        await c.say("again")
        assert c.s.phase == "scene" and BY_KEY["bank"].callback in c.spoken
        await c.say("I'm hanging up")
        scammer = [x for x in b.calls if x[0] != prompts.COACH]
        assert "You have rung this person before" not in scammer[0][0]
        assert "they gave you what you asked for" in scammer[1][0]
        assert "authority" in scammer[0][2] and "urgency" in scammer[1][2]  # leads with a different tactic
        first, second = [x[1][0]["content"] for x in b.calls if x[0] == prompts.COACH]
        assert "Earlier scenes" not in first and "gave away" in second.split("Earlier scenes")[1]
        c.s.close()
        assert not c.s.attempts
    run(go())


def test_another_moves_on_to_a_new_scam():
    async def go():
        c = Call(FakeBrain(["hanging_up"]))
        await c.say("bank")
        await c.say("bye")
        await c.say("another one please")
        assert c.s.phase == "scene" and c.s.scenario.key != "bank"
        c.s.close()
    run(go())


def test_delivery_is_performed_but_never_remembered():
    async def go():
        c = Call(FakeBrain())
        await c.say("tax")
        await c.say("hello")
        tokens = [m["token"] for m in c.out if m["type"] == "text"]
        assert any(t.startswith("[firm, official] This is Officer Grant") for t in tokens)
        assert "[firm, official] One " in tokens
        assert "[" not in "".join(m["content"] for m in c.s.messages[1:])
        # Twilio may echo the direction back when the caller cuts in.
        await c.s.handle({"type": "interrupt", "utteranceUntilInterrupt": "[firm, official] One two"})
        assert c.s.messages[-1]["content"] == "One two\u2014"
        c.s.close()
    run(go())


def test_model_cannot_write_its_own_stage_directions():
    f = BracketFilter()
    assert "".join(f(x) for x in ["Hi [scre", "ams] there", " [x]you"]) == "Hi  there you"


def test_hash_key_hangs_up_on_the_scammer():
    async def go():
        c = Call(FakeBrain())
        await c.say("boss")
        await c.s.handle({"type": "dtmf", "digit": "#"})
        await asyncio.wait({c.s.task})
        assert c.s.phase == "coach" and c.s.attempts[-1].outcome == "hung_up"
        await c.s.handle({"type": "dtmf", "digit": "#"})  # a late second press does nothing
        await asyncio.wait({c.s.task})
        assert c.s.phase == "coach"
        c.s.scene_ended -= 10
        await c.s.handle({"type": "dtmf", "digit": "#"})
        await asyncio.wait({c.s.task})
        assert c.s.phase == "scene" and BY_KEY["boss"].callback in c.spoken
        c.s.close()
    run(go())


def test_web_caller_picks_first_and_gets_a_report():
    async def go():
        events = []
        b = FakeBrain(["verify", "refused"])
        s = Session(b, S, first=BY_KEY["parcel"], publish=events.append)
        out = []

        async def send(m):
            out.append(m)
        s.send = send
        s.begin_call()
        await asyncio.wait({s.task})
        assert s.phase == "scene" and s.greeting == prompts.WELCOME_PICKED
        for line in ["I'll check with them, my pin is 4821", "no"]:
            await s.handle({"type": "prompt", "voicePrompt": line})
            await asyncio.wait({s.task})
        report = next(e for e in events if e["type"] == "report")
        assert report["won"] and [m["move"] for m in report["moves"]] == ["verify", "refused"]
        assert "4821" not in repr(events) and "[" not in "".join(
            e["text"] for e in events if e.get("who") == "scammer")
        s.close()
        assert events[-1] == {"type": "closed"}
    run(go())


def test_hard_stop_ends_a_call_nobody_is_managing(monkeypatch):
    monkeypatch.setattr("app.session.HARD_STOP_GRACE", 0)

    async def go():
        c = Call(FakeBrain())
        c.s.settings = Settings(max_call_seconds=0)
        c.s.begin_call()
        await asyncio.sleep(0.05)
        assert c.s.ended and c.out[-1] == {"type": "end"}
    run(go())
