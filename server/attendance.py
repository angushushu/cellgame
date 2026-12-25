"""Which players still answer. One that misses MAX_SILENT_TICKS windows in a row
is taken for gone and its species dies.

A new player gets longer. Its first answer has to wait for the whole map, for its
species program to start, and for the connection to get up to speed; over a slow
line that takes more windows than a player who is really gone would miss.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Collection
from typing import NamedTuple

from celltide.shared.contract import MAX_SILENT_TICKS

FIRST_ANSWER_SECONDS = 30.0


class Record(NamedTuple):
    silent: int                 # windows missed in a row
    patience_until: float       # before this time, silence is not held against it


class Attendance:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._records: dict[int, Record] = {}

    def join(self, pid: int) -> None:
        self._records[pid] = Record(0, self._clock() + FIRST_ANSWER_SECONDS)

    def leave(self, pid: int) -> None:
        self._records.pop(pid, None)

    def close_window(self, answered: Collection[int]) -> list[int]:
        """Count one collection window; returns the players who are gone, and forgets them."""
        now = self._clock()
        self._records = {pid: Record(0, now) if pid in answered else record._replace(silent=record.silent + 1)
                         for pid, record in self._records.items()}
        gone = [pid for pid, record in self._records.items()
                if record.silent >= MAX_SILENT_TICKS and now >= record.patience_until]
        for pid in gone:
            self.leave(pid)
        return gone
