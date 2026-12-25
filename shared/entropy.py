"""An adaptive entropy coder: symbols in, close to their information content out.

A message is a series of symbols. Before each one, both sides know its *context*
(what is around it on the map, say). A Model counts which symbols followed each
context so far in the message, and those counts are the prediction: a symbol
expected with probability p costs log2(1/p) bits. No tables are sent; the
receiver learns the same counts from what it has already decoded.

The bits are written with rANS (range asymmetric numeral systems, J. Duda,
arXiv:1311.2540), which unlike Huffman codes can spend a fraction of a bit.
Two choices make it fast enough in NumPy:

- Symbol i belongs to lane i % lanes, and every lane is a coder of its own, so
  whole groups of symbols are coded with a few array operations.
- Counts change between blocks of symbols, not after each symbol. Blocks grow,
  so early on, when the most is learned, that happens often.

Only integer arithmetic is used, so every computer predicts the same. The
browser's decoder is shared/compact_entropy.js; tests/compact_js_test.py holds the two together.

  varint             number of symbols
  uint32 x lanes     states of the lanes (none without symbols)
  varint             number of words
  uint16 x words     coded symbols
  the rest           plain bits, first bit highest, padded with zeros
"""
from __future__ import annotations

import numpy as np

from .protocol import ProtocolError

TOTAL_BITS = 15
TOTAL = 1 << TOTAL_BITS       # the probabilities of a context are fractions of this
LOW = 1 << 16                 # a state stays in [LOW, LOW * 65536)
MAX_SYMBOLS = 1 << 24         # far more than any map needs; bounds a hostile message
EVIDENCE = 24                 # how much one sighting outweighs the initial "anything is possible"
FIRST_BLOCK = 64
# Whole numbers: small ones are a symbol each, larger ones a symbol for their
# length and then plain bits.
SMALL = 16
INTEGER_SYMBOLS = 48
MAX_LENGTH = 36


def lanes_for(symbols: int) -> int:
    """More lanes are faster but cost about three bytes each."""
    for limit, lanes in ((16384, 4), (65536, 16), (524288, 64)):
        if symbols < limit:
            return lanes
    return 256


class Model:
    """What has followed each context so far."""

    def __init__(self, contexts: int, size: int):
        self.contexts, self.size = contexts, size
        self.counts = np.zeros((contexts, size), dtype=np.int64)

    @classmethod
    def integers(cls, contexts: int = 1) -> Model:
        """For whole numbers, of which 0 is the likeliest: most predictions are right."""
        model = cls(contexts, INTEGER_SYMBOLS)
        model.counts[:, 0] = 1
        return model

    def edges(self) -> np.ndarray:
        """Per context, where each symbol's share of TOTAL begins, and TOTAL at the end."""
        weight = self.counts * EVIDENCE + 1
        share = 1 + weight * (TOTAL - self.size) // weight.sum(axis=1, keepdims=True)
        likeliest = np.argmax(self.counts, axis=1)
        share[np.arange(self.contexts), likeliest] += TOTAL - share.sum(axis=1)
        edges = np.zeros((self.contexts, self.size + 1), dtype=np.int64)
        np.cumsum(share, axis=1, out=edges[:, 1:])
        return edges

    def learn(self, context: np.ndarray, symbols: np.ndarray) -> None:
        self.counts += np.bincount(context * self.size + symbols,
                                   minlength=self.counts.size).reshape(self.counts.shape)

    @staticmethod
    def blocks(n: int):
        """(start, end) of runs coded with unchanged counts. Every call starts with
        short ones: it may bring contexts that were never seen before."""
        start = 0
        while start < n:
            end = min(n, start + max(FIRST_BLOCK, start // 4))
            yield start, end
            start = end


def _groups(start: int, end: int, lanes: int):
    """Split symbols start..end where the lanes wrap around."""
    while start < end:
        stop = min(end, (start // lanes + 1) * lanes)
        yield start, stop
        start = stop


def _varint(value: int) -> bytes:
    out = bytearray()
    while value > 127:
        out.append(value & 127 | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def _whole(values) -> np.ndarray:
    return np.asarray(values, dtype=np.int64).ravel()


class Encoder:
    """Writes a message. A Decoder has the same methods, so one function that
    describes a message can both write it and read it: it passes the values when
    ``writing`` and gets them back either way."""

    writing = True

    def __init__(self) -> None:
        self._begin: list[np.ndarray] = []   # per block: where the symbols' shares begin
        self._share: list[np.ndarray] = []   # ... and how large they are
        self._bits: list[np.ndarray] = []
        self._numbers = Model.integers()

    def symbols(self, model: Model, context, values) -> np.ndarray:
        """Values below model.size, one per context."""
        context, values = _whole(context), _whole(values)
        if len(context) != len(values):
            raise ValueError("one context per symbol")
        if len(values) and (values.min() < 0 or values.max() >= model.size
                            or context.min() < 0 or context.max() >= model.contexts):
            raise ValueError("symbol or context outside the model")
        for start, end in model.blocks(len(values)):
            ctx, sym = context[start:end], values[start:end]
            edges = model.edges()
            begin = edges[ctx, sym]
            self._begin.append(begin)
            self._share.append(edges[ctx, sym + 1] - begin)
            model.learn(ctx, sym)
        return values

    def integers(self, model: Model, context, values, signed: bool = True) -> np.ndarray:
        """Whole numbers of any size, small ones cheapest; model comes from Model.integers."""
        values = _whole(values)
        if not signed and len(values) and values.min() < 0:
            raise ValueError("negative number")
        folded = np.where(values < 0, -2 * values - 1, 2 * values) if signed else values
        length = _bit_length(folded)
        if len(length) and length.max() > MAX_LENGTH:
            raise ValueError("number too large")
        large = folded >= SMALL
        self.symbols(model, context, np.where(large, SMALL + length - 5, folded))
        self.bits(length[large] - 1, folded[large] - (np.int64(1) << (length[large] - 1)))
        return values

    def bits(self, widths, values) -> np.ndarray:
        """Plain numbers of known width, at most MAX_LENGTH bits each."""
        values, widths = _whole(values), _whole(widths)
        row = np.repeat(np.arange(len(values)), widths)
        down = np.repeat(np.cumsum(widths), widths) - 1 - np.arange(len(row))
        self._bits.append((values[row] >> down & 1).astype(np.uint8))
        return values

    def numbers(self, count: int, values) -> list[int]:
        """A few single numbers, such as a tick or the length of a list."""
        if len(values) != count:
            raise ValueError("wrong number of values")
        return self.integers(self._numbers, np.zeros(count, dtype=np.int64), values).tolist()

    def text(self, value: str) -> str:
        raw = np.frombuffer(value.encode("utf-8"), dtype=np.uint8)
        self.numbers(1, [len(raw)])
        self.bits(np.full(len(raw), 8), raw)
        return value

    def finish(self) -> bytes:
        total = sum(map(len, self._begin))
        if total > MAX_SYMBOLS:
            raise ValueError("too many symbols")
        out = [_varint(total)]
        if total:
            state, words = self._code(total)
            out += [state.astype("<u4").tobytes(), _varint(len(words)), words.astype("<u2").tobytes()]
        if self._bits:
            out.append(np.packbits(np.concatenate(self._bits)).tobytes())
        return b"".join(out)

    def _code(self, total: int) -> tuple[np.ndarray, np.ndarray]:
        """rANS works backwards: the last symbol goes in first."""
        lanes = lanes_for(total)
        begin, share = np.concatenate(self._begin), np.concatenate(self._share)
        groups, start = [], 0
        for block in self._begin:
            groups.extend(_groups(start, start + len(block), lanes))
            start += len(block)
        states = np.full(lanes, LOW, dtype=np.int64)
        words = []
        for a, b in reversed(groups):
            lane = slice(a % lanes, a % lanes + b - a)
            state, part = states[lane], share[a:b]
            full = state >= part << (32 - TOTAL_BITS)
            if full.any():
                words.append(state[full] & 0xFFFF)
                state = np.where(full, state >> 16, state)
            whole, rest = np.divmod(state, part)
            states[lane] = (whole << TOTAL_BITS) + rest + begin[a:b]
        return states, np.concatenate(words[::-1]) if words else np.empty(0, dtype=np.int64)


class Decoder:
    """Reads an Encoder's message. Ask for the same parts, in the same order, with equal models."""

    writing = False

    def __init__(self, data: bytes) -> None:
        self._data, self._at = bytes(data), 0
        self._left = self._total = self._read_varint()
        if self._total > MAX_SYMBOLS:
            raise ProtocolError("compact message is too large")
        self._lanes = lanes_for(self._total)
        self._states = self._words = np.empty(0, dtype=np.int64)
        if self._total:
            self._states = self._read_array("<u4", self._lanes)
            if self._states.min() < LOW:
                raise ProtocolError("damaged compact message")
            self._words = self._read_array("<u2", self._read_varint())
        self._word = 0
        self._numbers = Model.integers()
        self._bits = np.unpackbits(np.frombuffer(self._data, dtype=np.uint8, offset=self._at))
        self._bit = 0

    def _read_varint(self) -> int:
        value = 0
        for shift in range(0, 35, 7):
            if self._at >= len(self._data):
                break
            byte = self._data[self._at]
            self._at += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
        raise ProtocolError("damaged compact message")

    def _read_array(self, dtype: str, count: int) -> np.ndarray:
        size = count * np.dtype(dtype).itemsize
        if size > len(self._data) - self._at:
            raise ProtocolError("compact message is cut short")
        found = np.frombuffer(self._data, dtype=dtype, count=count, offset=self._at).astype(np.int64)
        self._at += size
        return found

    def symbols(self, model: Model, context, values=None) -> np.ndarray:
        context = _whole(context)
        if len(context) > self._left:
            raise ProtocolError("compact message is cut short")
        first = self._total - self._left
        found = np.empty(len(context), dtype=np.int64)
        for start, end in model.blocks(len(context)):
            edges = model.edges()
            for a, b in _groups(first + start, first + end, self._lanes):
                found[a - first:b - first] = self._step(edges, context[a - first:b - first], a)
            model.learn(context[start:end], found[start:end])
        self._left -= len(context)
        return found

    def _step(self, edges: np.ndarray, context: np.ndarray, first: int) -> np.ndarray:
        lane = slice(first % self._lanes, first % self._lanes + len(context))
        state = self._states[lane]
        place = state & (TOTAL - 1)
        if edges.shape[1] == 3:
            symbols = (place >= edges[context, 1]).astype(np.int64)
        else:
            symbols = (edges[context] <= place[:, None]).sum(axis=1) - 1
        begin = edges[context, symbols]
        state = (edges[context, symbols + 1] - begin) * (state >> TOTAL_BITS) + place - begin
        empty = state < LOW
        need = np.count_nonzero(empty)
        if need:
            words = self._words[self._word:self._word + need]
            if len(words) < need:
                raise ProtocolError("compact message is cut short")
            self._word += need
            state[empty] = state[empty] << 16 | words
        self._states[lane] = state
        return symbols

    def integers(self, model: Model, context, values=None, signed: bool = True) -> np.ndarray:
        folded = self.symbols(model, context)
        large = folded >= SMALL
        width = folded[large] - SMALL + 4
        folded[large] = (np.int64(1) << width) + self.bits(width)
        return np.where(folded & 1, -(folded + 1 >> 1), folded >> 1) if signed else folded

    def bits(self, widths, values=None) -> np.ndarray:
        widths = _whole(widths)
        ends = np.cumsum(widths)
        size = int(ends[-1]) if len(ends) else 0
        if size > len(self._bits) - self._bit:
            raise ProtocolError("compact message is cut short")
        plain = self._bits[self._bit:self._bit + size].astype(np.int64)
        self._bit += size
        down = np.repeat(ends, widths) - 1 - np.arange(size)
        sums = np.concatenate([[0], np.cumsum(plain << down)])
        return sums[ends] - sums[ends - widths]

    def numbers(self, count: int, values=None) -> list[int]:
        return self.integers(self._numbers, np.zeros(count, dtype=np.int64)).tolist()

    def text(self, value=None) -> str:
        length, = self.numbers(1)
        if not 0 <= length <= len(self._data):
            raise ProtocolError("damaged compact message")
        try:
            return self.bits(np.full(length, 8)).astype(np.uint8).tobytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("damaged compact message") from exc

    def finish(self) -> None:
        """Everything was used, and the lanes are back where the encoder started:
        a changed byte anywhere in the symbols fails this."""
        rest = self._bits[self._bit:]
        if (self._left or self._word != len(self._words) or np.any(self._states != LOW)
                or len(rest) > 7 or rest.any()):
            raise ProtocolError("damaged compact message")


def _bit_length(values: np.ndarray) -> np.ndarray:
    """Bits needed for each number below 2**53."""
    return np.frexp(values.astype(np.float64))[1].astype(np.int64)
