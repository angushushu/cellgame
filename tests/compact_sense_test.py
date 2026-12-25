"""Compact observations are exact, answers come back as sent, and damage or gaps are refused."""
import functools
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from celltide.shared.compact_sense import ANSWER, SenseReceiver, SenseSender, _HEAD
from celltide.shared.entropy import Encoder
from celltide.shared.models import INTENTION_DTYPE
from celltide.shared.observation import expand_observation, to_legacy_batch
from celltide.shared.protocol import ProtocolError, encode_msg
from compact_games import play

WORLDS = {"legacy": None,
          "radius": {"perception": {"model": "radius", "radius": 2, "metric": "euclidean"}},
          "blanket": {"perception": {"model": "blanket"}}}


@functools.lru_cache(maxsize=None)
def game(world="legacy", ticks=34):
    return play(("swarm", "hunter", "grazer"), 64, 48, ticks, 5, WORLDS[world])


def manifest_of(world):
    from celltide.shared.manifest import build_manifest
    return build_manifest({**(WORLDS[world] or {}), "world": {"width": 64, "height": 48}})


def same(found, wanted):
    assert set(found) == set(wanted)
    for key, value in wanted.items():
        if isinstance(value, np.ndarray):
            assert found[key].dtype == value.dtype and found[key].tobytes() == value.tobytes(), key
        else:
            assert found[key] == value and type(found[key]) is type(value), key


def refused(action):
    try:
        action()
    except ProtocolError:
        return True
    return False


def test_observations_and_answers_are_exact_in_every_kind_of_world():
    for world in WORLDS:
        manifest = manifest_of(world)
        for player in (1, 2, 3):
            sender, receiver = SenseSender(manifest), SenseReceiver(manifest)
            for tick in game(world):
                wanted = tick.observations[player]
                same(receiver.read(sender.message(wanted)), wanted)
                rows = tick.answers[player]
                if len(rows):
                    number, back = sender.read_answer(receiver.answer(rows))
                    assert number == tick.number and back.dtype == rows.dtype and np.array_equal(back, rows)


def test_programs_get_the_same_arrays_as_from_an_old_server():
    manifest, sender, receiver = manifest_of("legacy"), SenseSender(manifest_of("legacy")), SenseReceiver(manifest_of("legacy"))
    for tick in game():
        batch = to_legacy_batch(expand_observation(receiver.read(sender.message(tick.observations[1])), manifest))
        for name in ("cells", "neighborhood", "env"):
            wanted = tick.batches[1][name]
            assert batch[name].dtype == wanted.dtype and batch[name].tobytes() == wanted.tobytes(), name
        assert batch["constraints"] == tick.batches[1]["constraints"] and batch["tick"] == tick.number


def test_a_gap_is_noticed_and_starting_afresh_repairs_it():
    manifest, ticks = manifest_of("legacy"), game()
    sender, receiver = SenseSender(manifest), SenseReceiver(manifest)
    receiver.read(sender.message(ticks[0].observations[1]))
    sender.message(ticks[1].observations[1])
    message = sender.message(ticks[2].observations[1])
    assert refused(lambda: receiver.read(message))
    sender.forget()
    wanted = ticks[3].observations[1]
    same(receiver.read(sender.message(wanted)), wanted)
    wanted = ticks[4].observations[1]
    same(receiver.read(sender.message(wanted)), wanted)


def test_damage_is_refused():
    manifest, ticks = manifest_of("legacy"), game()
    sender, rng = SenseSender(manifest), np.random.default_rng(3)
    message = sender.message(ticks[8].observations[1])
    for _ in range(80):
        place = int(rng.integers(0, len(message)))
        damaged = message[:place] + bytes([message[place] ^ int(rng.integers(1, 256))]) + message[place + 1:]
        assert refused(lambda: SenseReceiver(manifest).read(damaged)), place
        assert refused(lambda: SenseReceiver(manifest).read(message[:place])), place


def test_an_unusual_observation_goes_the_long_way():
    manifest, ticks = manifest_of("legacy"), game()
    sender, receiver = SenseSender(manifest), SenseReceiver(manifest)
    usual = ticks[8].observations[1]
    receiver.read(sender.message(usual))
    assert sender.message({**usual, "extra": np.zeros(3)}) is None
    assert sender.message({**usual, "tiles": usual["tiles"][:-1]}) is None
    assert sender.message({key: value for key, value in usual.items() if key != "blocks"}) is None
    same(receiver.read(sender.message(usual)), usual)


def test_a_dead_species_is_fine():
    manifest, ticks = manifest_of("legacy"), game()
    sender, receiver = SenseSender(manifest), SenseReceiver(manifest)
    receiver.read(sender.message(ticks[8].observations[1]))
    empty = {**ticks[9].observations[1]}
    empty = {key: value[:0] if isinstance(value, np.ndarray) else value for key, value in empty.items()}
    same(receiver.read(sender.message(empty)), empty)
    none = np.empty(0, dtype=INTENTION_DTYPE)
    assert len(sender.read_answer(receiver.answer(none))[1]) == 0
    same(receiver.read(sender.message(ticks[10].observations[1])), ticks[10].observations[1])


def test_answers_from_strangers_are_refused():
    manifest, ticks = manifest_of("legacy"), game()
    sender, receiver = SenseSender(manifest), SenseReceiver(manifest)
    assert refused(lambda: sender.read_answer(b"")) and refused(lambda: sender.read_answer(bytes(50)))
    receiver.read(sender.message(ticks[8].observations[1]))
    rows = ticks[8].answers[1]
    good = receiver.answer(rows)
    assert refused(lambda: sender.read_answer(good[:-1])) and refused(lambda: sender.read_answer(good + bytes(1 << 20)))
    assert refused(lambda: sender.read_answer(_HEAD.pack(ANSWER, 5) + good[_HEAD.size:]))
    endless = Encoder()
    endless.numbers(1, [1 << 30])
    assert refused(lambda: sender.read_answer(_HEAD.pack(ANSWER, 0) + endless.finish()))
    rng = np.random.default_rng(6)
    for _ in range(200):
        place = int(rng.integers(_HEAD.size, len(good)))
        changed = good[:place] + bytes([good[place] ^ 1 << int(rng.integers(0, 8))]) + good[place + 1:]
        try:
            _, back = sender.read_answer(changed)
        except ProtocolError:
            continue
        # A number may differ, which is a client's right; it still speaks for its own cells only.
        own = {(cell["x"], cell["y"]) for cell in ticks[8].observations[1]["cells"]}
        assert back.dtype == INTENTION_DTYPE and {(row["src_x"], row["src_y"]) for row in back} <= own
    foreign = rows.copy()
    foreign["src_x"] = 63
    assert receiver.answer(foreign) is None
    odd = np.repeat(rows[:1], 2)
    odd["tgt_x"], odd["strength"], odd["param"] = [-5, 60], [3, -7], [2 ** 31 - 1, -1]
    assert np.array_equal(sender.read_answer(receiver.answer(odd))[1], odd)


def test_it_is_small():
    manifest = manifest_of("legacy")
    sender, receiver = SenseSender(manifest), SenseReceiver(manifest)
    sizes, before, answers = [], [], []
    for tick in game():
        message = sender.message(tick.observations[1])
        receiver.read(message)
        sizes.append(len(message))
        before.append(len(encode_msg("sense_batch", **tick.batches[1], local_observation=tick.observations[1])))
        answers.append(len(receiver.answer(tick.answers[1])))
    assert np.mean(sizes[1:]) * 25 < np.mean(before[1:]), (sizes, before)
    assert np.mean(sizes[1:]) < 6 * np.mean([len(tick.observations[1]["cells"]) for tick in game()]) + 100, sizes
    assert max(sizes[1:]) < sizes[0] * 2 and np.mean(answers) < 120, (sizes, answers)


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("COMPACT SENSE TEST PASSED")
