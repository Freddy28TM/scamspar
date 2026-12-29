"""Live captions and scorecards for someone ringing from the web page.

The page gets a random watch ID with its call token. Only that page knows the ID, one page can
use it, and nothing is kept once the call ends.
"""
import asyncio
import secrets
import time

UNUSED_SECONDS = 900


class Watch:
    def __init__(self) -> None:
        self.created = time.monotonic()
        self.queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=500)
        self.calls = 0
        self.watching = False

    def publish(self, event: dict) -> None:
        if not self.queue.full():  # a stalled page must never slow the call down
            self.queue.put_nowait(event)


class Watches:
    def __init__(self) -> None:
        self._all: dict[str, Watch] = {}

    def create(self) -> str:
        now = time.monotonic()
        for key in [k for k, w in self._all.items() if not w.calls and now - w.created > UNUSED_SECONDS]:
            del self._all[key]
        key = secrets.token_urlsafe(18)
        self._all[key] = Watch()
        return key

    def get(self, key: str | None) -> Watch | None:
        return self._all.get(key or "")

    def drop(self, key: str | None) -> None:
        self._all.pop(key or "", None)
