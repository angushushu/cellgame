"""The native species: company for a player who is alone in the world.

A single species never fights, so its design is never tested. While exactly one
person plays, a hunting species joins a little after them. It is an ordinary
player: it connects through the game port, sees what every player sees and runs
its rules in its own process (server.properties: natives=solo|off). It plays the
species lab's hunter flowchart, so whoever loses to it can open its design.

It belongs to the person it came for: when they leave or reseed, it leaves too
and a new one comes for the new game, so nobody restarts next to a giant. When
it dies out, another comes after a while. A second person does not chase it
away, but as long as they stay no new one comes.
"""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from cellgame.client.executor import RuleExecutor
from cellgame.client.net import ClientState, GameClient
from cellgame.species.flow_design import design_source, presets

if TYPE_CHECKING:
    from cellgame.server.net import GameServer

NATIVE_PRESET = "hunter"
NATIVE_NAME = "原住民（捕食者）"
NATIVE_COLOR = "#67C9EA"
ARRIVE_TICKS = 25     # a newcomer first sees their own species grow
RETURN_TICKS = 60     # after the last one died out
CHECK_SECONDS = 0.5


def local_url(host: str, port: int) -> str:
    """The game server's own address as seen from this computer."""
    if host in ("", "0.0.0.0"):
        host = "127.0.0.1"
    elif host == "::":
        host = "::1"
    return f"ws://[{host}]:{port}" if ":" in host else f"ws://{host}:{port}"


class Visits:
    """When the native comes and goes; no connections, only the decision."""

    def __init__(self) -> None:
        self.host: int | None = None   # the person it is here for (or on its way to)
        self.due = 0                   # tick at which it arrives
        self.settled = False           # it has had cells

    def decide(self, tick: int, others: set[int], here: bool, cells: int) -> str | None:
        """"come", "leave" or None. ``others`` are all other player ids; ``here``
        says whether the native is in the world, with ``cells`` cells."""
        if here:
            if self.host not in others:
                self.host, self.settled = None, False
                return "leave"
            if cells > 0:
                self.settled = True
            elif self.settled:
                self.settled, self.due = False, tick + RETURN_TICKS
                return "leave"
            return None
        if len(others) != 1:
            self.host = None
            return None
        person = next(iter(others))
        if person != self.host:
            self.host, self.due = person, tick + ARRIVE_TICKS
        return "come" if tick >= self.due else None


class Natives:
    def __init__(self, server: GameServer) -> None:
        self.server = server
        self.visits = Visits()
        self.executor: RuleExecutor | None = None   # started for the first visit
        self.state: ClientState | None = None
        self.session: asyncio.Task | None = None

    async def run(self) -> None:
        try:
            while True:
                await asyncio.sleep(CHECK_SECONDS)
                try:
                    await self.step()
                except Exception as exc:  # noqa: BLE001 - the world goes on without a native
                    self.server.log(f"原住民出错：{exc}")
                    return
        finally:
            await self.leave()
            if self.executor is not None:
                self.executor.close()

    async def step(self) -> None:
        if self.session is not None and self.session.done():
            await self.leave()         # it was disconnected, e.g. for being too slow
        here = self.session is not None
        own = self.state.player_id if self.state is not None else None
        if here and own is None:
            return                     # still connecting
        others = set(self.server.players) - {own}
        move = self.visits.decide(self.server.world_tick, others, here, self.server.cells_of(own))
        if move == "come":
            await self.come()
        elif move == "leave":
            await self.leave()

    async def come(self) -> None:
        if self.executor is None:
            executor = RuleExecutor()
            await asyncio.to_thread(executor.load, design_source(presets()[NATIVE_PRESET]["design"]))
            self.executor = executor
        self.state = ClientState()
        self.state.player_color = NATIVE_COLOR
        client = GameClient(self.state, self.executor)
        self.session = asyncio.create_task(
            client.connect_and_run(local_url(self.server.host, self.server.port), NATIVE_NAME))

    async def leave(self) -> None:
        session, state = self.session, self.state
        self.session = self.state = None
        if session is not None:
            if state is not None and state.ws is not None:
                await state.ws.close()
            else:
                session.cancel()       # still connecting
            await asyncio.gather(session, return_exceptions=True)
        if state is not None:
            state.orders.close()
