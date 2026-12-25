"""What the cells of a species see, kept as columns until somebody looks.

An observation holds one row for every pair of a cell and a tile it perceives,
and most programs read only a few of them. ``Sight`` therefore unpacks nothing
in advance: a column of the table becomes a Python list in one NumPy call when
it is first needed, and a ``Percept`` is made only for a tile a cell looks at.
"""
from __future__ import annotations

from typing import Any, NamedTuple

import numpy as np

from celltide.shared import observation as obs_format

# Tile layers of an observation behind some Percept fields.
LAYERS = {"material": "materials", "biome": "biomes", "block": "blocks", "animal": "fauna"}
# The eight tiles around a cell: offset, place in its 3x3 window, bond bit.
AROUND = tuple((dx, dy, (dy + 1) * 3 + dx + 1, 1 << bit) for bit, (dx, dy) in enumerate(
    (dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dx, dy) != (0, 0)))
# The offsets of every subset of those eight tiles, by its bits.
_SUBSETS = tuple(tuple((dx, dy) for dx, dy, _, bit in AROUND if subset & bit) for subset in range(256))


class _PerceptFields(NamedTuple):
    dx: int
    dy: int
    occupant: int
    species: int
    cell_type: int
    state: int
    energy: int
    food: float
    temp: float
    env_visible: bool = True
    # None: this tile's layer was not perceived, or the server does not send it.
    material: int | None = None
    biome: int | None = None
    block: int | None = None
    animal: int | None = None  # 0 none, 1 rabbit, 2 deer, 3 wolf


class Percept(_PerceptFields):
    """One perceived tile, relative to the observing cell (observation v2)."""
    __slots__ = ()
    EMPTY = obs_format.EMPTY
    MINE_BONDED = obs_format.MINE_BONDED
    MINE = obs_format.MINE
    ENEMY = obs_format.OTHER
    HIDDEN = obs_format.HIDDEN
    OUTSIDE = obs_format.OUTSIDE

    @property
    def direction(self) -> tuple[int, int]:
        return (self.dx, self.dy)

    @property
    def in_bounds(self) -> bool:
        return self.occupant != self.OUTSIDE

    @property
    def is_empty(self) -> bool:
        return self.occupant == self.EMPTY

    @property
    def is_mine(self) -> bool:
        return self.occupant in (self.MINE, self.MINE_BONDED)

    @property
    def is_bonded(self) -> bool:
        return self.occupant == self.MINE_BONDED

    @property
    def is_enemy(self) -> bool:
        return self.occupant == self.ENEMY

    @property
    def is_animal(self) -> bool:
        """A wild animal stands here: it blocks moves and births; ATTACK hunts it."""
        return bool(self.animal)

    @property
    def is_hidden(self) -> bool:
        """Occupied by another player's cell whose details are hidden."""
        return self.occupant == self.HIDDEN


class _NeighborFields(NamedTuple):
    dx: int
    dy: int
    in_bounds: bool
    is_mine: bool
    species: int
    cell_type: int
    state: int
    energy: int
    food: float
    is_bonded: bool = False
    material: int | None = None
    biome: int | None = None
    observed: bool = True
    block: int | None = None


class Neighbor(_NeighborFields):
    """One of the eight tiles around a cell."""
    __slots__ = ()

    @property
    def is_empty(self) -> bool:
        return self.observed and self.in_bounds and self.species == 0

    @property
    def is_enemy(self) -> bool:
        return self.in_bounds and self.species != 0 and not self.is_mine


# Column of the percept table behind each Percept field.
_SOURCES = {"cell_type": "type"}


class Sight:
    """The percept table of one tick, shared by every cell of the player."""

    def __init__(self, observation: dict[str, Any]) -> None:
        self._observation = observation
        self._table = observation["percepts"]
        count = len(observation["cells"])
        self._bounds = np.searchsorted(self._table["observer"], np.arange(count + 1)).tolist()
        self._columns: dict[str, list] = {}
        self._windows: list | None = None
        self._kinds: dict[str, list] = {}

    def column(self, field: str) -> list:
        """One Percept field for every row of the table."""
        if field not in self._columns:
            if field in LAYERS:
                self._columns[field] = [None if v < 0 else v for v in self._layer(LAYERS[field]).tolist()]
            else:
                self._columns[field] = self._table[_SOURCES.get(field, field)].tolist()
        return self._columns[field]

    def _layer(self, source: str) -> np.ndarray:
        """A tile layer read at each row's tile; -1 where it was not perceived."""
        tiles, table = self._observation["tiles"], self._table
        values = np.full(len(table), -1, dtype=np.int64)
        layer = self._observation.get(source)
        if layer is None or len(layer) != len(tiles) or not len(tiles):
            return values
        rows = np.flatnonzero(table["env_visible"])
        tile = self._tile_of(rows)
        values[rows[tile >= 0]] = np.asarray(layer)[tile[tile >= 0]]
        return values

    def _tile_of(self, rows: np.ndarray) -> np.ndarray:
        """Index of the visible tile each percept row is about, or -1."""
        cells, tiles, table = self._observation["cells"], self._observation["tiles"], self._table[rows]
        keys = obs_format.tile_keys(tiles["x"], tiles["y"])
        order = np.argsort(keys)
        wanted = obs_format.tile_keys(cells["x"][table["observer"]] + table["dx"].astype(np.int64),
                                      cells["y"][table["observer"]] + table["dy"].astype(np.int64))
        found = order[np.minimum(np.searchsorted(keys, wanted, sorter=order), len(keys) - 1)]
        return np.where((keys[found] == wanted) & tiles["env_visible"][found], found, -1)

    def window(self, index: int) -> list:
        """Rows of the 3x3 tiles around a cell in row-major order; -1 where unperceived."""
        if self._windows is None:
            table = self._table
            dx, dy = table["dx"].astype(np.int64), table["dy"].astype(np.int64)
            rows = np.flatnonzero((np.abs(dx) <= 1) & (np.abs(dy) <= 1))
            windows = np.full((len(self._bounds) - 1, 9), -1, dtype=np.int64)
            windows[table["observer"][rows], (dy[rows] + 1) * 3 + dx[rows] + 1] = rows
            self._windows = windows.tolist()
        return self._windows[index]

    def around(self, index: int, kind: str) -> tuple:
        """Offsets of the neighbours of one kind: "vacant" tiles are known to hold no
        cell, "clear" ones no block either, "strangers" hold another player's cell."""
        if kind not in self._kinds:
            self.window(index)
            rows = np.asarray(self._windows, dtype=np.int64)[:, [slot for _, _, slot, _ in AROUND]]
            occupant, species = self._table["occupant"], self._table["species"]
            if kind == "strangers":
                holds = ((occupant == obs_format.OTHER) | (occupant == obs_format.HIDDEN)) & (species != 0)
            else:
                holds = (occupant == obs_format.EMPTY) & (species == 0)
                if kind == "clear":
                    holds &= self._layer(LAYERS["block"]) <= 0
            bits = np.packbits((rows >= 0) & holds[rows], axis=1, bitorder="little")[:, 0]
            self._kinds[kind] = [_SUBSETS[subset] for subset in bits.tolist()]
        return self._kinds[kind][index]

    def offsets(self, index: int) -> dict:
        """(dx, dy) -> row, for every tile a cell perceives."""
        lo, hi = self._bounds[index:index + 2]
        return dict(zip(zip(self.column("dx")[lo:hi], self.column("dy")[lo:hi]), range(lo, hi)))

    def percept(self, row: int) -> Percept:
        return Percept._make([self.column(field)[row] for field in Percept._fields])

    def percepts(self, index: int) -> list[Percept]:
        """Every tile a cell perceives, in table order."""
        lo, hi = self._bounds[index:index + 2]
        return [Percept._make(row) for row in zip(*(self.column(field)[lo:hi] for field in Percept._fields))]
