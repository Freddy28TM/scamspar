"""Talk to the agent by typing. No phone number needed.

  python simulate.py              uses Claude (needs credentials)
  python simulate.py --offline    canned replies, to try the call flow
  python simulate.py --decoy      the scam-call decoy
Type normally. "/int" interrupts the agent, "/key 1" presses a key, "/quit" leaves.
"""
import argparse
import asyncio

from dotenv import load_dotenv

from app.brain import ClaudeBrain, ScriptedBrain
from app.config import Settings
from app.scenarios import SCENARIOS
from app.session import Session


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--offline", action="store_true")
    p.add_argument("--decoy", action="store_true")
    a = p.parse_args()
    load_dotenv()
    settings = Settings.from_env()
    session = Session(ScriptedBrain() if a.offline else ClaudeBrain(settings.model), settings,
                      "decoy" if a.decoy else "practice")
    names = {settings.engine_voice(s.voice): s.role for s in SCENARIOS}
    names[settings.engine_voice(settings.coach_voice)] = "coach"

    async def send(m: dict) -> None:
        if m["type"] == "text":
            print(m["token"], end="\n" if m["last"] else "", flush=True)
        elif m["type"] == "config":
            print(f"   [voice: {names.get(m['language']['voice'], 'other')}]")
        elif m["type"] == "end":
            print("   [call ended - press Enter]")

    session.send = send
    print(session.greeting)
    while not session.ended:
        try:
            line = (await asyncio.to_thread(input, "you> ")).strip()
        except EOFError:
            break
        if line == "/quit":
            break
        if line == "/int":
            await session.handle({"type": "interrupt", "utteranceUntilInterrupt": ""})
        elif line.startswith("/key "):
            await session.handle({"type": "dtmf", "digit": line[5:6]})
        elif line:
            await session.handle({"type": "prompt", "voicePrompt": line, "last": True})
        if session.task:
            await asyncio.wait({session.task})
    session.close()


if __name__ == "__main__":
    asyncio.run(main())
