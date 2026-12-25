"""One tick as arrays: every own cell with its 3x3 window, grouped by entity.

The HTTP service builds a Scene from the game client's JSON, training builds it
straight from the simulation's tables, and everything after that is shared.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from celltide.shared.observation import EMPTY, MINE

# The 3x3 window in row-major order; a direction is an index into it.
OFFSETS = np.array([(dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1)], dtype=np.int64)
CENTRE = 4
# The bit of ``bonds`` that stands for each direction (0 for the centre).
BOND_BITS = np.array([1, 2, 4, 8, 0, 16, 32, 64, 128], dtype=np.int64)
UNKNOWN = -1

_CELL_COLUMNS = ("cell_id", "x", "y", "type", "energy", "bonds", "entity")
_TILE_COLUMNS = ("x", "y", "occupant", "type", "energy", "env_visible")
_LAYERS = ("biomes", "materials", "blocks", "fauna")
_MAX_SIDE = 4096


@dataclass(frozen=True)
class Scene:
    """n cells in E entities. Arrays named after the window have shape (n, 9)."""
    tick: int
    world_run: str
    width: int
    constraints: dict[str, Any]
    cell_id: np.ndarray
    x: np.ndarray
    y: np.ndarray
    kind: np.ndarray
    energy: np.ndarray
    bonds: np.ndarray
    entity: np.ndarray       # each cell's row in entity_ids
    entity_ids: np.ndarray   # (E,) the server's numbers, ascending
    sizes: np.ndarray        # (E,) cells per entity
    leaders: np.ndarray      # (E,) the row of each entity's oldest cell
    known: np.ndarray        # window: this tile was perceived
    occupant: np.ndarray     # window: EMPTY, MINE, OTHER, HIDDEN or UNKNOWN
    kin: np.ndarray          # window: entity row of the own cell there, or -1
    their_kind: np.ndarray
    their_energy: np.ndarray
    food: np.ndarray
    block: np.ndarray
    animal: np.ndarray
    material: np.ndarray
    biome: np.ndarray        # (n,) underfoot
    temperature: np.ndarray  # (n,) underfoot

    @property
    def tile(self) -> np.ndarray:
        """(n,) one number per position."""
        return self.y * self.width + self.x

    def per_entity(self, values: np.ndarray) -> np.ndarray:
        """(E,) sums of a per-cell column."""
        return np.bincount(self.entity, weights=values, minlength=len(self.entity_ids))


def scene_from_observation(observation: dict[str, Any]) -> Scene:
    """From the server's own observation tables (used for training and tests)."""
    cells, tiles = observation["cells"], observation["tiles"]
    layers = {name: np.asarray(observation[name], dtype=np.int64) if name in observation
              else np.zeros(len(tiles), dtype=np.int64) for name in _LAYERS}
    return _build(observation["tick"], observation["world_run"], observation["constraints"],
                  {name: cells[name].astype(np.int64) for name in _CELL_COLUMNS},
                  {name: tiles[name].astype(np.int64) for name in _TILE_COLUMNS},
                  tiles["food"].astype(np.float64), tiles["temp"].astype(np.float64), layers)


def scene_from_message(message: Any) -> Scene:
    """From the client's JSON request. Raises ValueError for anything unusable.

    The messages are ASCII because they end up in an HTTP status line.
    """
    if not isinstance(message, dict):
        raise ValueError("the request must be a JSON object")
    if message.get("version") != 1 or type(message.get("tick")) is not int:
        raise ValueError("expected version 1 and an integer tick")
    observation, constraints = message.get("observation"), message.get("constraints")
    if not isinstance(observation, dict):
        raise ValueError("this game server sends no entity numbers, which the memory needs; it is too old")
    if not isinstance(constraints, dict) or not all(
            type(constraints.get(side)) is int and 0 < constraints[side] <= _MAX_SIDE for side in ("world_w", "world_h")):
        raise ValueError("constraints must give world_w and world_h")
    try:
        cells = _columns(observation["cells"], _CELL_COLUMNS)
        tiles = _columns(observation["tiles"], (*_TILE_COLUMNS, "food", "temp"))
        count = len(tiles["x"])
        layers = {name: np.asarray(observation.get(name, np.zeros(count)), dtype=np.int64) for name in _LAYERS}
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("malformed cells or tiles table") from exc
    if any(layer.shape != (count,) for layer in layers.values()):
        raise ValueError("a map layer does not match the tiles")
    for table in (cells, tiles):
        if np.any((table["x"] < 0) | (table["x"] >= constraints["world_w"])
                  | (table["y"] < 0) | (table["y"] >= constraints["world_h"])):
            raise ValueError("coordinates outside the world")
    food, temperature = tiles.pop("food"), tiles.pop("temp")
    whole = [{name: column.astype(np.int64) for name, column in table.items()} for table in (cells, tiles)]
    return _build(message["tick"], str(observation.get("world_run", "")), constraints, *whole, food, temperature, layers)


def _columns(table: dict[str, Any], names: tuple[str, ...]) -> dict[str, np.ndarray]:
    columns = table["columns"]
    rows = np.asarray(table["rows"], dtype=np.float64).reshape(-1, len(columns))
    if not np.isfinite(rows).all():
        raise ValueError("not a finite number")
    return {name: rows[:, columns.index(name)] for name in names}


def _build(tick: int, world_run: str, constraints: dict[str, Any], cells: dict[str, np.ndarray],
           tiles: dict[str, np.ndarray], food: np.ndarray, temperature: np.ndarray,
           layers: dict[str, np.ndarray]) -> Scene:
    width, height = constraints["world_w"], constraints["world_h"]
    entity_ids, entity = np.unique(cells["entity"], return_inverse=True)
    oldest = np.lexsort((cells["cell_id"], entity))
    leaders = oldest[np.searchsorted(entity[oldest], np.arange(len(entity_ids)))]

    # A map of row numbers with a border; the row after the last one means "nothing known".
    near_x = cells["x"][:, None] + OFFSETS[:, 0] + 1
    near_y = cells["y"][:, None] + OFFSETS[:, 1] + 1

    def window_rows(xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        rows = np.full((height + 2, width + 2), len(xs), dtype=np.int64)
        rows[ys + 1, xs + 1] = np.arange(len(xs))
        return rows[near_y, near_x]

    seen = window_rows(tiles["x"], tiles["y"])
    own = window_rows(cells["x"], cells["y"])

    def window(column: np.ndarray, unknown: float = 0) -> np.ndarray:
        return np.append(column, np.asarray([unknown], dtype=column.dtype))[seen]

    visible = window(tiles["env_visible"]) != 0
    return Scene(
        tick=tick, world_run=world_run, width=width, constraints=constraints,
        cell_id=cells["cell_id"], x=cells["x"], y=cells["y"], kind=cells["type"], energy=cells["energy"],
        bonds=cells["bonds"], entity=entity, entity_ids=entity_ids,
        sizes=np.bincount(entity, minlength=len(entity_ids)), leaders=leaders,
        known=seen < len(tiles["x"]), occupant=window(tiles["occupant"], UNKNOWN), kin=np.append(entity, -1)[own],
        their_kind=window(tiles["type"]), their_energy=window(tiles["energy"]),
        food=np.where(visible, np.maximum(window(food), 0), 0),
        block=np.where(visible, window(layers["blocks"]), 0), animal=np.where(visible, window(layers["fauna"]), 0),
        material=np.where(visible, window(layers["materials"]), 0),
        biome=window(layers["biomes"])[:, CENTRE], temperature=window(temperature)[:, CENTRE])


def is_empty(scene: Scene) -> np.ndarray:
    return scene.occupant == EMPTY


def is_mine(scene: Scene) -> np.ndarray:
    return scene.occupant == MINE
