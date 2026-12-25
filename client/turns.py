"""One answer per tick, in time, whatever the species program does.

A program that is slow, or a local service that is not there, must not keep the
client from answering: a species that stays silent for a few ticks dies. When the
program is not ready in time the answer is empty, and its late result is dropped.
"""
from __future__ import annotations

import asyncio
import math
import time
from typing import Any, NamedTuple

import numpy as np

from celltide.shared.compact_sense import OBSERVATION
from celltide.shared.models import INTENTION_DTYPE

DEFAULT_WINDOW_MS = 833            # game-speed=normal, for servers that do not say
# The window opens before the server works out the tick, and closes when it has
# the answer; the rest of it is for that work, the orders and the messages.
THINKING_SHARE = .75
LEAST_SHARE = .2                    # on a very slow line, still ask the program
FAULT_TICKS = 3                     # trouble that lasts this long goes into the log
WAITING_MESSAGES = 256
OBSERVATION_STARTS = tuple(f'{{"type": "{kind}"' for kind in ("sense_batch", "observation"))


def thinking_seconds(window_ms: Any, round_trip: float) -> float:
    """How long a program may take, from the arrival of an observation."""
    known = type(window_ms) in (int, float) and math.isfinite(window_ms) and window_ms > 0
    window = (window_ms if known else DEFAULT_WINDOW_MS) / 1000
    return max(window * THINKING_SHARE - round_trip, window * LEAST_SHARE)


class Turn(NamedTuple):
    actions: np.ndarray
    error: str | None
    ms: float | None


class Turns:
    """Asks a program for its actions, one tick at a time and never for longer than allowed."""

    def __init__(self, executor: Any) -> None:
        self.executor = executor
        self._running: asyncio.Task | None = None    # may still be busy with an earlier tick

    async def decide(self, batch: dict[str, Any], seconds: float) -> Turn:
        started = time.monotonic()
        if self._running is not None and not await self._finished(seconds):
            return self._missed(started)
        self._running = None                         # whatever it found was for an earlier tick
        left = seconds - (time.monotonic() - started)
        if left <= 0:
            return self._missed(started)
        self._running = asyncio.create_task(self.executor.run(batch))
        if not await self._finished(left):
            return self._missed(started)
        task, self._running = self._running, None
        return Turn(task.result(), self.executor.last_error, self.executor.last_duration_ms)

    async def _finished(self, seconds: float) -> bool:
        done, _ = await asyncio.wait({self._running}, timeout=max(0, seconds))
        return bool(done)

    def _missed(self, started: float) -> Turn:
        if getattr(self.executor, "service_url", None):
            error = "本地服务没有响应，本刻无动作；请检查它是否已启动、是否太慢"
        else:
            error = "物种程序没有及时响应（超时），本刻无动作"
        return Turn(np.empty(0, dtype=INTENTION_DTYPE), error, (time.monotonic() - started) * 1000)


class FaultLog:
    """Turns the errors of every tick into one line when trouble lasts, and one when it is over."""

    def __init__(self) -> None:
        self._ticks = 0

    def note(self, error: str | None) -> str | None:
        ticks, self._ticks = self._ticks, self._ticks + 1 if error else 0
        if self._ticks == FAULT_TICKS:
            return f"{error}（仍在线，恢复后会自动继续）"
        return "物种程序已恢复响应" if not error and ticks >= FAULT_TICKS else None


def is_observation(raw: str | bytes) -> bool:
    if isinstance(raw, bytes):
        return raw[:1] == bytes([OBSERVATION])
    return raw.startswith(OBSERVATION_STARTS)


class Inbox:
    """Messages of a connection with their time of arrival. An observation is
    out of date as soon as a newer one waits behind it."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue = asyncio.Queue(WAITING_MESSAGES)
        self._observations = 0
        self._arrived: float | None = None

    async def fill(self, messages: Any) -> None:
        try:
            async for raw in messages:
                self._observations += is_observation(raw)
                await self._queue.put((time.monotonic(), raw))
        except Exception:
            await self._queue.put((None, None))
            raise
        await self._queue.put((None, None))

    async def next(self) -> str | bytes | None:
        """The next message, or None at the end of the connection."""
        self._arrived, raw = await self._queue.get()
        if raw is not None:
            self._observations -= is_observation(raw)
        return raw

    @property
    def has_newer_observation(self) -> bool:
        return self._observations > 0

    @property
    def age(self) -> float:
        """Seconds since the current message arrived."""
        return 0.0 if self._arrived is None else time.monotonic() - self._arrived
