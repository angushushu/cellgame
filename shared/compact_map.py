"""The compact map stream: the whole world in a few hundred bytes per tick.

Instead of what the map looks like, a message says what happened on it: which
way each animal and cell went, who had a child, what was eaten. Both sides then
work out the new map with the same rules, and lists of exceptions (``patch``)
make every layer come out right whatever the rules missed. All of it is
written with the adaptive entropy coder in entropy.py, so an expected thing
costs a small fraction of a bit.

Exact: everything about cells, animals, blocks and ground. Food is within
compact_food.TOLERANCE, temperature is approximate (no page shows it). What
species programs receive is a separate message and exact (compact_sense.py).

A sender makes a MapSender of the world and gives every new receiver
``snapshot()``, then ``delta(...)`` of each tick to all alike. Deltas are
numbered; after a gap a receiver needs a new snapshot. The browser's receiver
is shared/compact_map.js; tests/compact_js_test.py holds the two together.
"""
from __future__ import annotations

import struct
from typing import NamedTuple

import numpy as np

from . import compact_food
from .compact_food import Climate, Tiles
from .compact_records import ATTACK, EAT, SHARE, Doings, code_events, code_organisms
from .compact_tools import GONE, STEPS, arrivals, follow, patch, positions, step_targets, zeros
from .entropy import Decoder, Encoder, Model
from .models import WorldArrays
from .protocol import ProtocolError

FORMAT = 1                     # raise when anything about the messages changes
SNAPSHOT, DELTA = 1, 2         # first byte of a message
CHECK_EVERY = 16               # deltas between checksums
MAX_SIDE = 1024                # the game allows 512
CELL_LAYERS = ("owner", "species", "cell_type", "state", "energy", "bonds", "organism")
LAYERS = CELL_LAYERS + ("fauna", "blocks", "env_biome", "env_material")
_TYPES = {"owner": np.int32, "species": np.int16, "cell_type": np.int16, "state": np.uint32, "energy": np.int16,
          "bonds": np.uint8, "organism": np.int32, "fauna": np.uint8, "blocks": np.uint8,
          "env_biome": np.uint8, "env_material": np.uint8}
GROUND = ("env_biome", "env_material")
_HEAD = struct.Struct("<BI")   # kind; a delta's number, or the length of a snapshot's ground part
_LAVA = 2
_BIOMES = 5
_COARSE, _SCALES, _MAX_CODES = 64, 6, 16
_FOOD_LEVELS = 96
_MEALS = (compact_food.VISIBLE, 2 * compact_food.UNIT, 5 * compact_food.UNIT)
# How a cell came to its tile.
STAYED, MOVED, BORN, OTHER = range(4)
_DEEDS = 5


class Picture(NamedTuple):
    """What a receiver knows. Layers are flat arrays; never changed, only replaced."""
    width: int
    height: int
    tick: int
    number: int
    layers: dict[str, np.ndarray]
    food: np.ndarray           # in compact_food.UNIT
    climate: Climate
    organisms: dict[str, dict]


class Update(NamedTuple):
    """What a delta says besides the new picture."""
    picture: Picture
    events: list[list]
    organism_updates: dict[str, dict]
    organism_removed: list[str]


class World(NamedTuple):
    """The world after a tick, for the sender's side of the functions below."""
    layers: dict[str, np.ndarray]
    food_before: np.ndarray
    food: np.ndarray
    warmth: np.ndarray
    events: list
    organism_updates: dict
    organism_removed: list


def _flat(world: WorldArrays) -> dict[str, np.ndarray]:
    return {name: getattr(world, name).ravel().astype(_TYPES[name]) for name in LAYERS}


# -- animals and cells ---------------------------------------------------------------
def _code_fauna(io, old: np.ndarray, new, food: np.ndarray, size) -> tuple[np.ndarray, np.ndarray]:
    """(the new layer, what each old animal did). Animals stay where there is food."""
    at = np.flatnonzero(old)
    context = np.minimum(old[at].astype(np.int64), 3) * 4 + np.digitize(food[at], _MEALS)
    steps = follow(at, *size, [lambda rows, tiles: new[tiles] == old[at[rows]]]) if io.writing else None
    steps = io.symbols(Model(16, GONE + 1), context, steps)
    rows, tiles = arrivals(at, steps, *size)
    guess = np.zeros_like(old)
    guess[tiles] = old[at[rows]]
    return patch(io, guess, new), steps


def _cell_steps(io, old: dict, new, at: np.ndarray, size) -> np.ndarray:
    """Which way each cell went. Cells of one organism mostly go together."""
    def like(*names, energy=None):
        def test(rows, tiles):
            same = np.ones(len(rows), dtype=bool)
            for name in names:
                same &= old[name][at[rows]] == new[name][tiles]
            if energy is not None:
                same &= abs(old["energy"][at[rows]].astype(np.int64) - new["energy"][tiles]) <= energy
            return same
        return test

    steps = None
    if io.writing:
        steps = follow(at, *size, [like("owner", "organism", "cell_type", energy=2),
                                   like("owner", "organism", "cell_type"), like("owner", "cell_type")])
    _, first, member = np.unique(old["organism"][at], return_index=True, return_inverse=True)
    lead = first[member.ravel()]
    is_first = lead == np.arange(len(at))
    alone = np.bincount(lead, minlength=len(at))[lead] == 1
    energy = np.digitize(old["energy"][at], (2, 5, 13))
    model = Model(8 + GONE + 1, GONE + 1)
    found = zeros(len(at))
    found[is_first] = io.symbols(model, (alone * 4 + energy)[is_first], steps[is_first] if io.writing else None)
    found[~is_first] = io.symbols(model, 8 + found[lead[~is_first]], steps[~is_first] if io.writing else None)
    return found


def _code_children(io, guess: dict, new, tiles: np.ndarray, energy: np.ndarray, parent_of, size) -> np.ndarray:
    """For each cell that is still there, the step to its newborn, or 0."""
    found = None
    if io.writing:
        def is_child(rows, places):
            return ((new["owner"][places] == guess["owner"][tiles[rows]]) & (guess["owner"][places] == 0))

        def is_own_child(rows, places):
            yes = is_child(rows, places)
            ids, own = new["organism"][places[yes]], guess["organism"][tiles[rows[yes]]]
            yes[yes] = [oid == mine or parent_of.get(oid) == mine for oid, mine in zip(ids.tolist(), own.tolist())]
            return yes

        found = follow(tiles, *size, [is_own_child, is_child], first_step=1)
        found[found == GONE] = 0
    return io.symbols(Model(16, len(STEPS)), np.clip(energy, 0, 31) // 2, found)


def _code_changes(io, name: str, guess: np.ndarray, new, at: np.ndarray, context: np.ndarray, contexts: int) -> np.ndarray:
    """One attribute of every cell: how far it is from the guess."""
    old = guess[at].astype(np.int64)
    if name == "bonds":
        change = io.integers(Model.integers(contexts), context, new[at] ^ old if io.writing else None, signed=False)
        values = old ^ change
    else:
        values = old + io.integers(Model.integers(contexts), context, new[at] - old if io.writing else None)
    layer = np.zeros_like(guess)
    layer[at] = values.astype(layer.dtype)
    return layer


def _code_identities(io, guess: np.ndarray, new, at: np.ndarray, came: np.ndarray) -> np.ndarray:
    """Organism IDs: whether each is as guessed; new ones count up along the map."""
    differs = io.symbols(Model(4, 2), came, new[at] != guess[at] if io.writing else None)
    changed = at[differs == 1]
    steps = np.diff(new[changed].astype(np.int64), prepend=0) if io.writing else None
    layer = np.zeros_like(guess)
    layer[at] = guess[at]
    layer[changed] = np.cumsum(io.integers(Model.integers(), zeros(len(changed)), steps)).astype(layer.dtype)
    return layer


def _code_cells(io, picture: Picture, new, events, parent_of) -> tuple[dict, list, np.ndarray, dict[int, int]]:
    """(the cell layers, the events, tiles where a cell ate, the parent that the map suggests for new IDs)."""
    old, size = picture.layers, (picture.width, picture.height)
    at = np.flatnonzero(old["owner"])
    steps = _cell_steps(io, old, new, at, size)
    rows, tiles = arrivals(at, steps, *size)
    guess = {name: np.zeros_like(old[name]) for name in CELL_LAYERS}
    for name in CELL_LAYERS:
        guess[name][tiles] = old[name][at[rows]]
    came = np.full(len(old["owner"]), OTHER, dtype=np.int64)
    came[tiles] = np.where(steps[rows] == 0, STAYED, MOVED)

    births = _code_children(io, guess, new, tiles, old["energy"][at[rows]].astype(np.int64), parent_of, size)
    mothers = np.flatnonzero(births)
    nests, inside = step_targets(tiles[mothers], births[mothers], *size)
    if not inside.all():
        raise ProtocolError("damaged compact message")
    for name in ("owner", "species", "organism"):
        guess[name][nests] = guess[name][tiles[mothers]]
    came[nests] = BORN
    mother_ids = guess["organism"][tiles[mothers]]

    children = zeros(len(at))
    children[rows] = births
    fed = picture.food[at] >= compact_food.VISIBLE
    doings = Doings(at, old["owner"][at].astype(np.int64), old["cell_type"][at].astype(np.int64), steps, children,
                    fed * 2 + (old["energy"][at] >= 10))
    events, flags = code_events(io, events, doings, size)

    layers = {"owner": patch(io, guess["owner"], new["owner"] if io.writing else None)}
    now = np.flatnonzero(layers["owner"])
    came = np.where(guess["owner"] == layers["owner"], came, OTHER)[now]
    deed = np.where(flags[EAT], 1, np.where(flags[ATTACK], 2, np.where(flags[SHARE], 3, np.where(children > 0, 4, 0))))
    deeds = zeros(len(old["owner"]))
    deeds[tiles] = deed[rows]
    for name in ("species", "cell_type", "state", "bonds"):
        layers[name] = _code_changes(io, name, guess[name], new and new[name], now, came, 4)
    layers["energy"] = _code_changes(io, "energy", guess["energy"], new and new["energy"], now,
                                     came * _DEEDS + deeds[now], 4 * _DEEDS)
    layers["organism"] = _code_identities(io, guess["organism"], new and new["organism"], now, came)
    parents = dict(zip(layers["organism"][nests].tolist(), mother_ids.tolist()))
    return layers, events, at[flags[EAT] == 1], parents


# -- messages ------------------------------------------------------------------------
def _checksum(layers: dict[str, np.ndarray], food: np.ndarray) -> int:
    weight = np.arange(len(food), dtype=np.uint32) * np.uint32(2654435761) | np.uint32(1)
    total = 0
    for layer in (*(layers[name] for name in LAYERS), food):
        total = (total * 31 + int(np.sum(layer.astype(np.uint32) * weight, dtype=np.uint32))) % (1 << 32)
    return total


def _living(organism: np.ndarray) -> np.ndarray:
    ids = np.unique(organism)
    return ids[ids != 0]


def _code_delta(io, old: Picture, tick, world: World | None) -> Update:
    size, new = (old.width, old.height), world and world.layers
    tick = old.tick + io.numbers(1, [tick - old.tick] if io.writing else None)[0]
    fauna, animal_steps = _code_fauna(io, old.layers["fauna"], new and new["fauna"], old.food, size)
    blocks = patch(io, old.layers["blocks"], new and new["blocks"])
    parent_of = {}
    if io.writing:
        parent_of = {record["id"]: record["parent"] for record in world.organism_updates.values()
                     if isinstance(record, dict) and "id" in record and "parent" in record}
    cells, events, eaten, parents = _code_cells(io, old, new, world and world.events, parent_of)
    ground = {name: old.layers[name] for name in GROUND}
    layers = {**cells, "fauna": fauna, "blocks": blocks, **ground}

    happened = compact_food.what_happened(old.layers["fauna"], fauna, animal_steps, cells["owner"] != 0, eaten)
    food, climate = compact_food.code_food(io, old.food, old.climate, _tiles(layers, happened), size,
                                           *((world.food_before, world.food, world.warmth) if io.writing else ()))
    vanished = np.setdiff1d(_living(old.layers["organism"]), _living(cells["organism"])).tolist()
    now, first = np.unique(cells["organism"], return_index=True)
    owners = dict(zip(now.tolist(), cells["owner"][first].tolist()))
    organisms, updates, removed = code_organisms(
        io, old.organisms, *((world.organism_updates, world.organism_removed) if io.writing else (None, None)),
        vanished, (owners, parents), tick)
    picture = Picture(old.width, old.height, tick, old.number + 1, layers, food, climate, organisms)
    if picture.number % CHECK_EVERY == 0:
        _check(io, picture)
    return Update(picture, events, updates, removed)


def _check(io, picture: Picture) -> None:
    own = _checksum(picture.layers, picture.food)
    if io.numbers(1, [own] if io.writing else None)[0] != own:
        raise ProtocolError("compact map does not match the server's")


def _tiles(layers: dict[str, np.ndarray], happened: np.ndarray) -> Tiles:
    biome = np.minimum(layers["env_biome"], _BIOMES - 1).astype(np.int64)
    return Tiles(biome, (layers["env_material"] < _LAVA) & (layers["blocks"] == 0), happened)


# -- snapshots -----------------------------------------------------------------------
def _finer(half: int):
    """The tiles that halving the grid adds, and the known ones around each: first the
    middles of squares, then the middles of edges."""
    whole = 2 * half
    corners = ((-half, -half), (-half, half), (half, -half), (half, half))
    sides = ((-half, 0), (0, -half), (0, half), (half, 0))
    return ((half, half, whole, corners, 0), (0, half, whole, sides, 1), (half, 0, whole, sides, 1))


def _neighbour_ranks(codes: int) -> np.ndarray:
    """A number for every combination of four neighbours whatever their order: index a, b, c, d sorted."""
    ranks = np.zeros((codes,) * 4, dtype=np.int64)
    ordered = [(a, b, c, d) for a in range(codes) for b in range(a, codes) for c in range(b, codes) for d in range(c, codes)]
    ranks[tuple(np.array(ordered).T)] = np.arange(len(ordered))
    return ranks


def _code_coarse_first(io, beside: np.ndarray, besides: int, wanted, size) -> np.ndarray:
    """A layer of areas (a biome map): coarse tiles first, then finer ones, each guessed from the four around it."""
    width, height = size
    codes, = io.numbers(1, [int(wanted.max()) + 1] if io.writing else None)
    if not 0 < codes <= _MAX_CODES:
        raise ProtocolError("damaged compact message")
    ranks = _neighbour_ranks(codes + 1)                      # 0 stands for "beyond the edge"
    combinations = int(ranks.max()) + 1
    known = np.zeros((height + 2 * _COARSE, width + 2 * _COARSE), dtype=np.int64)
    beside = beside.reshape(height, width)
    wanted = wanted.reshape(height, width) if io.writing else None

    def code(model, first_y, first_x, step, around, scale):
        ys, xs = (part.ravel() for part in np.mgrid[first_y:height:step, first_x:width:step])
        near = np.sort([known[ys + dy + _COARSE, xs + dx + _COARSE] for dy, dx in around], axis=0)
        context = (ranks[tuple(near)] * besides + beside[ys, xs]) * _SCALES + scale
        values = io.symbols(model, context, wanted[ys, xs] if io.writing else None)
        known[ys + _COARSE, xs + _COARSE] = values + 1

    model = Model(combinations * besides * _SCALES, codes)
    code(model, 0, 0, _COARSE, ((0, 0),) * 4, 0)
    half = _COARSE // 2
    while half:
        for first_y, first_x, step, around, kind in _finer(half):
            code(model, first_y, first_x, step, around, min(half // 2, 2) * 2 + kind)
        half //= 2
    return (known[_COARSE:-_COARSE, _COARSE:-_COARSE] - 1).ravel()


def _code_ground(io, layers, size) -> dict[str, np.ndarray]:
    biome = _code_coarse_first(io, zeros(size[0] * size[1]), 1, layers and layers["env_biome"], size)
    beside = np.minimum(biome, _BIOMES - 1)
    material = _code_coarse_first(io, beside, _BIOMES, layers and layers["env_material"], size)
    return {"env_biome": biome.astype(np.uint8), "env_material": material.astype(np.uint8)}


def _code_start_food(io, ground: np.ndarray, blocks: np.ndarray, biome: np.ndarray, share: np.ndarray, food) -> np.ndarray:
    """All food: where there is some, then how much, in LEVELs and the rest."""
    level = share * (compact_food.CLIMATE_LEVELS - 1) // compact_food.FULL
    context = (ground * 2 + (blocks > 0)) * compact_food.CLIMATE_LEVELS + level
    some = io.symbols(Model(_BIOMES * 4 * 2 * compact_food.CLIMATE_LEVELS, 2), context, food > 0 if io.writing else None)
    at = np.flatnonzero(some)
    high = np.minimum(food[at] // compact_food.LEVEL, _FOOD_LEVELS - 1) if io.writing else None
    high = io.symbols(Model(_BIOMES, _FOOD_LEVELS), biome[at], high)
    full = high == compact_food.CAPACITY[biome[at]] // compact_food.LEVEL
    is_more = high == _FOOD_LEVELS - 1
    rest = food[at] - high * compact_food.LEVEL if io.writing else None
    low = io.symbols(Model(2, compact_food.LEVEL), full[~is_more].astype(np.int64), rest[~is_more] if io.writing else None)
    more = io.integers(Model.integers(), zeros(np.count_nonzero(is_more)), rest[is_more] if io.writing else None, signed=False)
    amount = high * compact_food.LEVEL
    amount[~is_more] += low
    amount[is_more] += more
    out = zeros(len(some))
    out[at] = amount
    return out


def _code_start_cells(io, layers, tiles: int) -> dict[str, np.ndarray]:
    at = positions(io, np.flatnonzero(layers["owner"]) if io.writing else None, tiles)
    found = {}
    for name in CELL_LAYERS:
        guess = np.zeros(tiles, dtype=_TYPES[name])
        if name == "species":
            guess = found["owner"].astype(_TYPES[name])
        wanted = layers and layers[name]
        if name in ("owner", "organism"):
            found[name] = _code_identities(io, guess, wanted, at, np.full(len(at), OTHER))
        else:
            found[name] = _code_changes(io, name, guess, wanted, at, zeros(len(at)), 1)
    return found


def _code_state(io, ground: dict[str, np.ndarray], picture: Picture | None, size) -> Picture:
    """Everything but the ground."""
    old, tiles = picture and picture.layers, size[0] * size[1]
    tick, number, offset = io.numbers(3, [picture.tick, picture.number, picture.climate.offset] if io.writing else None)
    biome = np.minimum(ground["env_biome"], _BIOMES - 1).astype(np.int64)
    kind = biome * 4 + np.minimum(ground["env_material"], 3)
    base = np.diff(picture.climate.base, prepend=0) // compact_food.BASE_STEP if io.writing else None
    base = io.integers(Model.integers(), zeros(len(compact_food.grid_tiles(*size))), base)
    climate = Climate(np.cumsum(base) * compact_food.BASE_STEP, offset)
    blocks = io.integers(Model.integers(_BIOMES * 4), kind, old and old["blocks"], signed=False).astype(np.uint8)
    fauna = patch(io, np.zeros(tiles, dtype=np.uint8), old and old["fauna"])
    food = _code_start_food(io, kind, blocks, biome, compact_food.growth_share(climate, *size), picture and picture.food)
    layers = {**_code_start_cells(io, old, tiles), "fauna": fauna, "blocks": blocks, **ground}
    known = picture.organisms if io.writing else None
    organisms, _, _ = code_organisms(io, {}, known, [], [], ({}, {}), tick)
    found = Picture(*size, tick, number, layers, food, climate, organisms)
    _check(io, found)
    return found


# -- both ends -----------------------------------------------------------------------
class MapSender:
    """The sending side. It remembers what receivers know, so every delta must reach all of them."""

    def __init__(self, world: WorldArrays, tick: int, organisms: dict[str, dict]):
        size, food = (world.w, world.h), world.env_food.ravel()
        if max(size) > MAX_SIDE:
            raise ValueError("world too large for the compact format")
        self._grid = compact_food.grid_tiles(*size)
        climate = compact_food.start_climate(world.env_temp.ravel()[self._grid])
        self._food = food.copy()
        self.picture = Picture(*size, tick, 0, _flat(world), compact_food.rounded(food), climate,
                               {key: dict(record) for key, record in organisms.items()})
        self._ground = None
        self._snapshot = (-1, b"")

    def delta(self, world: WorldArrays, tick: int, events: list, organism_updates: dict, organism_removed: list) -> bytes:
        """The message that takes every receiver to the world as it is now."""
        food = world.env_food.ravel()
        target = World(_flat(world), self._food, food, world.env_temp.ravel()[self._grid],
                       events, organism_updates, organism_removed)
        io = Encoder()
        update = _code_delta(io, self.picture, tick, target)
        self.picture, self._food = update.picture, food.copy()
        return _HEAD.pack(DELTA, update.picture.number) + io.finish()

    def snapshot(self) -> bytes:
        """The message a new receiver starts with."""
        picture = self.picture
        if self._snapshot[0] != picture.number:
            size = (picture.width, picture.height)
            if self._ground is None:
                io = Encoder()
                io.numbers(2, size)
                _code_ground(io, picture.layers, size)
                self._ground = io.finish()
            io = Encoder()
            _code_state(io, {name: picture.layers[name] for name in GROUND}, picture, size)
            head = _HEAD.pack(SNAPSHOT, len(self._ground))
            self._snapshot = (picture.number, head + self._ground + io.finish())
        return self._snapshot[1]


class MapReceiver:
    """The receiving side. A message that does not fit raises ProtocolError and
    changes nothing; ask for a new snapshot then."""

    def __init__(self) -> None:
        self.picture = None
        self._warmth = None

    def read(self, message: bytes) -> Update:
        if len(message) < _HEAD.size:
            raise ProtocolError("damaged compact message")
        kind, number = _HEAD.unpack_from(message)
        body = message[_HEAD.size:]
        if kind == SNAPSHOT:
            update = Update(_read_snapshot(body[:number], body[number:]), [], {}, [])
        elif kind == DELTA and self.picture is not None and number == self.picture.number + 1:
            io = Decoder(body)
            update = _code_delta(io, self.picture, None, None)
            io.finish()
        else:
            raise ProtocolError("missed a part of the compact map")
        self.picture = update.picture
        return update

    def world(self) -> WorldArrays:
        """The picture in the shape the rest of the client uses."""
        picture = self.picture
        if self._warmth is None or self._warmth[0] is not picture.climate:
            warmth = compact_food.temperature(picture.climate, picture.width, picture.height)
            self._warmth = (picture.climate, (warmth / compact_food.DEGREE).astype(np.float32))
        return WorldArrays.around({**picture.layers, "env_temp": self._warmth[1],
                                   "env_food": (picture.food / compact_food.UNIT).astype(np.float32)},
                                  picture.width, picture.height)


def _read_snapshot(ground: bytes, state: bytes) -> Picture:
    io = Decoder(ground)
    size = tuple(io.numbers(2))
    if not (0 < min(size) and max(size) <= MAX_SIDE):
        raise ProtocolError("damaged compact message")
    layers = _code_ground(io, None, size)
    io.finish()
    io = Decoder(state)
    picture = _code_state(io, layers, None, size)
    io.finish()
    return picture
