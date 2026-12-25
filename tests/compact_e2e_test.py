"""The compact messages over a real connection: a client plays with them, recovers
when it loses its place, and old and new clients and servers still understand each other."""
import asyncio
import contextlib
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from celltide.client import net
from celltide.client.executor import to_intentions
from celltide.client.rule_loader import load_rule
from celltide.shared.compact_map import FORMAT, LAYERS, MapReceiver
from celltide.shared.protocol import b64_to_array, decode_msg, encode_msg
from celltide.shared.tick_utils import apply_delta

try:
    from websockets.asyncio.client import connect
except ImportError:  # websockets < 13
    from websockets.client import connect

PORT, HTTP_PORT = 19465, 19466
URL = f"ws://127.0.0.1:{PORT}"
LIMIT = 32 * 1024 * 1024


class Program:
    """Runs a species in this process."""

    def __init__(self, name):
        self.decide = load_rule((ROOT / "species" / f"{name}.py").read_text(encoding="utf-8"))
        self.ns, self.last_duration_ms, self.last_error = {"on": True}, 0, None

    async def run(self, batch):
        size = batch["observation"]["tiles"]["x"].max(initial=0) + 1, batch["observation"]["tiles"]["y"].max(initial=0) + 1
        return to_intentions(self.decide(batch["cells"], batch["neighborhood"], batch["env"], batch["constraints"],
                                         batch["tick"], observation=batch["observation"]), batch["cells"], *map(int, size))


@contextlib.contextmanager
def server(*options):
    process = subprocess.Popen(
        [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(PORT), "--http-port", str(HTTP_PORT),
         "--tick-ms", "300", "--world-size", "96", "--natives", "off", *options],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


LONG_FORMS = {"world_snapshot", "world_delta", "sense_batch", "observation"}


async def until(condition, seconds=20):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "it never happened"
        await asyncio.sleep(.05)


@contextlib.asynccontextmanager
async def player(name="grazer"):
    """A real client that plays; it counts what it receives in the compact form."""
    state = net.ClientState()
    game = net.GameClient(state, Program(name))
    game.compact_messages, game.other_messages = [], set()
    read, handle = game.handle_compact, game.handle

    async def counted(raw):
        game.compact_messages.append(raw)
        await read(raw)

    async def noted(kind, payload):
        game.other_messages.add(kind)
        await handle(kind, payload)

    game.handle_compact, game.handle = counted, noted
    for _ in range(100):               # the server may still be starting
        try:
            async with connect(URL):
                break
        except OSError:
            await asyncio.sleep(.1)
    session = asyncio.create_task(game.connect_and_run(URL, "tester"))
    try:
        yield game
    finally:
        session.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await session


@contextlib.contextmanager
def far_away():
    """Clients take the server for a remote one."""
    original, net.compression_for = net.compression_for, lambda url: "deflate"
    try:
        yield
    finally:
        net.compression_for = original


async def next_map(ws):
    """The next old-form map message as (type, payload)."""
    while True:
        kind, payload = decode_msg(await asyncio.wait_for(ws.recv(), 10))
        if kind in ("world_snapshot", "world_delta"):
            return kind, payload


async def a_player_sees_what_an_old_spectator_sees():
    async with player("swarm") as game, connect(f"{URL}/spectate", max_size=LIMIT) as old:
        state, world = game.state, None
        await until(lambda: state.world is not None and state.tick > 2)
        kind, payload = await next_map(old)
        assert kind == "world_snapshot"
        world = {name: b64_to_array(array).copy() for name, array in payload["arrays"].items()}
        view = type("View", (), world)()
        compared = 0
        for _ in range(14):
            _, delta = await next_map(old)
            apply_delta(view, delta["changes"])
            for name, layer in delta["environment"].items():
                setattr(view, name, layer)
            await until(lambda: state.tick >= delta["tick"], 5)
            if state.tick == delta["tick"]:
                compared += 1
                for name in LAYERS:
                    assert np.array_equal(getattr(state.world, name), getattr(view, name)), name
                assert np.abs(state.world.env_food - view.env_food).max() <= .26
                assert set(state.organism_stats) == {str(i) for i in np.unique(view.organism) if i}
        assert compared > 5 and state.last_sense_cells > 1, (compared, state.last_sense_cells)
        assert state.last_exec_error is None and state.visual_seq > 0
        assert not [text for _, text in state.log if "错误" in text or "同步" in text], state.log
        assert not game.other_messages & LONG_FORMS, game.other_messages
        quiet = [len(message) for message in game.compact_messages if message[0] == 2]
        assert np.median(quiet) < 600, quiet


async def a_client_that_lost_its_place_recovers():
    async with player() as game:
        state = game.state
        await until(lambda: state.tick > 3)
        game.map_receiver, game.sense_receiver = MapReceiver(), net.SenseReceiver(state.manifest)
        await until(lambda: any("重新同步" in text for _, text in state.log))
        await until(lambda: game.map_receiver.picture is not None and state.tick > game.map_receiver.picture.tick - 1)
        tick = state.tick
        await until(lambda: state.tick > tick + 8 and state.last_sense_tick > tick + 8)
        assert state.last_sense_cells > 0, "it died while it was lost"
        # Asking for whole maps all the time gets one now and then.
        before = len([m for m in game.compact_messages if m[0] == 1])
        for _ in range(30):
            await state.ws.send(encode_msg("resync"))
        await asyncio.sleep(1)
        assert len([m for m in game.compact_messages if m[0] == 1]) <= before + 1


async def a_player_is_welcomed_first():
    """What the world sends before that, a client could not read."""
    from types import SimpleNamespace
    from celltide.server.net import GameServer

    server = GameServer.__new__(GameServer)
    sent, player = [], {"compact": True, "sense": None}
    server.players = {1: player}

    async def send_to_player(pid, message):
        sent.append((pid, message))

    server.send_to_player = send_to_player
    await server.publish_observation(1, {"tick": 5})
    await server.publish_observation(2, {"tick": 5})
    assert not sent and "last_observation_tick" not in player
    restarts = []
    player["sense"] = SimpleNamespace(message=lambda observation: b"short", forget=lambda: restarts.append(1))
    player["lost"] = True
    for tick in (6, 7):
        await server.publish_observation(1, {"tick": tick})
    assert sent == [(1, b"short")] * 2 and restarts == [1] and player["last_observation_tick"] == 7
    player["sense"].message = lambda observation: None
    await server.publish_observation(1, {"tick": 8})
    assert decode_msg(sent[-1][1]) == ("observation", {"tick": 8})


async def an_old_client_gets_the_old_messages():
    async with connect(URL, max_size=LIMIT) as ws:
        await ws.send(encode_msg("hello", player_name="old", protocol_version=2))
        seen = set()
        while not {"welcome", "world_snapshot", "sense_batch", "world_delta"} <= seen:
            raw = await asyncio.wait_for(ws.recv(), 10)
            assert isinstance(raw, str)
            seen.add(decode_msg(raw)[0])
        # Compact answers were not agreed on.
        await ws.send(b"\x04" + bytes(20))
        while decode_msg(await asyncio.wait_for(ws.recv(), 10))[1].get("code") != "bad_intentions":
            pass


async def a_spectator_can_ask_for_the_compact_map():
    async with connect(f"{URL}/spectate?compact={FORMAT}", max_size=LIMIT) as ws:
        receiver, ticks = MapReceiver(), []
        while len(ticks) < 4:
            raw = await asyncio.wait_for(ws.recv(), 10)
            if isinstance(raw, bytes):
                receiver.read(raw)
                ticks.append(receiver.picture.tick)
        assert ticks == list(range(ticks[0], ticks[0] + 4))
    async with connect(f"{URL}/spectate?compact={FORMAT + 1}", max_size=LIMIT) as ws:
        assert (await next_map(ws))[0] == "world_snapshot"


async def a_new_client_plays_on_an_old_server():
    """An old server ignores the wish and says nothing about it."""
    original, net.COMPACT_FORMAT = net.COMPACT_FORMAT, "unknown to the server"
    try:
        async with player() as game:
            await until(lambda: game.state.tick > 6 and game.state.last_sense_tick > 6)
            assert game.state.last_sense_cells > 0 and game.sense_receiver is None and not game.compact_messages
    finally:
        net.COMPACT_FORMAT = original


async def a_player_with_limited_sight_uses_it_too(model):
    async with player() as game:
        state = game.state
        await until(lambda: state.last_sense_tick > 8)
        assert state.manifest["perception"]["model"] == model
        assert state.last_sense_cells > 0 and {message[0] for message in game.compact_messages} == {3}
        assert not game.other_messages & LONG_FORMS, game.other_messages
        assert (state.seen == 1).any() and state.last_exec_error is None
        assert not [text for _, text in state.log if "错误" in text], state.log


async def a_broken_encoder_does_not_stop_the_world():
    from celltide.server.map_stream import MapStream
    from celltide.shared.models import WorldArrays

    class Socket:
        def __init__(self):
            self.got = []

        async def send(self, message):
            self.got.append(message)

    lines, socket = [], Socket()
    stream, world = MapStream(lines.append), WorldArrays(16, 16)
    stream.expected.add(socket)
    await stream.join(socket, world, 1, {})
    await asyncio.sleep(0)
    MapReceiver().read(socket.got[0])
    async with stream.changing():
        assert await stream.delta(world, {"tick": 2, "visual_events": 5, "organism_updates": {}, "organism_removed": []}) is None
    assert not stream.receivers and not stream.expected and "long form" in lines[0]


async def all_in_the_usual_world():
    await a_player_sees_what_an_old_spectator_sees()
    await a_client_that_lost_its_place_recovers()
    await an_old_client_gets_the_old_messages()
    await a_spectator_can_ask_for_the_compact_map()
    await a_new_client_plays_on_an_old_server()


def main():
    asyncio.run(a_broken_encoder_does_not_stop_the_world())
    asyncio.run(a_player_is_welcomed_first())
    with far_away():
        with server():
            asyncio.run(all_in_the_usual_world())
        for model in ("radius", "blanket"):
            with server("--perception", model):
                asyncio.run(a_player_with_limited_sight_uses_it_too(model))
    print("COMPACT E2E TEST PASSED")


if __name__ == "__main__":
    main()
