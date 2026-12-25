"""The entropy coder returns what went in, close to the information in it, and refuses damaged data."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from celltide.shared.entropy import Decoder, Encoder, Model
from celltide.shared.protocol import ProtocolError


def round_trip(parts):
    """parts: (contexts, size, context of each symbol, symbols)."""
    encoder = Encoder()
    for contexts, size, context, symbols in parts:
        encoder.symbols(Model(contexts, size), context, symbols)
    data = encoder.finish()
    decoder = Decoder(data)
    for contexts, size, context, symbols in parts:
        assert np.array_equal(decoder.symbols(Model(contexts, size), context), symbols)
    decoder.finish()
    return data


def test_every_length_and_alphabet():
    rng = np.random.default_rng(1)
    for n in (0, 1, 2, 63, 64, 65, 1000, 5000, 70000):
        for size in (2, 7, 256):
            context = rng.integers(0, 5, n)
            round_trip([(5, size, context, rng.integers(0, size, n))])


def test_several_parts_share_one_message():
    rng = np.random.default_rng(2)
    parts = [(3, 10, rng.integers(0, 3, n), rng.integers(0, 10, n)) for n in (0, 5, 777, 1, 4100, 30)]
    round_trip(parts)


def test_size_is_close_to_the_information():
    rng = np.random.default_rng(3)
    n = 200_000
    context = rng.integers(0, 2, n)
    chance = np.array([0.02, 0.4])[context]
    symbols = (rng.random(n) < chance).astype(np.int64)
    ideal = -np.log2(np.where(symbols == 1, chance, 1 - chance)).sum() / 8
    size = len(round_trip([(2, 2, context, symbols)]))
    assert size < ideal * 1.02 + 200, (size, ideal)
    # Something that never happens costs next to nothing.
    assert len(round_trip([(1, 2, np.zeros(n, dtype=int), np.zeros(n, dtype=int))])) < 600


def test_integers_of_any_size():
    rng = np.random.default_rng(4)
    values = np.concatenate([rng.integers(-3, 4, 500), rng.integers(-(2 ** 33), 2 ** 33, 200),
                             [0, 15, 16, -16, 2 ** 32 - 1, -(2 ** 32)]])
    context = rng.integers(0, 4, len(values))
    encoder = Encoder()
    encoder.integers(Model.integers(4), context, values)
    encoder.integers(Model.integers(4), context, abs(values), signed=False)
    encoder.bits(np.array([3, 0, 10, 32]), np.array([5, 0, 1023, 2 ** 32 - 1]))
    encoder.numbers(3, [-7, 0, 123456])
    encoder.text("细胞 tide")
    decoder = Decoder(encoder.finish())
    assert np.array_equal(decoder.integers(Model.integers(4), context), values)
    assert np.array_equal(decoder.integers(Model.integers(4), context, signed=False), abs(values))
    assert decoder.bits(np.array([3, 0, 10, 32])).tolist() == [5, 0, 1023, 2 ** 32 - 1]
    assert decoder.numbers(3) == [-7, 0, 123456]
    assert decoder.text() == "细胞 tide"
    decoder.finish()


def test_damaged_data_is_refused():
    rng = np.random.default_rng(5)
    context = np.zeros(3000, dtype=int)
    symbols = rng.integers(0, 6, 3000)
    data = round_trip([(1, 6, context, symbols)])
    broken = [b"", data[:10], data[:-1], data + b"x", b"\xff" * len(data)]
    for place in range(0, len(data), 97):
        broken.append(data[:place] + bytes([data[place] ^ 0x10]) + data[place + 1:])
    for candidate in broken:
        try:
            decoder = Decoder(candidate)
            decoder.symbols(Model(1, 6), context)
            decoder.finish()
        except ProtocolError:
            continue
        raise AssertionError("damaged data was accepted")


def test_encoder_refuses_symbols_outside_the_alphabet():
    for context, symbols in (([0], [6]), ([1], [0]), ([0], [-1])):
        try:
            Encoder().symbols(Model(1, 6), np.array(context), np.array(symbols))
        except ValueError:
            continue
        raise AssertionError("accepted")


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("ENTROPY TEST PASSED")
