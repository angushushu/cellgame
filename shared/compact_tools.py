"""Pieces that the compact formats are built from (see compact_map.py).

Every function describes a part of a message once, for writing and reading alike:
``io`` is an entropy Encoder or Decoder. The wanted values are only looked at when
writing; both ways the function returns what the reader knows afterwards.
"""
from __future__ import annotations

import numpy as np

from .entropy import Model
from .protocol import ProtocolError

# Where something on a tile can go in one tick: nowhere, or one of eight neighbours.
STEPS = ((0, 0), (-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1))
GONE = len(STEPS)
_STEP_X = np.array([dx for dx, _ in STEPS] + [0], dtype=np.int64)
_STEP_Y = np.array([dy for _, dy in STEPS] + [0], dtype=np.int64)


def zeros(count: int) -> np.ndarray:
    return np.zeros(count, dtype=np.int64)


def positions(io, at, size: int) -> np.ndarray:
    """A sorted list of tiles: how many tiles lie between each and the next."""
    count, = io.numbers(1, [len(at)] if io.writing else None)
    if not 0 <= count <= size:
        raise ProtocolError("damaged compact message")
    gaps = np.diff(at, prepend=-1) - 1 if io.writing else None
    found = np.cumsum(io.integers(Model.integers(), zeros(count), gaps, signed=False) + 1) - 1
    if count and found[-1] >= size:
        raise ProtocolError("damaged compact message")
    return found


def patch(io, guess: np.ndarray, wanted) -> np.ndarray:
    """The wanted layer: a guess, and a list of the tiles where it is wrong."""
    at = positions(io, np.flatnonzero(guess != wanted) if io.writing else None, len(guess))
    values = io.integers(Model.integers(), zeros(len(at)), wanted[at] if io.writing else None)
    out = guess.copy()
    out[at] = values.astype(out.dtype)
    return out


def step_targets(at: np.ndarray, steps: np.ndarray, width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    """(tile each step leads to, whether that is on the map)."""
    x, y = at % width + _STEP_X[steps], at // width + _STEP_Y[steps]
    return y * width + x, (x >= 0) & (x < width) & (y >= 0) & (y < height)


def follow(at: np.ndarray, width: int, height: int, tests, first_step: int = 0) -> np.ndarray:
    """Which step each thing took. Each test(rows, tiles) says where thing and tile
    look alike; the first match counts, and no two things get the same tile."""
    steps = np.full(len(at), GONE, dtype=np.int64)
    taken = np.zeros(width * height, dtype=bool)
    for test in tests:
        for step in range(first_step, len(STEPS)):
            rows = np.flatnonzero(steps == GONE)
            tiles, inside = step_targets(at[rows], np.full(len(rows), step), width, height)
            rows, tiles = rows[inside], tiles[inside]
            free = ~taken[tiles]
            rows, tiles = rows[free], tiles[free]
            alike = test(rows, tiles)
            steps[rows[alike]] = step
            taken[tiles[alike]] = True
    return steps


def arrivals(at: np.ndarray, steps: np.ndarray, width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    """(rows that are still there, their tiles)."""
    rows = np.flatnonzero(steps != GONE)
    tiles, inside = step_targets(at[rows], steps[rows], width, height)
    if not inside.all():
        raise ProtocolError("damaged compact message")
    return rows, tiles
