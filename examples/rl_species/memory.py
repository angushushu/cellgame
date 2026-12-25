"""What each entity remembers.

One row per entity, found again through the server's entity number, so nothing
is shared between entities. A newborn or split-off entity starts with a copy of
its parent's row and then goes its own way; the row of a dead one is dropped.

Every step returns a new Memory and leaves the old one untouched.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from .scene import CENTRE, OFFSETS, Scene, is_mine

PLACES = 4                 # food tiles an entity can remember
PLACE_LIFETIME = 60        # ticks until a remembered tile is given up
WORTH_REMEMBERING = 1.0    # food
DISTANCE_PENALTY, AGE_PENALTY = 0.5, 0.05   # how much a far or old place loses against a near, fresh one
TRACES = ("fed", "plenty", "crowd", "danger")
TRACE_KEEP = 0.9           # share of a trace that survives a tick: a memory of about ten ticks
NO_ACTION = -1

# The per-entity columns, with what an entity without a past starts from.
_BLANK = {"born": NO_ACTION, "heading": CENTRE, "last_action": NO_ACTION, "energy": 0.0, "traces": 0.0, "places": 0.0}


@dataclass(frozen=True)
class Memory:
    world_run: str
    tick: int
    ids: np.ndarray          # (E,) the server's entity numbers
    born: np.ndarray         # (E,) tick at which the entity was first seen
    heading: np.ndarray      # (E,) direction of the last step (scene.OFFSETS); CENTRE is none
    last_action: np.ndarray  # (E,) what its leading cell chose last (options.Choice)
    energy: np.ndarray       # (E,) total energy at the last tick
    traces: np.ndarray       # (E, len(TRACES)) fading averages of what happened to it
    places: np.ndarray       # (E, PLACES, 4) x, y, food, tick seen; food 0 is an unused slot
    # Which cell was in which entity, and which births were asked for: this is
    # how an unknown entity number is traced back to its parent.
    cell_ids: np.ndarray     # (n,)
    cell_entity: np.ndarray  # (n,) row in ids
    births: np.ndarray       # (b, 3) tile, row of the parent cell, direction


def blank(world_run: str = "") -> Memory:
    none = np.empty(0, dtype=np.int64)
    return Memory(world_run, NO_ACTION, ids=none, born=none, heading=none, last_action=none,
                  energy=np.empty(0), traces=np.empty((0, len(TRACES))), places=np.empty((0, PLACES, 4)),
                  cell_ids=none, cell_entity=none, births=np.empty((0, 3), dtype=np.int64))


def find(keys: np.ndarray, wanted: np.ndarray) -> np.ndarray:
    """The index of each wanted value in keys, or -1."""
    if not len(keys):
        return np.full(len(wanted), -1, dtype=np.int64)
    order = np.argsort(keys, kind="stable")
    at = order[np.minimum(np.searchsorted(keys, wanted, sorter=order), len(keys) - 1)]
    return np.where(keys[at] == wanted, at, -1)


def recall(memory: Memory, scene: Scene) -> tuple[Memory, np.ndarray]:
    """The memory with one row per entity of this scene, and each cell's origin:
    the row it, or the cell that gave birth to it, had in the previous scene (-1: none)."""
    if memory.world_run != scene.world_run or memory.tick > scene.tick:
        memory = blank(scene.world_run)      # entity numbers start over with every world
    itself = find(memory.cell_ids, scene.cell_id)
    birth = np.where(itself < 0, find(memory.births[:, 0], scene.tile), -1)
    births = np.vstack([memory.births, [-1, -1, CENTRE]])    # row -1: no birth
    origin = np.where(itself >= 0, itself, births[birth, 1])

    same = find(memory.ids, scene.entity_ids)
    leader_origin, leader_birth = origin[scene.leaders], birth[scene.leaders]
    parent = np.append(memory.cell_entity, -1)[leader_origin]
    row = np.where(same >= 0, same, parent)
    columns = {name: np.concatenate([getattr(memory, name),
                                     np.full((1, *getattr(memory, name).shape[1:]), value, getattr(memory, name).dtype)])[row]
               for name, value in _BLANK.items()}
    new = same < 0
    newborn_heading = np.where(leader_birth >= 0, births[leader_birth, 2], columns["heading"])
    return replace(
        memory, tick=scene.tick, ids=scene.entity_ids,
        born=np.where(new, scene.tick, columns["born"]),
        heading=np.where(new, newborn_heading, columns["heading"]),
        last_action=np.where(new, NO_ACTION, columns["last_action"]),
        energy=np.where(new, scene.per_entity(scene.energy), columns["energy"]),
        traces=columns["traces"], places=columns["places"],
        cell_ids=scene.cell_id, cell_entity=scene.entity, births=memory.births[:0]), origin


def take_in(memory: Memory, scene: Scene, threatened: np.ndarray) -> Memory:
    """Update every entity's traces and places with what its own cells perceive."""
    if not len(memory.ids):
        return memory
    energy = scene.per_entity(scene.energy)
    others = is_mine(scene) & (scene.kin != scene.entity[:, None])
    now = np.stack([
        np.clip((energy - memory.energy) / 5, 0, 2),
        np.clip(scene.per_entity(scene.food.sum(axis=1)) / scene.sizes / 10, 0, 2),
        scene.per_entity(others.sum(axis=1)) / scene.sizes / 8,
        scene.per_entity(threatened) > 0,
    ], axis=1)
    return replace(memory, energy=energy, traces=TRACE_KEEP * memory.traces + (1 - TRACE_KEEP) * now,
                   places=_places(memory, scene))


def _places(memory: Memory, scene: Scene) -> np.ndarray:
    """The best food tiles each entity sees or remembers; what it sees replaces what it remembered."""
    entities = len(memory.ids)
    cell, slot = np.nonzero(scene.known)
    seen = np.stack([scene.x[cell] + OFFSETS[slot, 0], scene.y[cell] + OFFSETS[slot, 1],
                     scene.food[cell, slot], np.full(len(cell), scene.tick)], axis=1)
    rows = np.concatenate([seen, memory.places.reshape(-1, 4)])
    owner = np.concatenate([scene.entity[cell], np.repeat(np.arange(entities), PLACES)])
    # The same tile twice for one entity: np.unique keeps the first, which is the one seen now.
    tile = rows[:, 1].astype(np.int64) * scene.width + rows[:, 0].astype(np.int64)
    first = np.unique((owner << 32) + tile, return_index=True)[1]
    rows, owner = rows[first], owner[first]
    age = scene.tick - rows[:, 3]
    keep = (rows[:, 2] >= WORTH_REMEMBERING) & (age <= PLACE_LIFETIME)
    rows, owner, age = rows[keep], owner[keep], age[keep]
    away = np.maximum(np.abs(rows[:, 0] - scene.x[scene.leaders[owner]]),
                      np.abs(rows[:, 1] - scene.y[scene.leaders[owner]]))
    worth = rows[:, 2] - DISTANCE_PENALTY * away - AGE_PENALTY * age
    order = np.lexsort((-worth, owner))
    rows, owner = rows[order], owner[order]
    rank = np.arange(len(owner)) - np.searchsorted(owner, owner)
    best = rank < PLACES
    places = np.zeros((entities, PLACES, 4))
    places[owner[best], rank[best]] = rows[best]
    return places


def write_down(memory: Memory, scene: Scene, chosen: np.ndarray, direction: np.ndarray,
               moves: np.ndarray, gives_birth: np.ndarray) -> Memory:
    """Note what was just decided: the entity's step, its action and the births to expect."""
    leaders = scene.leaders
    parents = np.flatnonzero(gives_birth)
    toward = direction[parents]
    tiles = scene.tile[parents] + OFFSETS[toward, 1] * scene.width + OFFSETS[toward, 0]
    return replace(memory, last_action=chosen[leaders],
                   heading=np.where(moves[leaders], direction[leaders], memory.heading),
                   births=np.stack([tiles, parents, toward], axis=1))
