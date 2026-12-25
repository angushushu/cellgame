"""The compact map stream rebuilds real games, tells receivers when they missed something, and refuses damage."""
import functools
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from celltide.client.state_frame import FOOD_SCALE
from celltide.server import ecosystem, wildlife
from celltide.server.sim_process import create_world
from celltide.server.world import VISUAL_LIMITS
from celltide.shared import compact_food, compact_records
from celltide.shared.compact_map import CHECK_EVERY, LAYERS, MapReceiver, MapSender
from celltide.shared.manifest import build_manifest
from celltide.shared.models import WorldArrays
from celltide.shared.protocol import ProtocolError
from compact_games import play

FOOD_ERROR = compact_food.TOLERANCE / compact_food.UNIT + 1e-6


@functools.lru_cache(maxsize=None)
def game(width=64, height=48, ticks=45, seed=5):
    return play(("swarm", "hunter", "grazer"), width, height, ticks, seed)


def sender_of(tick):
    return MapSender(tick.world, tick.number, tick.organisms)


def send(sender, tick):
    delta = tick.delta
    return sender.delta(tick.world, tick.number, delta["visual_events"], delta["organism_updates"], delta["organism_removed"])


def check_world(receiver, tick):
    seen, world = receiver.world(), tick.world
    for name in LAYERS:
        assert np.array_equal(getattr(seen, name), getattr(world, name)), name
        assert getattr(seen, name).dtype == getattr(world, name).dtype, name
    shown = lambda food: np.clip(food * FOOD_SCALE, 0, 255).astype(np.uint8)
    assert np.array_equal(shown(seen.env_food) > 0, shown(world.env_food) > 0)
    assert np.abs(seen.env_food - world.env_food).max() <= FOOD_ERROR
    assert receiver.picture.tick == tick.number and receiver.picture.organisms == tick.organisms


def test_a_game_arrives_as_it_was_played():
    for width, height in ((64, 48), (37, 90)):
        ticks = game(width, height)
        sender, receiver = sender_of(ticks[0]), MapReceiver()
        receiver.read(sender.snapshot())
        check_world(receiver, ticks[0])
        for tick in ticks[1:]:
            update = receiver.read(send(sender, tick))
            check_world(receiver, tick)
            assert sorted(update.events) == sorted(tick.delta["visual_events"])
            assert update.organism_updates == tick.delta["organism_updates"]
            assert sorted(update.organism_removed) == sorted(tick.delta["organism_removed"])


def test_a_late_receiver_joins_the_same_stream():
    ticks = game()
    sender, first, late = sender_of(ticks[0]), MapReceiver(), MapReceiver()
    first.read(sender.snapshot())
    for i, tick in enumerate(ticks[1:]):
        message = send(sender, tick)
        first.read(message)
        if i == 20:
            late.read(sender.snapshot())
        elif i > 20:
            late.read(message)
            check_world(late, tick)
    for name in LAYERS:
        assert np.array_equal(first.picture.layers[name], late.picture.layers[name])
    assert np.array_equal(first.picture.food, late.picture.food)


def test_a_missed_message_is_noticed_and_a_snapshot_repairs_it():
    ticks = game()
    sender, receiver = sender_of(ticks[0]), MapReceiver()
    receiver.read(sender.snapshot())
    before = receiver.picture
    send(sender, ticks[1])
    for message in (send(sender, ticks[2]), b"", b"\x02", b"\x07" + bytes(40)):
        try:
            receiver.read(message)
        except ProtocolError:
            assert receiver.picture is before
            continue
        raise AssertionError("a gap went unnoticed")
    receiver.read(sender.snapshot())
    receiver.read(send(sender, ticks[3]))
    check_world(receiver, ticks[3])


def test_damaged_messages_never_do_anything_but_fail():
    ticks = game()
    sender = sender_of(ticks[0])
    snapshot = sender.snapshot()
    delta = send(sender, ticks[1])
    rng = np.random.default_rng(1)
    for message, whole in ((snapshot, True), (delta, False)):
        for _ in range(60):
            receiver = MapReceiver()
            if not whole:
                receiver.read(snapshot)
            place = int(rng.integers(0, len(message)))
            damaged = message[:place] + bytes([message[place] ^ int(rng.integers(1, 256))]) + message[place + 1:]
            if rng.random() < .2:
                damaged = message[:place]
            try:
                receiver.read(damaged)
            except ProtocolError:
                continue
            raise AssertionError(f"damage at {place} of {len(message)} was accepted")


def test_a_wrong_picture_is_noticed_within_some_ticks():
    ticks = game()
    sender, receiver = sender_of(ticks[0]), MapReceiver()
    receiver.read(sender.snapshot())
    picture = receiver.picture
    blocks = picture.layers["blocks"].copy()
    blocks[7] ^= 1
    receiver.picture = picture._replace(layers={**picture.layers, "blocks": blocks})
    for count, tick in enumerate(ticks[1:], start=1):
        try:
            receiver.read(send(sender, tick))
        except ProtocolError:
            assert count <= CHECK_EVERY
            return
    raise AssertionError("never noticed")


def test_unusual_worlds_and_records_survive():
    tick = game()[0]
    world = WorldArrays(9, 5)
    sender, receiver = MapSender(world, 3, {}), MapReceiver()
    receiver.read(sender.snapshot())
    world = world.copy()
    world.owner[2, 3], world.species[2, 3], world.state[2, 3] = 7, -4, 2 ** 32 - 1
    world.energy[2, 3], world.organism[2, 3], world.bonds[2, 3] = -32768, 2 ** 31 - 1, 255
    world.env_food[0] = 1000.5
    world.fauna[4, 8], world.blocks[4, 0], world.env_temp[:] = 9, 200, 39
    records = {"2147483647": {"id": 2147483647, "note": "新"}, "x": {"id": 1}, "12": {**next(iter(tick.organisms.values())), "id": 12}}
    events = [["attack", 8, 4, 0, 0, 7, 3], ["birth", 3, 2, 3, 2, 7, 0], ["birth", 3, 2, 3, 2, 7, 0]]
    update = receiver.read(sender.delta(world, 9, events, records, ["5"]))
    assert update.organism_updates == records and update.organism_removed == ["5"]
    assert sorted(update.events) == sorted(events)
    for name in ("owner", "species", "state", "energy", "organism", "bonds", "fauna", "blocks"):
        assert np.array_equal(getattr(receiver.world(), name), getattr(world, name)), name
    assert np.array_equal(receiver.world().env_food > 0, world.env_food > 0)
    update = receiver.read(sender.delta(WorldArrays(9, 5), 10, [], {}, []))
    assert not receiver.world().owner.any() and update.organism_updates == {}


def test_it_is_small():
    """A quiet tick of this little world used to take over 20 KB."""
    ticks = game()
    sender = sender_of(ticks[0])
    sizes = {tick.number: len(send(sender, tick)) for tick in ticks[1:]}
    assert np.mean([size for number, size in sizes.items() if number % 10]) < 900, sizes
    assert max(sizes.values()) < 1500, sizes


def test_the_formula_is_the_games():
    """If this fails the game's numbers changed: update compact_food.py and raise compact_map.FORMAT."""
    assert np.allclose(compact_food.FERTILITY / 100, ecosystem.FERTILITY)
    assert np.allclose(compact_food.CAPACITY / compact_food.UNIT, ecosystem.FOOD_CAPACITY)
    assert compact_food.SPROUT == ecosystem.SPROUT_FOOD * compact_food.UNIT
    assert (compact_food.CHANGE[2:5] == -wildlife.BITE[1:] * compact_food.UNIT).all()
    assert (compact_food.CHANGE[8:11] == wildlife.CARCASS_FOOD[1:] * compact_food.UNIT).all()
    warm = np.arange(-5, 45, .5)
    share = np.clip(np.minimum(warm * 16 - compact_food.FROST, compact_food.SCORCH - warm * 16), 0, compact_food.FULL)
    assert np.allclose(share / compact_food.FULL, ecosystem.growth_factor(warm))
    assert set(compact_records.KINDS) == set(VISUAL_LIMITS)
    world, _ = create_world({"manifest": build_manifest({"world": {"width": 64, "height": 64}}), "seed": 4,
                             "world_rules_path": str(ROOT / "server" / "default_world_rules.py")})
    food = np.where(world.arrays.env_food > 0, world.arrays.env_food, 0)
    flat = compact_food.Tiles(world.arrays.env_biome.ravel().astype(np.int64),
                              ((world.arrays.env_material < 2) & (world.arrays.blocks == 0)).ravel(), None)
    guess = compact_food.grown(np.round(food * 32).ravel().astype(np.int64), 10,
                               (ecosystem.growth_factor(world.arrays.env_temp) * compact_food.FULL).ravel().astype(np.int64), flat)
    no_luck = type("NoLuck", (), {"random": staticmethod(lambda shape: np.ones(shape))})()
    ecosystem.grow_plants(world.arrays, no_luck, 10)
    assert np.abs(guess / 32 - world.arrays.env_food.ravel()).max() < .06


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("COMPACT MAP TEST PASSED")
