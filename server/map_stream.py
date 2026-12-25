"""The compact map for everyone who asked for it (format: shared/compact_map.py).

All of them share one stream: a tick is encoded once, however many are watching.
The stream only knows the map as of its last message, so the server's copy of
the world may only change inside ``changing()``.
"""
from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from typing import Any

from celltide.shared.compact_map import MapSender
from celltide.shared.models import WorldArrays

RESTART_SECONDS = 2.0        # a receiver gets at most one new snapshot in this time


class MapStream:
    def __init__(self, log: Callable[[str], None]) -> None:
        self._log = log
        self.expected: set[Any] = set()         # websockets that want the compact map, not the long form
        self.receivers: set[Any] = set()        # those of them that have the map as of the last message
        self._sender: MapSender | None = None
        self._lock = asyncio.Lock()
        self._started: dict[Any, float] = {}    # when each receiver last got a snapshot
        self._sending: set[asyncio.Task] = set()

    @contextlib.asynccontextmanager
    async def changing(self):
        """Hold the stream still while the server's world changes."""
        async with self._lock:
            yield

    async def join(self, ws: Any, world: WorldArrays, tick: int, organisms: dict[str, dict]) -> None:
        """Send this receiver the whole map, and every delta from then on. Also repairs a broken picture."""
        now = time.monotonic()
        if now - self._started.get(ws, -RESTART_SECONDS) < RESTART_SECONDS:
            return
        self._started[ws] = now
        async with self._lock:
            if self._sender is None:
                self._sender = await asyncio.to_thread(MapSender, world, tick, organisms)
            snapshot = await asyncio.to_thread(self._sender.snapshot)
            self.receivers.add(ws)
            # A task of its own, so a slow receiver does not hold up the world. It starts
            # before any later delta is sent, and messages keep the order of their send().
            sending = asyncio.create_task(self._send(ws, snapshot))
            self._sending.add(sending)
            sending.add_done_callback(self._sending.discard)

    def leave(self, ws: Any) -> None:
        self.expected.discard(ws)
        self.receivers.discard(ws)
        self._started.pop(ws, None)

    async def _send(self, ws: Any, message: bytes) -> None:
        try:
            await ws.send(message)
        except Exception:  # noqa: BLE001 - it left; its own handler tidies up
            self.leave(ws)

    async def delta(self, world: WorldArrays, delta: dict[str, Any]) -> bytes | None:
        """The message for a tick that just changed the world, or None if nobody receives any.
        Call inside changing(). If it cannot be made, nobody receives compact messages any
        more: the long form of the same delta fits what they have."""
        if self.receivers:
            try:
                return await asyncio.to_thread(self._sender.delta, world, delta["tick"], delta["visual_events"],
                                               delta["organism_updates"], delta["organism_removed"])
            except Exception as exc:  # noqa: BLE001 - the world must go on
                self._log(f"compact map failed, using the long form: {exc!r}")
                self.expected -= self.receivers
                self.receivers.clear()
        self._sender = None          # starts afresh with the next receiver
        return None
