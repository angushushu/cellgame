"""What a player perceives, and what they answer, in a compact form.

Species programs must get exactly what the server measured, so unlike the map
(compact_map.py) nothing here is rounded: every table comes back bit for bit,
and a checksum proves it. It is small because both sides remember the last
observations. A cell is described by the step it took, tiles that look the same
are not mentioned, and food and temperature are worked out with the game's own
formulas, in the same 32-bit arithmetic. As with the map, a formula that is out
of date makes messages longer, not wrong.

A sender returns None for an observation it cannot describe; send that one the
long way and call ``forget()`` on it. Messages are numbered; number 0 starts afresh.
"""
from __future__ import annotations

import json
import struct
import zlib
from typing import Any, NamedTuple

import numpy as np

from . import compact_food
from .compact_tools import GONE, STEPS, arrivals, follow, positions, step_targets, zeros
from .entropy import Decoder, Encoder, Model
from .models import INTENTION_DTYPE
from .observation import CELL_DTYPE, EVENT_DTYPE, HIDDEN_VALUE, INTERIOR, MINE, TILE_DTYPE, _cell_offsets
from .protocol import ProtocolError

OBSERVATION, ANSWER = 3, 4     # first byte of a message; the map uses 1 and 2
MAX_ANSWER_BYTES = 1 << 20
_HEAD = struct.Struct("<BI")
_CHECK = struct.Struct("<I")
_TABLES = ("cells", "tiles", "events")
_LAYERS = ("biomes", "materials", "blocks", "fauna")
_SHOWN = ("occupant", "species", "type", "state", "energy")
_TRAITS = ("type", "state", "energy", "bonds", "entity", "role", "sense_radius")
_REMEMBERED = 20000            # tiles kept besides the visible ones
_ANSWERS_PER_CELL = 4
_ACTIONS = 32
_FRACTION = 1 << 20            # climate shifts are sent in this fraction of a degree
# How food on a remembered tile can have come about, before plants grow.
_SAME, _EATEN, _RABBIT, _DEER, _WITHERED, _NONE, _NEW = range(7)
_BITES = np.array([0, 5, 1, 2, 0, 0, 0], dtype=np.float32)


class StaleAnswer(ProtocolError):
    """An answer to an earlier observation: it came too late."""


class Memory(NamedTuple):
    """What both sides remember. Tables are never changed, only replaced."""
    number: int
    tick: int
    head: str
    cells: np.ndarray
    last_id: int
    species: int               # what the player's own tiles showed
    keys: np.ndarray           # tiles seen, sorted, as y * width + x
    tiles: np.ndarray          # TILE_DTYPE, one per key
    layers: np.ndarray         # (keys, 4) uint8
    seen: np.ndarray           # tick of the last look


def _start() -> Memory:
    none = zeros(0)
    return Memory(-1, 0, "", np.empty(0, dtype=CELL_DTYPE), 0, 0, none, np.empty(0, dtype=TILE_DTYPE),
                  np.empty((0, len(_LAYERS)), dtype=np.uint8), none)


def _key(table: np.ndarray, width: int) -> np.ndarray:
    return table["y"].astype(np.int64) * width + table["x"]


# -- cells ---------------------------------------------------------------------------
def _find(ids: np.ndarray, wanted: np.ndarray) -> np.ndarray:
    """The row of each wanted ID, or -1."""
    if not len(ids):
        return np.full(len(wanted), -1)
    order = np.argsort(ids)
    row = order[np.minimum(np.searchsorted(ids, wanted, sorter=order), len(ids) - 1)]
    return np.where(ids[row] == wanted, row, -1)


def _cell_steps(io, old: np.ndarray, at: np.ndarray, new, size) -> np.ndarray:
    steps = None
    if io.writing:
        row, steps = _find(new["cell_id"], old["cell_id"]), np.full(len(old), GONE)
        alive = np.flatnonzero(row >= 0)
        was, now = old[alive], new[row[alive]]
        for step, (dx, dy) in enumerate(STEPS):
            steps[alive[(now["x"] == was["x"] + dx) & (now["y"] == was["y"] + dy)]] = step
    energy = np.digitize(old["energy"], (2, 5, 13))
    _, first, member = np.unique(old["entity"], return_index=True, return_inverse=True)
    lead = first[member.ravel()]
    is_first = lead == np.arange(len(old))
    model = Model(4 + GONE + 1, GONE + 1)
    found = zeros(len(old))
    found[is_first] = io.symbols(model, energy[is_first], steps[is_first] if io.writing else None)
    found[~is_first] = io.symbols(model, 4 + found[lead[~is_first]], steps[~is_first] if io.writing else None)
    return found


def _code_cells(io, memory: Memory, new, size) -> np.ndarray:
    """The cells table: the old cells after their steps, their newborns, then any others."""
    old, tiles = memory.cells, size[0] * size[1]
    at = _key(old, size[0])
    steps = _cell_steps(io, old, at, new, size)
    rows, places = arrivals(at, steps, *size)
    where = _key(new, size[0]) if io.writing else None
    births = None
    if io.writing:
        fresh = np.zeros(tiles, dtype=bool)
        fresh[where[_find(old["cell_id"][rows], new["cell_id"]) < 0]] = True
        births = follow(places, *size, [lambda _, goals: fresh[goals]], first_step=1)
        births[births == GONE] = 0
    births = io.symbols(Model(16, len(STEPS)), np.clip(old["energy"][rows], 0, 31) // 2, births)
    mothers = np.flatnonzero(births)
    nests, inside = step_targets(places[mothers], births[mothers], *size)
    if not inside.all():
        raise ProtocolError("damaged compact message")
    taken = np.concatenate([places, nests])
    others = positions(io, np.setdiff1d(where, taken) if io.writing else None, tiles)
    source = np.concatenate([rows, rows[mothers], np.full(len(others), -1)])
    came = np.repeat([0, 1, 2], [len(rows), len(mothers), len(others)])
    came[:len(rows)][steps[rows] > 0] = 3
    taken = np.concatenate([taken, others])
    order = np.argsort(taken, kind="stable")
    return _code_traits(io, memory, taken[order], source[order], came[order], new, size[0])


def _code_traits(io, memory: Memory, at: np.ndarray, source: np.ndarray, came: np.ndarray, new, width: int) -> np.ndarray:
    """Everything about cells whose tiles are known. came: 0 stayed, 1 born, 2 unknown before, 3 moved."""
    if len(np.unique(at)) != len(at):
        raise ProtocolError("damaged compact message")
    known = came % 3 == 0
    cells = np.zeros(len(at), dtype=CELL_DTYPE)
    cells["y"], cells["x"] = np.divmod(at, width)
    if len(memory.cells):
        old = memory.cells[source]
        for name in ("entity", "role", "sense_radius"):
            cells[name] = np.where(came == 2, 0, old[name])
        for name in ("cell_id", "type", "state", "energy", "bonds"):
            cells[name] = np.where(known, old[name], 0)
    ids = new["cell_id"][~known].astype(np.int64) - memory.last_id if io.writing else None
    cells["cell_id"][~known] = memory.last_id + io.integers(Model.integers(), zeros(np.count_nonzero(~known)), ids)
    for name in _TRAITS:
        guess = cells[name].astype(np.int64)
        change = new[name].astype(np.int64) - guess if io.writing else None
        cells[name] = guess + io.integers(Model.integers(4), came, change)
    return cells


# -- tiles ---------------------------------------------------------------------------
def visible_tiles(cells: np.ndarray, manifest: dict[str, Any]) -> np.ndarray:
    """Which tiles a player with these cells is told about (see server/perception.py), as sorted keys."""
    width, height = manifest["world"]["width"], manifest["world"]["height"]
    blanket = manifest["perception"]["model"] == "blanket"
    observer, dx, dy = _cell_offsets(cells, manifest["perception"].get("metric", "chebyshev"), blanket)
    x, y = cells["x"].astype(np.int64)[observer] + dx, cells["y"].astype(np.int64)[observer] + dy
    seen = np.zeros(width * height, dtype=bool)
    seen[(y * width + x)[(x >= 0) & (x < width) & (y >= 0) & (y < height)]] = True
    return np.flatnonzero(seen)


def _look_up(keys: np.ndarray, wanted: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(row of the nearest key at or after each wanted one, whether it is that key)."""
    if not len(keys):
        return zeros(len(wanted)), np.zeros(len(wanted), dtype=bool)
    row = np.minimum(np.searchsorted(keys, wanted), len(keys) - 1)
    return row, keys[row] == wanted


def _code_shown(io, memory: Memory, tiles: np.ndarray, row, known, cells: np.ndarray, own: np.ndarray, new) -> None:
    """Who is on each tile. The player's own cells are known already."""
    if len(memory.keys):
        still = known & (memory.tiles["occupant"][row] != MINE)
        for name in _SHOWN:
            tiles[name] = np.where(still, memory.tiles[name][row], 0)
    tiles["occupant"][own], tiles["species"][own] = MINE, memory.species
    for name in ("type", "state", "energy"):
        tiles[name][own] = cells[name]
    differs = np.zeros(len(tiles), dtype=bool)
    if io.writing:
        for name in _SHOWN:
            differs |= tiles[name] != new[name]
    at = positions(io, np.flatnonzero(differs), len(tiles))
    model = Model.integers(len(_SHOWN))
    for column, name in enumerate(_SHOWN):
        guess = tiles[name][at].astype(np.int64)
        change = new[name][at].astype(np.int64) - guess if io.writing else None
        tiles[name][at] = guess + io.integers(model, np.full(len(at), column), change)


def _code_visible(io, tiles: np.ndarray, cells: np.ndarray, own: np.ndarray, new) -> None:
    """Whether the ground of each tile is perceived: not where only inner cells look."""
    guess = np.ones(len(tiles), dtype=bool)
    guess[own[cells["role"] == INTERIOR]] = False
    wrong = positions(io, np.flatnonzero(new["env_visible"] != guess) if io.writing else None, len(tiles))
    guess[wrong] = ~guess[wrong]
    tiles["env_visible"] = guess


def _code_layers(io, memory: Memory, row, known, visible: np.ndarray, new) -> np.ndarray:
    """Biome, material, block and animal of each tile."""
    layers = np.zeros((len(row), len(_LAYERS)), dtype=np.uint8)
    old = memory.layers[row] if len(memory.keys) else layers
    near = np.minimum(old[:, 0], 7).astype(np.int64)
    for column in range(len(_LAYERS)):
        guess = np.where(known & visible, old[:, column], 0)
        fresh = np.flatnonzero(~known & visible)
        beside = near if column == 0 else np.minimum(layers[:, 0], 7).astype(np.int64)
        values = io.integers(Model.integers(8), beside[fresh], new[fresh, column] if io.writing else None, signed=False)
        guess[fresh] = values.astype(np.uint8)
        at = positions(io, np.flatnonzero(guess != new[:, column]) if io.writing else None, len(row))
        guess[at] = io.integers(Model.integers(), zeros(len(at)), new[at, column] if io.writing else None, signed=False)
        layers[:, column] = guess
    return layers


# -- food and temperature ------------------------------------------------------------
def _bits(values: np.ndarray) -> np.ndarray:
    return values.astype(np.float32).view(np.int32).astype(np.int64)


def _floats(bits: np.ndarray) -> np.ndarray:
    return bits.astype(np.int32).view(np.float32)


def _shifted(warmth: np.ndarray, shift: int) -> np.ndarray:
    return np.clip(warmth.astype(np.float64) + shift / _FRACTION, 0, 40).astype(np.float32) if shift else warmth


def _code_warmth(io, memory: Memory, row, known, visible, new) -> tuple[np.ndarray, int]:
    """(temperature of each tile, how far the climate shifted in _FRACTIONs)."""
    shift, old = 0, memory.tiles["temp"][row] if len(memory.keys) else np.zeros(len(row), dtype=np.float32)
    if io.writing:
        both = known & visible & (new > 0) & (new < 40) & (old > 0) & (old < 40)
        moved = new[both].astype(np.float64) - old[both]
        shift = int(np.round(np.median(moved) * _FRACTION)) if both.any() else 0
    shift, = io.numbers(1, [shift] if io.writing else None)
    guess = _bits(_shifted(old, shift))
    at = np.flatnonzero(visible)
    error = io.integers(Model.integers(2), known[at], _bits(new[at]) - guess[at] if io.writing else None)
    found = np.zeros(len(row), dtype=np.float32)
    found[at] = _floats(guess[at] + error)
    return found, shift


def _grown(food: np.ndarray, warmth: np.ndarray, layers: np.ndarray, rate: int) -> np.ndarray:
    """server/ecosystem.py's growth step, operation by operation."""
    if not rate:
        return food
    biome = np.minimum(layers[:, 0], len(compact_food.FERTILITY) - 1)
    fertility = (compact_food.FERTILITY / 100).astype(np.float32)[biome]
    capacity = (compact_food.CAPACITY / compact_food.UNIT).astype(np.float32)[biome]
    one, ten = np.float32(1), np.float32(10)
    rise = np.clip((warmth - np.float32(2)) / ten, np.float32(0), one)
    fall = np.clip((np.float32(38) - warmth) / ten, np.float32(0), one)
    vigour = np.float32(rate / 100) * fertility * np.minimum(rise, fall)
    increase = vigour * np.maximum(food, one) * (one - food / np.maximum(capacity, np.float32(1e-6)))
    growing = (layers[:, 1] < 2) & (layers[:, 2] == 0) & (food > 0) & (food < capacity)
    return np.where(growing, np.minimum(capacity, food + increase), food)


def _food_guess(choice: np.ndarray, old: np.ndarray, warmth, layers, rate: int) -> np.ndarray:
    food = np.maximum(old - _BITES[choice], np.float32(0))
    half = old * np.float32(.5)
    food = np.where(choice == _WITHERED, np.where(half >= 1, half, np.float32(0)), food)
    return np.where(choice == _NONE, np.float32(0), _grown(food, warmth, layers, rate))


def _food_rate(old, new, warmth, layers) -> int:
    """The growth rate behind these changes, 0 if there is none."""
    unit = _grown(old, warmth, layers, 1) - old
    grew = (unit > 1e-4) & (new > old) & (old < 8)
    if not grew.any():
        return 0
    rate = int(np.clip(np.round(np.median((new[grew] - old[grew]) / unit[grew])), 0, 100))
    return rate if np.any(_grown(old, warmth, layers, rate)[grew] == new[grew]) else 0


def _code_food(io, old: np.ndarray, known, tiles: np.ndarray, layers: np.ndarray, new) -> tuple[np.ndarray, int]:
    """(food of the visible tiles these arrays describe, the growth rate)."""
    warmth, rate, choice = tiles["temp"], 0, None
    if io.writing:
        rate = _food_rate(old[known], new[known], warmth[known], layers[known])
    rate, = io.numbers(1, [rate] if io.writing else None)
    if not 0 <= rate <= 100:
        raise ProtocolError("damaged compact message")
    if io.writing:
        choice = np.full(len(new), _NEW)
        for option in reversed(range(_NEW)):
            guess = _food_guess(np.full(len(new), option), old, warmth, layers, rate)
            choice[(known | (option == _NONE)) & (guess == new)] = option
    context = np.where(known, 1 + (tiles["occupant"] == MINE) + 2 * (layers[:, 3] > 0), 0) * 2 + (old > 0)
    choice = io.symbols(Model(10, _NEW + 1), context, choice)
    food = _food_guess(choice, old, warmth, layers, rate)
    fresh = np.flatnonzero(choice == _NEW)
    middle = int(_bits(np.array([8.0]))[0])
    values = io.integers(Model.integers(), zeros(len(fresh)), _bits(new[fresh]) - middle if io.writing else None)
    food[fresh] = _floats(values + middle)
    return food, rate


# -- events --------------------------------------------------------------------------
def _code_events(io, old: np.ndarray, cells: np.ndarray, new) -> np.ndarray:
    """Results come one per cell, in the order of the cells; births and deaths name cells too."""
    ids = np.concatenate([[0], old["cell_id"], cells["cell_id"][_find(old["cell_id"], cells["cell_id"]) < 0]]).astype(np.int64)
    count, = io.numbers(1, [len(new)] if io.writing else None)
    if not 0 <= count <= 64 * len(ids):
        raise ProtocolError("damaged compact message")
    events = np.zeros(count, dtype=EVENT_DTYPE)
    model = Model.integers(4)
    events["kind"] = kind = io.integers(model, zeros(count), new["kind"] if io.writing else None)
    events["cell_id"] = _code_event_cells(io, ids, model, 1, new["cell_id"].astype(np.int64) if io.writing else None, count)
    events["other"] = _code_event_cells(io, ids, model, 2, new["other"].astype(np.int64) if io.writing else None, count)
    events["action"] = action = io.integers(model, zeros(count) + 3, new["action"] if io.writing else None)
    context = np.clip(kind, 0, 3) * _ACTIONS + np.clip(action, 0, _ACTIONS - 1)
    events["code"] = io.integers(Model.integers(4 * _ACTIONS), context, new["code"] if io.writing else None)
    return events


def _code_event_cells(io, ids: np.ndarray, model: Model, column: int, wanted, count: int) -> np.ndarray:
    """Which cells the events are about, mostly one after the other (or none, the first ID)."""
    follows, row = column == 1, None                  # the cell itself; the other one is usually none
    if io.writing:
        row = _find(ids, wanted)
        row = np.where(row < 0, len(ids), row)        # born and gone between two observations
        row = np.diff(row, prepend=0) - 1 if follows else row
    row = io.integers(model, zeros(count) + column, row)
    row = np.cumsum(row + 1) if follows else row
    if count and not (0 <= row.min() and row.max() <= len(ids)):
        raise ProtocolError("damaged compact message")
    unknown = np.flatnonzero(row == len(ids))
    found = np.append(ids, 0)[row]
    found[unknown] = io.integers(Model.integers(), zeros(len(unknown)), wanted[unknown] if io.writing else None, signed=False)
    return found


# -- whole messages ------------------------------------------------------------------
def _remember(memory: Memory, head: str, tick: int, cells, keys, tiles, layers, shift: int, rate: int) -> Memory:
    """The next memory: tiles out of sight change by the formulas, those in sight are as seen."""
    row, visible_now = _look_up(keys, memory.keys)
    keep = ~visible_now
    if np.count_nonzero(keep) > _REMEMBERED:
        limit = np.partition(memory.seen[keep], -_REMEMBERED)[-_REMEMBERED]
        keep &= memory.seen > limit
    old, old_layers = memory.tiles[keep].copy(), memory.layers[keep]
    old["temp"] = _shifted(old["temp"], shift)
    old["food"] = _grown(old["food"], old["temp"], old_layers, rate)
    all_keys = np.concatenate([memory.keys[keep], keys])
    order = np.argsort(all_keys)
    ids = cells["cell_id"].astype(np.int64)
    own = tiles["species"][tiles["occupant"] == MINE]
    return Memory(memory.number + 1, tick, head, cells, max(memory.last_id, int(ids.max(initial=0))),
                  int(own[0]) if len(own) else memory.species, all_keys[order], np.concatenate([old, tiles])[order],
                  np.concatenate([old_layers, layers])[order],
                  np.concatenate([memory.seen[keep], np.full(len(keys), tick)])[order])


def _code_observation(io, memory: Memory, new, manifest: dict[str, Any]) -> tuple[dict[str, Any], Memory]:
    size = (manifest["world"]["width"], manifest["world"]["height"])
    head = None
    if io.writing:
        head = _head_of(new)
    tick, differs = io.numbers(2, [new["tick"] - memory.tick, int(head != memory.head)] if io.writing else None)
    tick += memory.tick
    head = io.text(head) if differs else memory.head
    cells = _code_cells(io, memory, new["cells"] if io.writing else None, size)
    keys = visible_tiles(cells, manifest)
    if io.writing and not np.array_equal(keys, _key(new["tiles"], size[0])):
        raise ValueError("the observation lists other tiles than its cells see")
    tiles = np.zeros(len(keys), dtype=TILE_DTYPE)
    tiles["y"], tiles["x"] = np.divmod(keys, size[0])
    row, known = _look_up(memory.keys, keys)
    own = np.searchsorted(keys, _key(cells, size[0]))
    seen = new["tiles"] if io.writing else None
    _code_shown(io, memory, tiles, row, known, cells, own, seen)
    _code_visible(io, tiles, cells, own, seen)
    visible = tiles["env_visible"]
    if len(memory.keys):
        known = known & memory.tiles["env_visible"][row]
    layers = _code_layers(io, memory, row, known, visible,
                          np.stack([new[name] for name in _LAYERS], axis=1) if io.writing else None)
    tiles["temp"], shift = _code_warmth(io, memory, row, known, visible, seen["temp"] if io.writing else None)
    old = np.where(known, memory.tiles["food"][row], np.float32(0)) if len(memory.keys) else np.zeros(len(keys), np.float32)
    food, rate = _code_food(io, old[visible], known[visible], tiles[visible], layers[visible],
                            seen["food"][visible] if io.writing else None)
    tiles["food"] = HIDDEN_VALUE
    tiles["food"][visible] = food
    events = _code_events(io, memory.cells, cells, new["events"] if io.writing else None)
    found = {**json.loads(head), "tick": tick, "cells": cells, "tiles": tiles, "events": events,
             **{name: layers[:, column].copy() for column, name in enumerate(_LAYERS)}}
    return found, _remember(memory, head, tick, cells, keys, tiles, layers, shift, rate)


def _head_of(observation: dict[str, Any]) -> str:
    """What is neither a table nor the tick; it hardly ever changes."""
    return json.dumps({key: value for key, value in observation.items() if key not in (*_TABLES, *_LAYERS, "tick")})


def _fingerprint(observation: dict[str, Any]) -> int:
    total = zlib.crc32(f"{observation['tick']} {_head_of(observation)}".encode())
    for name in (*_TABLES, *_LAYERS):
        total = zlib.crc32(observation[name].tobytes(), total)
    return total


class SenseSender:
    """The server's side, one per player."""

    def __init__(self, manifest: dict[str, Any]):
        self._manifest = manifest
        self._memory = _start()

    @property
    def cells(self) -> np.ndarray:
        """The player's cells in the last observation."""
        return self._memory.cells

    def forget(self) -> None:
        """Start afresh with the next observation, for a receiver that lost its place."""
        self._memory = _start()

    def message(self, observation: dict[str, Any]) -> bytes | None:
        """The message for this observation, or None if it has to go the long way."""
        try:
            io = Encoder()
            found, memory = _code_observation(io, self._memory, observation, self._manifest)
            check = _fingerprint(observation)
            if _fingerprint(found) != check:
                raise ValueError("the observation cannot be described")
        except (ValueError, KeyError, IndexError, TypeError):
            self.forget()
            return None
        self._memory = memory
        return _HEAD.pack(OBSERVATION, memory.number) + _CHECK.pack(check) + io.finish()

    def read_answer(self, message: bytes) -> tuple[int, np.ndarray]:
        """(tick, INTENTION_DTYPE rows) from an answer to the last observation."""
        if not _HEAD.size < len(message) <= MAX_ANSWER_BYTES:
            raise ProtocolError("invalid answer")
        kind, number = _HEAD.unpack_from(message)
        if kind != ANSWER:
            raise ProtocolError("invalid answer")
        memory = self._memory       # the next observation may be on its way in another thread
        if number != memory.number:
            raise StaleAnswer("the answer is not to the last observation")
        io = Decoder(message[_HEAD.size:])
        rows = _code_answer(io, memory.cells, None)
        io.finish()
        return memory.tick, rows


class SenseReceiver:
    """The player's side. A message that does not fit raises ProtocolError."""

    def __init__(self, manifest: dict[str, Any]):
        self._manifest = manifest
        self._memory = _start()

    def read(self, message: bytes) -> dict[str, Any]:
        if len(message) < _HEAD.size + _CHECK.size:
            raise ProtocolError("damaged compact message")
        kind, number = _HEAD.unpack_from(message)
        memory = self._memory if number else _start()
        if kind != OBSERVATION or number != memory.number + 1:
            raise ProtocolError("missed an observation")
        io = Decoder(message[_HEAD.size + _CHECK.size:])
        try:
            found, memory = _code_observation(io, memory, None, self._manifest)
        except (ValueError, IndexError, KeyError, TypeError, OverflowError) as exc:
            raise ProtocolError("damaged compact message") from exc
        io.finish()
        if _fingerprint(found) != _CHECK.unpack_from(message, _HEAD.size)[0]:
            raise ProtocolError("the observation does not match the server's")
        self._memory = memory
        return found

    def answer(self, rows: np.ndarray) -> bytes | None:
        """The message with these INTENTION_DTYPE rows, or None if they have to go the long way."""
        io = Encoder()
        try:
            _code_answer(io, self._memory.cells, rows)
        except ValueError:
            return None
        return _HEAD.pack(ANSWER, self._memory.number) + io.finish()


def _code_answer(io, cells: np.ndarray, rows) -> np.ndarray:
    """What each cell should do, in the order given."""
    count, = io.numbers(1, [len(rows)] if io.writing else None)
    if not 0 <= count <= _ANSWERS_PER_CELL * len(cells):
        raise ProtocolError("too many intentions")
    source = step = away = action = param = strength = None
    if io.writing:
        keys, wanted = ((y.astype(np.int64) << 20) + x for x, y in
                        ((cells["x"], cells["y"]), (rows["src_x"], rows["src_y"])))
        index = _find(keys, wanted)
        if (index < 0).any():
            raise ValueError("an intention for another player's tile")
        source = np.diff(index, prepend=-1) - 1
        away = np.stack([rows["tgt_x"].astype(np.int64) - rows["src_x"], rows["tgt_y"].astype(np.int64) - rows["src_y"]], axis=1)
        step = np.array([STEPS.index(pair) if pair in STEPS else GONE for pair in map(tuple, away.tolist())], dtype=np.int64)
        action, param, strength = rows["action"], rows["param"], rows["strength"]
    model = Model.integers(5)
    source = np.cumsum(io.integers(model, zeros(count), source) + 1) - 1
    if count and not (0 <= source.min() and source.max() < len(cells)):
        raise ProtocolError("damaged compact message")
    action = io.integers(model, zeros(count) + 1, action)
    context = np.clip(action, 0, _ACTIONS - 1)
    step = io.symbols(Model(_ACTIONS, GONE + 1), context, step)
    param = io.integers(Model.integers(_ACTIONS), context, param)
    strength = io.integers(model, zeros(count) + 4, strength)
    far = np.flatnonzero(step == GONE)
    offsets = np.array([*STEPS, (0, 0)], dtype=np.int64)[step]
    offsets[far] = io.integers(model, np.tile([2, 3], len(far)), away[far].ravel() if io.writing else None).reshape(-1, 2)
    return _intentions(cells[source], offsets, action, param, strength)


def _intentions(sources: np.ndarray, offsets: np.ndarray, action, param, strength) -> np.ndarray:
    x, y = sources["x"].astype(np.int64), sources["y"].astype(np.int64)
    columns = {"src_x": x, "src_y": y, "tgt_x": x + offsets[:, 0], "tgt_y": y + offsets[:, 1],
               "action": action, "param": param, "strength": strength}
    found = np.zeros(len(x), dtype=INTENTION_DTYPE)
    for name, values in columns.items():
        limit = np.iinfo(INTENTION_DTYPE.fields[name][0])
        if len(values) and (values.min() < limit.min or values.max() > limit.max):
            raise ProtocolError("damaged compact message")
        found[name] = values
    return found
