"""Daily ceilings, so a public phone number can't run up an open-ended bill.

Counts are in memory. Callers are stored only as salted hashes, and both the salt and the
counts are thrown away at midnight UTC or when the server restarts.
"""
import hashlib
import secrets
from collections import Counter
from datetime import datetime, timezone


class DailyLimit:
    def __init__(self, per_caller: int, total: int):
        self.per_caller, self.total = per_caller, total
        self._reset("")

    def _reset(self, day: str) -> None:
        self.day, self.salt = day, secrets.token_bytes(16)
        self.count, self.callers = 0, Counter()

    def allow(self, caller: str) -> bool:
        """Count one use. An empty caller (a withheld number) counts towards the total only."""
        today = datetime.now(timezone.utc).date().isoformat()
        if today != self.day:
            self._reset(today)
        key = hashlib.blake2b(caller.encode(), key=self.salt).digest() if caller else None
        if self.count >= self.total or (key and self.callers[key] >= self.per_caller):
            return False
        self.count += 1
        if key:
            self.callers[key] += 1
        return True
