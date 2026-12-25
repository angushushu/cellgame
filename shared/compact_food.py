"""Food on the compact map stream: both sides grow the plants, the message corrects them.

Most food changes follow rules: animals and cells take known bites, and every
few ticks all plants grow by a formula. Sending the formula's inputs is far
cheaper than sending its results, so the receiver works out the growth and the
message only names what the formula cannot know: which plants withered, where a
new one sprouted, and any tile that ended up too far off.

The page shows food as a tint, so the picture may differ from the world by up to
TOLERANCE; whether there is food at all is always right. The sender keeps the
receiver's picture and corrects *that*, so errors never add up.

Everything is in whole numbers, which Python and JavaScript compute alike:
food in 1/32, temperature in 1/16 degree, known at one tile in 8 x 8 and
interpolated between. The numbers of the formula are part of the format. If the
game's own (server/ecosystem.py, wildlife.py) change, these predictions get
worse and messages longer, but never wrong.
"""
from __future__ import annotations

from typing import NamedTuple

import numpy as np

from .compact_tools import GONE, positions, zeros
from .entropy import Model

UNIT = 32                      # one food
TOLERANCE = 8                  # 0.25 food
LEVEL = 8                      # corrections are rounded to 0.25 food
SPROUT = UNIT
VISIBLE = 3                    # less than 1/12 food is not shown
DEGREE = 16
FROST, SCORCH, FULL = 2 * DEGREE, 38 * DEGREE, 10 * DEGREE   # full growth FULL away from both ends
FERTILITY = np.array([0, 100, 120, 15, 50], dtype=np.int64)  # percent, by biome
CAPACITY = np.array([0, 15, 20, 6, 10], dtype=np.int64) * UNIT
GRID = 8
BASE_STEP = DEGREE // 4       # the coarse map is this precise
CLIMATE_LEVELS = 11            # contexts
CHANCE_LEVELS = 64
GROWTH_SHARE = 100             # plants grew if more than one tile in this many changed

# What happened on a tile, and how much food that usually moves. Animal kinds: rabbit, deer, wolf.
EATEN, HERE, LEFT, DIED, CELL = 1, 2, 5, 8, 11
CHANGE = np.array([0, -5, -1, -2, 0, -1, -2, 0, 2, 4, 3, 0], dtype=np.int64) * UNIT


class Climate(NamedTuple):
    """Temperature: a fixed coarse map plus one offset for the whole world."""
    base: np.ndarray
    offset: int


class Tiles(NamedTuple):
    """What else is known about each tile this tick."""
    biome: np.ndarray
    is_open: np.ndarray        # plants can grow here
    happened: np.ndarray       # index into CHANGE


def visible(food: np.ndarray) -> np.ndarray:
    """Whether the page shows any food for these real amounts (state_frame.FOOD_SCALE)."""
    return np.floor(food * 12) >= 1


def rounded(food: np.ndarray) -> np.ndarray:
    """Real amounts as the receiver gets them when nothing predicted them."""
    level = np.floor(food * (UNIT // LEVEL) + .5).astype(np.int64)
    return np.where(visible(food), np.maximum(level, 1) * LEVEL, 0)


def fits(guess: np.ndarray, food: np.ndarray) -> np.ndarray:
    return (np.abs(guess - food * UNIT) <= TOLERANCE) & ((guess >= VISIBLE) == visible(food))


# -- climate -------------------------------------------------------------------------
def grid_tiles(width: int, height: int) -> np.ndarray:
    """The tiles whose temperature is sent."""
    ys, xs = (np.minimum(np.arange((n + GRID - 1) // GRID) * GRID + GRID // 2, n - 1) for n in (height, width))
    return (ys[:, None] * width + xs).ravel()


def _between(size: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For each row (or column): the grid lines around it and how near it is to the second."""
    count = (size + GRID - 1) // GRID
    place = np.maximum(np.arange(size) - GRID // 2, 0)
    first = np.minimum(place // GRID, count - 1)
    return first, np.minimum(first + 1, count - 1), place % GRID


def temperature(climate: Climate, width: int, height: int) -> np.ndarray:
    """Every tile's temperature, interpolated."""
    grid = np.clip(climate.base + climate.offset, 0, 40 * DEGREE).reshape(-1, (width + GRID - 1) // GRID)
    top, bottom, down = _between(height)
    left, right, across = _between(width)
    rows = grid[top] * (GRID - down)[:, None] + grid[bottom] * down[:, None]
    return (rows[:, left] * (GRID - across) + rows[:, right] * across).ravel() // (GRID * GRID)


def growth_share(climate: Climate, width: int, height: int) -> np.ndarray:
    """How well plants grow on every tile: 0 to FULL."""
    warm = temperature(climate, width, height)
    return np.clip(np.minimum(warm - FROST, SCORCH - warm), 0, FULL)


def start_climate(wanted: np.ndarray) -> Climate:
    """A sender's first climate. wanted: real temperatures at grid_tiles."""
    return Climate(np.round(wanted * DEGREE / BASE_STEP).astype(np.int64) * BASE_STEP, 0)


def code_climate(io, old: Climate, wanted) -> Climate:
    """wanted: real temperatures at grid_tiles."""
    offset, base = old.offset, None
    if io.writing:
        real = np.round(wanted * DEGREE).astype(np.int64)
        inside = (real > 0) & (real < 40 * DEGREE)
        if inside.any():
            offset = int(np.median((real - old.base)[inside]))
        off = np.abs(np.clip(old.base + offset, 0, 40 * DEGREE) - real) > DEGREE // 2
        base = np.where(off, (real - offset + BASE_STEP // 2) // BASE_STEP * BASE_STEP, old.base)
    offset, = io.numbers(1, [offset - old.offset] if io.writing else None)
    fixes = io.integers(Model.integers(), zeros(len(old.base)), base - old.base if io.writing else None)
    return Climate(old.base + fixes, old.offset + offset)


# -- plants --------------------------------------------------------------------------
def grown(food: np.ndarray, rate: int, share: np.ndarray, tiles: Tiles) -> np.ndarray:
    """Food after one growth step at rate percent."""
    room = np.maximum(CAPACITY[tiles.biome] - food, 0)
    speed = rate * FERTILITY[tiles.biome] * share * np.maximum(food, SPROUT) * room
    slowness = 100 * 100 * FULL * np.maximum(CAPACITY[tiles.biome], 1)
    more = np.minimum((speed + slowness // 2) // slowness, room)
    return np.where(tiles.is_open & (food > 0), food + more, food)


def withered(food: np.ndarray) -> np.ndarray:
    half = food // 2
    return np.where(half >= SPROUT, half, 0)


def _fit_rate(before: np.ndarray, after: np.ndarray, share: np.ndarray, tiles: Tiles) -> int:
    """The growth rate that explains these real changes best, 0 if plants did not grow."""
    room = CAPACITY[tiles.biome] / UNIT
    typical = tiles.is_open & (tiles.happened == 0) & (before > 1) & (before < .8 * room) & (after > before) & (share > 0)
    full = FERTILITY[tiles.biome] / 100 * share / FULL * before * (1 - before / np.maximum(room, 1))
    if not typical.any():
        return 0
    return int(np.clip(np.round(100 * np.median((after - before)[typical] / full[typical])), 0, 100))


def _bites(io, food: np.ndarray, tiles: Tiles, right) -> np.ndarray:
    """Food after what animals and cells did. right(tiles, food): whether that amount explains the world."""
    at = np.flatnonzero((tiles.happened > 0) & ((food > 0) | ((tiles.happened >= DIED) & (tiles.happened < CELL))))
    kind, old = tiles.happened[at], food[at]
    options = np.stack([old, np.maximum(old + CHANGE[kind], 0), zeros(len(at))])
    choice = None
    if io.writing:
        good = np.stack([right(at, option) for option in options])
        choice = np.where(good.any(axis=0), np.argmax(good, axis=0), 0)
    context = kind * 2 + (old + CHANGE[kind] < VISIBLE)
    choice = io.symbols(Model(2 * len(CHANGE), len(options)), context, choice)
    out = food.copy()
    out[at] = options[choice, np.arange(len(at))]
    return out


def _grow(io, food: np.ndarray, real, rate: int, share: np.ndarray, tiles: Tiles, width: int) -> np.ndarray:
    """A growth step: plants wither or grow, then bare tiles beside plants may sprout."""
    climate = share * (CLIMATE_LEVELS - 1) // FULL
    lawful = grown(food, rate, share, tiles)
    shrunk = grown(withered(food), rate, share, tiles)
    at = np.flatnonzero(food > 0)
    context = climate[at] * 2 + (food[at] < 2 * SPROUT)
    did = (~fits(lawful[at], real[at]) & fits(shrunk[at], real[at])).astype(np.int64) if io.writing else None
    did = io.symbols(Model(2 * CLIMATE_LEVELS, 2), context, did)
    out = lawful.copy()
    out[at] = np.where(did == 1, shrunk[at], lawful[at])

    chance = rate * FERTILITY[tiles.biome] * share * _planted_neighbours(out >= SPROUT, width)
    at = np.flatnonzero(tiles.is_open & (out == 0) & (chance > 0))
    did = fits(np.full(len(at), SPROUT), real[at]).astype(np.int64) if io.writing else None
    did = io.symbols(Model(CHANCE_LEVELS, 2), _half_octaves(chance[at]), did)
    out[at] = did * SPROUT
    return out


def _planted_neighbours(planted: np.ndarray, width: int) -> np.ndarray:
    padded = np.pad(planted.reshape(-1, width).astype(np.int64), 1)
    rows = padded[:-2] + padded[1:-1] + padded[2:]
    return (rows[:, :-2] + rows[:, 1:-1] + rows[:, 2:]).ravel() - planted


def _half_octaves(values: np.ndarray) -> np.ndarray:
    """0..63 for whole numbers from 1 to 2**32: twice the position of the top bit, plus the bit after it."""
    top = np.frexp(values.astype(np.float64))[1].astype(np.int64)
    return (top - 1) * 2 + (values >> np.maximum(top - 2, 0) & (top > 1))


def _correct(io, food: np.ndarray, real) -> np.ndarray:
    """Replace what is too far off."""
    at = positions(io, np.flatnonzero(~fits(food, real)) if io.writing else None, len(food))
    levels = rounded(real[at]) // LEVEL if io.writing else None
    out = food.copy()
    out[at] = io.integers(Model.integers(), zeros(len(at)), levels, signed=False) * LEVEL
    return out


def code_food(io, food: np.ndarray, climate: Climate, tiles: Tiles, size: tuple[int, int],
              before=None, real=None, warmth=None) -> tuple[np.ndarray, Climate]:
    """Food (in UNITs) and climate after a tick.

    When writing: the world's food before and after, and its temperatures at grid_tiles.
    """
    rate = 0
    if io.writing and np.count_nonzero(before != real) * GROWTH_SHARE > len(food):
        # Fitted with the climate that is about to be sent.
        probe = code_climate(_Discard(), climate, warmth)
        rate = _fit_rate(before, real, growth_share(probe, *size), tiles)
    rate, = io.numbers(1, [rate] if io.writing else None)
    share = None
    if rate:
        climate = code_climate(io, climate, warmth)
        share = growth_share(climate, *size)

    def right(at, amount):
        if not rate:
            return fits(amount, real[at])
        here = Tiles(*(column[at] for column in tiles))
        return (fits(grown(amount, rate, share[at], here), real[at])
                | fits(grown(withered(amount), rate, share[at], here), real[at]))

    food = _bites(io, food, tiles, right)
    if rate:
        food = _grow(io, food, real, rate, share, tiles, size[0])
    return _correct(io, food, real), climate


class _Discard:
    """An encoder that keeps nothing: to see what a part would become."""

    writing = True

    @staticmethod
    def numbers(count, values):
        return values

    @staticmethod
    def integers(model, context, values, signed=True):
        return values


def what_happened(old_fauna: np.ndarray, new_fauna: np.ndarray, steps: np.ndarray, is_cell: np.ndarray,
                  eaten: np.ndarray) -> np.ndarray:
    """Per tile, an index into CHANGE. steps: what each old animal did; eaten: tiles where a cell ate."""
    happened = np.where(is_cell, CELL, 0)
    at = np.flatnonzero(old_fauna)
    kind = np.minimum(old_fauna[at].astype(np.int64), 3) - 1
    happened[at] = np.where(steps == GONE, DIED, LEFT) + kind
    now = np.flatnonzero(new_fauna)
    here = HERE + np.minimum(new_fauna[now].astype(np.int64), 3) - 1
    died = (happened[now] >= DIED) & (happened[now] < CELL)
    happened[now] = np.where(died, happened[now], here)
    happened[eaten] = EATEN
    return happened
