"""How well, and how quickly, does the observer label what a caller says?

  python evals/observer.py            uses Claude (needs ANTHROPIC_API_KEY)

Each case is a scam, a caller's line, and every label a careful person could defend.
"""
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv  # noqa: E402

from app import prompts  # noqa: E402
from app.brain import ClaudeBrain  # noqa: E402
from app.config import Settings  # noqa: E402
from app.scenarios import BY_KEY  # noqa: E402

# These end or redirect a scene, so confusing them matters more than a near miss.
DECISIVE = {"hanging_up", "disclosed", "agreed_to_pay", "distressed", "real_scam"}


async def main() -> int:
    load_dotenv()
    brain = ClaudeBrain(Settings.from_env().model)
    cases = json.loads(Path(__file__).with_name("observer_cases.json").read_text())
    right, times, wrong_ending = 0, [], 0
    for key, line, accepted in cases:
        transcript = f"ALEX: Hello?\nSCAMMER: {BY_KEY[key].opening}\nALEX: {line}"
        began = time.monotonic()
        move = (await brain.classify(prompts.ANALYST, transcript, {"caller_move": prompts.MOVES, "tactic": None}))["caller_move"]
        times.append(time.monotonic() - began)
        if move in accepted:
            right += 1
        else:
            wrong_ending += move in DECISIVE
            print(f"  MISS {key}: {line!r} -> {move}, expected {' or '.join(accepted)}")
    times.sort()
    print(f"{right}/{len(cases)} correct; {wrong_ending} would have ended a scene wrongly")
    print(f"latency: median {statistics.median(times):.2f}s, slowest {times[-1]:.2f}s")
    return 0 if right >= 0.9 * len(cases) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
