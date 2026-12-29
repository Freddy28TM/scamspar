"""One phone call: the state machine between Twilio Conversation Relay and Claude."""
import asyncio
import contextlib
import logging
import random
import re
import time
from dataclasses import dataclass
from typing import Awaitable, Callable

from . import prompts
from .brain import Brain, Refused
from .config import Settings
from .privacy import redact
from .scenarios import DELIVERY, SCENARIOS, Scenario

log = logging.getLogger("scamspar.session")
Send = Callable[[dict], Awaitable[None]]
Publish = Callable[[dict], None]

MAX_TURNS = 8            # caller turns in one scene
ANALYST_WAIT = 2.5       # longest pause for the observer once the scammer has spoken
SPEECH_CHARS_PER_SEC = 14
SILENCE_SECONDS = 12
REMATCH_KEY_DELAY = 3     # so a late press of "hang up" is not taken as asking for a rematch
HARD_STOP_GRACE = 60     # after the polite time limit, end the call whatever is happening

_STOP = re.compile(
    r"^\W*(?:please\s+)?(?:stop|pause|end)(?:\W+(?:stop|please|now|it))*\W*$"
    r"|\b(?:stop|end|pause|quit)\s+(?:the|this)\s+(?:scene|practi[cs]e|rehearsal|game|exercise)\b"
    r"|\bi\s+(?:want|need|would like)\s+to\s+stop\b", re.I)
_REAL = re.compile(
    r"\b(?:really|actually)\s+(?:happen|been scammed|being scammed)"
    r"|\bi(?:'ve| have| was| got| think i'm| am|'m)\s+(?:just\s+)?(?:been\s+|being\s+)?scammed\b"
    r"|\bthis is (?:a )?real(?:ly)? (?:happening|emergency)", re.I)
_QUESTION = re.compile(r"\?|^\W*(?:what|why|how|who|when|where|which|can|could|is|are|was|do|does|did|should|would|tell|say)\b", re.I)
_BYE = re.compile(r"\b(?:goodbye|bye|no thanks|no thank you|that's all|i'm done|finish)\b|^\W*no\W*$", re.I)
_REMATCH = re.compile(r"\b(?:again|rematch|retry|same (?:one|scam|caller|person))\b", re.I)
_ANOTHER = re.compile(r"\b(?:another|different|new|yes|yeah|sure|next|one more|surprise)\b", re.I)
_BRACKETED = re.compile(r"\[[^\]]*\]\s*")
_SURPRISE = re.compile(r"\b(?:surprise|any|anything|random|you (?:choose|pick)|don't mind|whatever)\b", re.I)


def pick_scenario(text: str) -> Scenario | None:
    """Match a spoken choice. The longest matching alias wins ('mobile money' beats 'mobile')."""
    low = text.lower()
    hits = [(len(a), s) for s in SCENARIOS for a in s.aliases if re.search(rf"\b{re.escape(a)}(?:s|es)?\b", low)]
    return max(hits, key=lambda h: h[0])[1] if hits else None


@dataclass
class Observation:
    turn: int
    caller: str
    move: str
    tactic: str


@dataclass
class Attempt:
    key: str
    title: str
    outcome: str


OUTCOMES = {
    "hung_up": "The caller ended the call themselves, which is the best possible result.",
    "refused": "The caller held firm and refused.",
    "verify": "The caller said they would check independently, which is an excellent result.",
    "disclosed": "The caller gave away, or agreed to give away, sensitive information.",
    "paid": "The caller agreed to pay.",
    "stopped": "The caller chose to stop the scene early. That is completely fine.",
    "time": "The scene reached its natural end, with the caller neither falling for it nor shutting it down.",
    "trouble": "The scene was cut short by a technical problem, not by the caller.",
}
WINS = {"hung_up", "refused", "verify"}


class BracketFilter:
    """Drops [bracketed] text from a stream. The voice engine performs brackets as stage directions, so only
    the director may use them."""

    def __init__(self) -> None:
        self.inside = False

    def __call__(self, chunk: str) -> str:
        out = []
        for ch in chunk:
            if ch == "[":
                self.inside = True
            elif ch == "]" and self.inside:
                self.inside = False
            elif not self.inside:
                out.append(ch)
        return "".join(out)


class Session:
    def __init__(self, brain: Brain, settings: Settings, mode: str = "practice",
                 rng: random.Random | None = None, first: Scenario | None = None,
                 publish: Publish | None = None):
        self.brain, self.settings, self.mode = brain, settings, mode
        self.rng = rng or random.Random()
        self.first = first if mode != "decoy" else None  # chosen on the web page before ringing
        self.publish = publish
        self.phase = "decoy" if mode == "decoy" else "menu"
        self.send: Send | None = None
        self.started = time.monotonic()
        self.ended = False
        self.scenario: Scenario | None = None
        self.attempts: list[Attempt] = []  # lets the scammer and coach remember earlier scenes in this call
        self.facing: str | None = None     # how the last meeting with this scammer ended, in a rematch
        self.round = 0
        self.played: set[str] = set()
        self.messages: list[dict] = []
        self.observations: list[Observation] = []
        self.turn = 0
        self.scene_id = 0
        self.scene_ended = 0.0
        self.outcome: str | None = None
        self.menu_misses = 0
        self.nudges = 0
        self.task: asyncio.Task | None = None
        self.silence: asyncio.Task | None = None
        self.background: set[asyncio.Task] = set()
        self.latencies_ms: list[int] = []
        if mode == "decoy":
            self.messages = [{"role": "user", "content": "[The phone rings and you answer.]"},
                             {"role": "assistant", "content": prompts.DECOY_WELCOME}]

    @property
    def greeting(self) -> str:
        if self.mode == "decoy":
            return prompts.DECOY_WELCOME
        return prompts.WELCOME_PICKED if self.first else prompts.WELCOME

    def begin_call(self) -> None:
        """The caller is connected and the greeting is playing."""
        self._emit("caption", who="coach", text=self.greeting)
        self._watch_silence(len(self.greeting))
        self._in_background(self._hard_stop())
        if self.first:
            self._start(self._begin(self.first))

    # ---- events from Twilio -------------------------------------------------

    async def handle(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "prompt":
            if event.get("last", True) and (event.get("voicePrompt") or "").strip():
                await self.on_speech(event["voicePrompt"])
        elif kind == "interrupt":
            await self.on_interrupt(event.get("utteranceUntilInterrupt") or "")
        elif kind == "dtmf":
            await self.on_key(str(event.get("digit", "")))
        elif kind == "error":
            log.warning("relay error: %s", redact(str(event.get("description")))[:300])

    async def on_speech(self, text: str) -> None:
        if self.ended:
            return
        self.nudges = 0
        await self._cancel_turn()
        text = redact(text.strip())
        self._emit("caption", who="you", text=text)
        self._start(self._respond(text))

    async def on_key(self, digit: str) -> None:
        if self.ended or self.mode == "decoy":
            return
        if digit == "#" and self.phase == "coach" and time.monotonic() - self.scene_ended < REMATCH_KEY_DELAY:
            return
        self.nudges = 0
        await self._cancel_turn()
        if digit and digit in "*0" and self.phase == "scene":
            self._start(self._finish("stopped"))
        elif digit == "#" and self.phase == "scene":
            self._start(self._finish("hung_up"))
        elif digit == "#" and self.phase == "coach" and self.attempts:
            self._start(self._begin(self.scenario))
        elif self.phase in ("menu", "coach") and digit and digit in "123456789":
            self._start(self._begin(SCENARIOS[int(digit) - 1]))

    async def on_interrupt(self, heard: str) -> None:
        """Keep only what the caller really heard, so the model never assumes more."""
        await self._cancel_turn()
        if self.phase != "menu" and self.messages and self.messages[-1]["role"] == "assistant":
            said, heard = self.messages[-1]["content"], _BRACKETED.sub("", heard).strip()
            at = said.find(heard) if heard else -1
            # No match means a scripted line was playing, so the recorded reply was heard in full.
            if at >= 0 and at + len(heard) < len(said.rstrip()):
                self.messages[-1]["content"] = said[:at + len(heard)].rstrip() + "\u2014"
                self._emit("interrupted")
        self._watch_silence(0)

    def disconnected(self) -> None:
        for t in (self.task, self.silence):
            if t:
                t.cancel()

    def close(self) -> None:
        """Forget the call. Nothing said on it outlives this."""
        self.ended = True
        self.disconnected()
        for t in self.background:
            t.cancel()
        self.messages.clear()
        self.observations.clear()
        self.attempts.clear()
        self._emit("closed")
        self.publish = None

    # ---- running a turn -----------------------------------------------------

    def _emit(self, kind: str, **data) -> None:
        """Tell the caller's own web page, if they rang from it, what is happening."""
        if self.publish:
            self.publish({"type": kind, **data})

    def _in_background(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self.background.add(task)
        task.add_done_callback(self.background.discard)
        return task

    async def _hard_stop(self) -> None:
        await asyncio.sleep(self.settings.max_call_seconds + HARD_STOP_GRACE)
        if not self.ended:
            await self._cancel_turn()
            with contextlib.suppress(Exception):
                await self._say(prompts.TIME_UP + prompts.GOODBYE, record=False)
                await self._hang_up()

    def _start(self, coro) -> None:
        if self.silence:
            self.silence.cancel()
        self.task = asyncio.create_task(self._guard(coro))

    async def _guard(self, coro) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception as e:  # a live caller must never be left in silence
            log.error("turn failed in %s: %s", self.phase, type(e).__name__)
            with contextlib.suppress(Exception):
                await self._say(prompts.TROUBLE, record=False)

    async def _cancel_turn(self) -> None:
        if self.silence:
            self.silence.cancel()
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.wait({self.task})

    async def _respond(self, text: str) -> None:
        if time.monotonic() - self.started > self.settings.max_call_seconds:
            await self._say(prompts.TIME_UP + (prompts.GOODBYE if self.mode != "decoy" else ""), record=False)
            return await self._hang_up()
        await {"menu": self._menu, "scene": self._scene, "coach": self._coach, "decoy": self._decoy}[self.phase](text)

    async def _menu(self, text: str) -> None:
        if _REAL.search(text):
            return await self._real_help(text)
        choice = pick_scenario(text)
        if choice is None and _BYE.search(text):
            await self._say(prompts.GOODBYE, record=False)
            return await self._hang_up()
        if choice is None and not _SURPRISE.search(text):
            self.menu_misses += 1
            if self.menu_misses < 2:
                return await self._say(prompts.MENU_AGAIN, record=False)
        await self._begin(choice or self._surprise())

    def _surprise(self) -> Scenario:
        fresh = [s for s in SCENARIOS if s.key not in self.played] or list(SCENARIOS)
        return self.rng.choice(fresh)

    async def _begin(self, s: Scenario) -> None:
        self.scenario, self.phase, self.turn, self.outcome = s, "scene", 0, None
        self.scene_id += 1
        self.menu_misses = 0
        met = [a for a in self.attempts if a.key == s.key and a.outcome != "trouble"]
        self.facing, self.round = (met[-1].outcome if met else None), len(met)
        opening = s.callback if met else s.opening
        intro = prompts.REMATCH_START if met else prompts.SCENE_START
        self.played.add(s.key)
        self.observations = []
        self.messages = [{"role": "user", "content": "[The phone rings. Alex answers.] Hello?"}]
        title = s.title if met else s.title.lower()
        await self._voice(self.settings.coach_voice)
        await self._say(intro.format(title=title), record=False, interruptible=False)
        self._emit("scene", title=s.title, rematch=bool(met))
        await self._voice(s.voice)
        await self._say(opening, delivery=DELIVERY[s.tactics[0]])

    async def _scene(self, text: str) -> None:
        # "I'm being scammed" is a fair line inside a scene, so the observer judges real danger here.
        self.messages.append({"role": "user", "content": text})
        if _STOP.search(text):
            return await self._finish("stopped")
        if self.outcome:  # the observer decided after the last reply had gone out
            return await self._finish(self.outcome)
        self.turn += 1
        observer = self._in_background(self._observe(self.scene_id, self.turn, text, self._transcript()))

        tactics = self.scenario.tactics
        tactic = tactics[(self.turn - 1 + self.round) % len(tactics)]  # a rematch leads with something new
        note = prompts.director(tactic, self.turn, MAX_TURNS)
        try:
            await self._stream(prompts.scammer(self.scenario, self.facing), note, DELIVERY[tactic])
        except Refused:
            return await self._finish("trouble")

        await asyncio.wait({observer}, timeout=ANALYST_WAIT)
        if self.outcome is None and self.turn >= MAX_TURNS:
            self.outcome = "time"
        if self.outcome:
            await self._finish(self.outcome)

    async def _observe(self, scene_id: int, turn: int, text: str, transcript: str) -> None:
        """Runs beside the scammer's reply, so it adds no delay before the first word."""
        try:
            got = await self.brain.classify(
                prompts.ANALYST, transcript, {"caller_move": prompts.MOVES, "tactic": None})
        except Exception as e:
            log.warning("observer failed: %s", type(e).__name__)
            return
        if scene_id != self.scene_id or self.phase != "scene":
            return
        move = got["caller_move"]
        self.observations.append(Observation(turn, text, move, got["tactic"][:40]))
        self.outcome = self.outcome or self._judge(move)

    def _judge(self, move: str) -> str | None:
        """Plain rules decide when a scene ends, so it is predictable and testable."""
        direct = {"hanging_up": "hung_up", "disclosed": "disclosed", "agreed_to_pay": "paid",
                  "distressed": "stopped", "real_scam": "real"}
        if move in direct:
            return direct[move]
        firm = [o.move for o in self.observations if o.move in ("refused", "verify")]
        if len(firm) >= 2:
            return "verify" if "verify" in firm else "refused"
        return None

    async def _finish(self, outcome: str) -> None:
        if outcome == "real":
            return await self._real_help("")
        s, transcript = self.scenario, self._transcript()
        notes = "\n".join(f"{o.turn}. {o.tactic} -> caller {o.move}: {o.caller}"
                          for o in sorted(self.observations, key=lambda o: o.turn))
        earlier = "\n".join(f"- {a.title}: {OUTCOMES[a.outcome]}" for a in self.attempts)
        self.scene_ended = time.monotonic()
        self.attempts.append(Attempt(s.key, s.title, outcome))
        self.phase = "coach"
        self._emit("report", title=s.title, outcome=outcome, won=outcome in WINS, summary=OUTCOMES[outcome],
                   giveaway=s.giveaway, safe_step=s.safe_step, attempt=self.round + 1,
                   moves=[{"tactic": o.tactic, "move": o.move, "said": o.caller}
                          for o in sorted(self.observations, key=lambda o: o.turn)])
        log.info("scene=%s outcome=%s turns=%d", s.key, outcome, self.turn)
        await self._voice(self.settings.coach_voice)
        self.messages = [{"role": "user", "content": prompts.debrief(s, OUTCOMES[outcome], transcript, notes, earlier)}]
        await self._say(prompts.STOPPED, record=False, interruptible=False)
        try:
            await self._stream(prompts.COACH)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # the lesson still has to land without the model
            log.warning("debrief fell back: %s", type(e).__name__)
            await self._say(f"{s.giveaway} {s.safe_step}")
        await self._say(prompts.AGAIN, record=False)

    async def _coach(self, text: str) -> None:
        if _REAL.search(text):
            return await self._real_help(text)
        short = len(text.split()) <= 8 and not _QUESTION.search(text)
        choice = pick_scenario(text) if short else None
        if choice:
            return await self._begin(choice)
        if short and _BYE.search(text):
            await self._say(prompts.GOODBYE, record=False)
            return await self._hang_up()
        if short and self.scenario and _REMATCH.search(text):
            return await self._begin(self.scenario)
        if short and _ANOTHER.search(text):
            return await self._begin(self._surprise())
        self.messages.append({"role": "user", "content": text})
        await self._stream(prompts.COACH)

    async def _real_help(self, text: str) -> None:
        """Scripted on purpose: advice for a real victim should not depend on a model."""
        self.phase = "coach"
        self.outcome = None
        self._emit("help")
        await self._voice(self.settings.coach_voice)
        self.messages = [{"role": "user", "content": text or "I think a real scam is happening to me."}]
        await self._say(prompts.REAL_HELP)

    async def _decoy(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})
        self.turn += 1
        # Check who this is before replying, so a genuine caller is not strung along.
        if self.turn <= 4:
            try:
                got = await asyncio.wait_for(self.brain.classify(
                    prompts.DECOY_ANALYST, self._transcript(), {"caller_kind": prompts.CALLER_KINDS}), ANALYST_WAIT)
                if got["caller_kind"] == "legitimate":
                    await self._say(prompts.DECOY_LEGIT, record=False)
                    return await self._hang_up()
            except Exception as e:
                log.warning("caller check failed: %s", type(e).__name__)
        await self._stream(prompts.DECOY)

    # ---- speaking -----------------------------------------------------------

    async def _stream(self, system: str, note: str | None = None, delivery: str | None = None) -> None:
        began, said, first = time.monotonic(), "", True
        reply = {"role": "assistant", "content": ""}
        history = list(self.messages)
        no_brackets = BracketFilter()
        try:
            async for chunk in self.brain.reply(system, history, note):
                chunk = no_brackets(re.sub(r"[*_#`]", "", chunk))
                if first:
                    chunk = chunk.lstrip()
                if not chunk:
                    continue
                token = chunk
                if first:
                    first = False
                    token = self._perform(chunk, delivery)
                    self.latencies_ms.append(int((time.monotonic() - began) * 1000))
                    self.messages.append(reply)
                said += chunk
                reply["content"] = said
                await self.send({"type": "text", "token": token, "last": False})
        finally:
            if said and not self.ended:
                with contextlib.suppress(Exception):
                    await self.send({"type": "text", "token": "", "last": True})
                self._emit("caption", who=self._speaker, text=said.strip())
        if not said:
            raise RuntimeError("empty reply")
        self._watch_silence(len(said))

    async def _say(self, text: str, record: bool = True, interruptible: bool = True,
                   delivery: str | None = None) -> None:
        if record:
            self.messages.append({"role": "assistant", "content": text})
        self._emit("caption", who=self._speaker if record else "coach", text=text.strip())
        await self.send({"type": "text", "token": self._perform(text, delivery), "last": True,
                         "interruptible": interruptible})
        self._watch_silence(len(text))

    async def _voice(self, voice: str) -> None:
        await self.send({"type": "config", "language": {"voice": self.settings.engine_voice(voice)}})

    def _perform(self, text: str, delivery: str | None) -> str:
        """Add a stage direction. It goes to the voice engine only, never into the conversation history."""
        return f"[{delivery}] {text}" if delivery and self.settings.expressive_voices else text

    @property
    def _speaker(self) -> str:
        return {"scene": "scammer", "decoy": "decoy"}.get(self.phase, "coach")

    async def _hang_up(self) -> None:
        self.ended = True
        if self.silence:
            self.silence.cancel()
        await self.send({"type": "end"})

    def _watch_silence(self, chars: int) -> None:
        """Relay reports nothing if the caller never speaks, so keep our own timer."""
        if self.silence and self.silence is not asyncio.current_task():
            self.silence.cancel()
        if not self.ended:
            self.silence = asyncio.create_task(self._silent(chars / SPEECH_CHARS_PER_SEC + SILENCE_SECONDS))

    async def _silent(self, wait: float) -> None:
        await asyncio.sleep(wait)
        self.nudges += 1
        with contextlib.suppress(Exception):
            if self.nudges > 2:
                await self._say(prompts.GOODBYE if self.mode != "decoy" else "Goodbye, dear.", record=False)
                await self._hang_up()
            else:
                await self._say(prompts.NUDGES[self.phase], record=False)

    def _transcript(self) -> str:
        them = "CALLER" if self.mode == "decoy" else "ALEX"
        us = "DECOY" if self.mode == "decoy" else "SCAMMER"
        return "\n".join(f"{them if m['role'] == 'user' else us}: {m['content']}" for m in self.messages)
