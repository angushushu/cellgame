"""The generative model: how a cell's situation and its habitat change with what it does.

A cell sees its state (``states_of``) and knows its context: its company, the
season, and what its entity remembers (``contexts_of``). It never sees its
habitat, how much food lies within RADIUS tiles, and has to infer it.

What follows what is counted in offline games, where the true habitat can be
looked up. Beliefs use P(next state, next habitat | state, habitat, action);
the plan is made ahead on the finer states with their contexts. Nothing in it
is a reward: what the species wants stands in PREFERENCES, as log probabilities.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np

from celltide.examples.rl_species.options import CHOICES, Choice, threatened
from celltide.examples.rl_species.memory import TRACES, Memory
from celltide.examples.rl_species.scene import CENTRE, Scene, is_empty, is_mine

MODEL_FILE = Path(__file__).with_name("model.npz")

ENERGY_EDGES = (3, 6, 10, 15, 25)       # up to 2, up to 5, ... ; 10 is enough to give birth
FOOD_EDGES = (1, 5)                     # none, some, plenty
ROOM = 3                                # free neighbouring tiles that count as room to grow
_SHAPE = (len(ENERGY_EDGES) + 1, 3, 3, 2, 2)     # energy, food here, food beside, threatened, room
STATES = int(np.prod(_SHAPE))
ACTIONS = len(CHOICES)

CROWD_EDGES = (2, 5)                    # own cells of other entities around it: few, several, crowded
FED_EDGES = (0.05, 0.2)                 # the memory's trace of recent meals: none, some, well fed
_CONTEXT = (len(CROWD_EDGES) + 1, len(FED_EDGES) + 1, 2, 2)     # company, fed, way ahead open, breeding season
CONTEXTS = int(np.prod(_CONTEXT))
FINE = STATES * CONTEXTS                # number of a state in its context: state * CONTEXTS + context

HABITAT_NAMES = ("barren", "ordinary", "rich")
HABITATS = len(HABITAT_NAMES)
HABITAT_EDGES = (0.4, 0.9)              # average food per tile
RADIUS = 3

HORIZON_KEEP = 0.9                      # weight of each further tick: about 10 ticks ahead
PLANNING_STEPS = 80
BELIEF_STEPS = 10                       # beliefs are rounded to tenths to look up what they could learn


@dataclass(frozen=True)
class Preferences:
    """ln P(outcome): what the species expects to happen to it. Every tick adds one per line."""
    dead: float = -8.0                  # and it stays so for all ticks to come
    energy: tuple[float, ...] = (-3.0, -1.5, -0.7, -0.3, -0.1, -0.1)
    childless: float = -6.0
    birth: float = -0.05
    offspring: float = 1.0              # weight of a child's own prospects, compared with not existing
    keep: float = HORIZON_KEEP          # weight of each further tick

PREFERENCES = Preferences()


def states_of(scene: Scene) -> np.ndarray:
    """(n,) the situation each cell sees, as one number."""
    beside = np.where(np.arange(9) != CENTRE, scene.food, 0).max(axis=1, initial=0)
    parts = (np.digitize(scene.energy, ENERGY_EDGES), np.digitize(scene.food[:, CENTRE], FOOD_EDGES),
             np.digitize(beside, FOOD_EDGES), threatened(scene).astype(np.int64),
             (is_empty(scene).sum(axis=1) >= ROOM).astype(np.int64))
    return np.ravel_multi_index(parts, _SHAPE)


def contexts_of(scene: Scene, memory: Memory) -> np.ndarray:
    """(n,) what else a cell knows: its company, the season and its entity's memory."""
    company = (is_mine(scene) & (scene.kin != scene.entity[:, None])).sum(axis=1)
    heading = memory.heading[scene.entity]
    ahead = np.take_along_axis(is_empty(scene) & (scene.block == 0), heading[:, None], axis=1)[:, 0]
    season = np.full(len(heading), bool(scene.constraints.get("reproduce_enabled", True)))
    fed = memory.traces[scene.entity, TRACES.index("fed")]
    return np.ravel_multi_index((np.digitize(company, CROWD_EDGES), np.digitize(fed, FED_EDGES),
                                 (ahead & (heading != CENTRE)).astype(np.int64), season.astype(np.int64)), _CONTEXT)


def habitat_of(food: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """(n,) the true habitat around each position. Only the simulation can know it."""
    def summed(values: np.ndarray) -> np.ndarray:
        table = np.pad(values, ((RADIUS + 1, RADIUS), (RADIUS + 1, RADIUS))).cumsum(axis=0).cumsum(axis=1)
        side = 2 * RADIUS + 1
        return table[side:, side:] - table[:-side, side:] - table[side:, :-side] + table[:-side, :-side]
    average = summed(np.maximum(food, 0).astype(np.float64)) / summed(np.ones(food.shape))
    return np.digitize(average[y, x], HABITAT_EDGES)


_ROW = (FINE, HABITATS, ACTIONS)        # what was, and what was done
_ROWS, _ENDS = int(np.prod(_ROW)), FINE * HABITATS


@dataclass(frozen=True)
class Table:
    """How often a row led to an end (fine state, habitat); only what happened is stored."""
    key: np.ndarray          # row * _ENDS + end, ascending
    number: np.ndarray

    @staticmethod
    def of(keys: np.ndarray, numbers: np.ndarray | None = None) -> Table:
        key, at = np.unique(keys, return_inverse=True)
        return Table(key, np.bincount(at, weights=numbers, minlength=len(key)).astype(np.float64))

    def split(self) -> tuple[np.ndarray, np.ndarray]:
        return np.divmod(self.key, _ENDS)


@dataclass(frozen=True)
class Counts:
    follow: Table            # what became of the cell
    children: Table          # what its newborn started as
    death: np.ndarray        # (rows,)
    allowed: np.ndarray      # (rows,) how often the action was possible there
    seen: np.ndarray         # (ends,)

    @staticmethod
    def of_game(decisions: list[Any], habitats: list[np.ndarray]) -> Counts:
        """One game: every tick's Decision with the true habitats of its cells."""
        ends = [(d.state * CONTEXTS + d.context) * HABITATS + h for d, h in zip(decisions, habitats)]
        follow, children, death = [], [], []
        for now, later, end, next_end in zip(decisions, decisions[1:], ends, ends[1:]):
            row = end * ACTIONS + now.chosen
            born = ~later.survived & (later.origin >= 0)
            for cells, keys in ((later.survived, follow), (born, children)):
                keys.append(row[later.origin[cells]] * _ENDS + next_end[cells])
            death.append(row[np.bincount(later.origin[later.survived], minlength=len(row)) == 0])
        every = np.concatenate(ends[:-1])
        allowed = np.zeros((_ENDS, ACTIONS))
        np.add.at(allowed, every, np.concatenate([d.allowed for d in decisions[:-1]]))
        return Counts(Table.of(np.concatenate(follow)), Table.of(np.concatenate(children)),
                      np.bincount(np.concatenate(death), minlength=_ROWS).astype(np.float64), allowed.ravel(),
                      np.bincount(every, minlength=_ENDS).astype(np.float64))


def total(parts: Iterable[Counts]) -> Counts:
    parts = list(parts)

    def joined(name: str) -> Table:
        tables = [getattr(part, name) for part in parts]
        return Table.of(np.concatenate([np.empty(0, np.int64), *(t.key for t in tables)]),
                        np.concatenate([np.empty(0), *(t.number for t in tables)]))
    return Counts(joined("follow"), joined("children"), sum((p.death for p in parts), np.zeros(_ROWS)),
                  sum((p.allowed for p in parts), np.zeros(_ROWS)), sum((p.seen for p in parts), np.zeros(_ENDS)))


def save(path: Path, model: Model) -> None:
    np.savez_compressed(path, layout=np.array(_layout()), follow=model.follow.astype(np.float16),
                        death=model.death.astype(np.float32), first_belief=model.first_belief.astype(np.float32),
                        value=model.value.astype(np.float16))


def load(path: Path) -> Model:
    """Raises ValueError for a file made by different code."""
    with np.load(path, allow_pickle=False) as data:
        if data["layout"].tolist() != list(_layout()):
            raise ValueError(f"{path} was counted for other states or actions; run the trainer again")
        follow = np.maximum(data["follow"].astype(np.float32), 1e-7)
        return Model(follow * ((1 - data["death"]) / follow.sum(axis=(3, 4)))[..., None, None], data["death"],
                     data["first_belief"], data["value"].astype(np.float32))


def _layout() -> tuple[float, ...]:
    return (*_SHAPE, *_CONTEXT, HABITATS, ACTIONS, *ENERGY_EDGES, *FOOD_EDGES, ROOM, *CROWD_EDGES, *FED_EDGES,
            *HABITAT_EDGES, RADIUS)


def _pooled(counts: np.ndarray) -> np.ndarray:
    """The same counts summed over all states with this energy: what to expect where little was seen."""
    grouped = counts.reshape(_SHAPE[0], -1, *counts.shape[1:])
    return np.repeat(grouped.sum(axis=1), grouped.shape[1], axis=0)


def _without_context(rows: np.ndarray) -> np.ndarray:
    """(S, H, A) sums over the contexts of a per-row column."""
    return rows.reshape(STATES, CONTEXTS, HABITATS, ACTIONS).sum(axis=1)


BACKOFF = 4.0                           # a coarser guess counts as much as this many trials


def _plan(counts: Counts, wish: Preferences) -> np.ndarray:
    """(FINE, H, A) expected ln P(outcomes) of an action and of acting well for the ticks after it.

    A row that was seldom seen leans on the same state in all contexts, and that on its energy."""
    row, end = counts.follow.split()
    mother, start = counts.children.split()
    number, born = counts.follow.number, counts.children.number
    trials = np.bincount(row, number, _ROWS) + counts.death
    births = np.minimum(np.bincount(mother, born, _ROWS), trials - counts.death)
    gone = wish.dead / (1 - wish.keep)
    fixed = (trials - counts.death) * wish.childless + births * (wish.birth - wish.childless) + counts.death * gone
    energy = np.repeat(np.asarray(wish.energy), _ENDS // len(wish.energy))
    coarse_trials = _without_context(trials)
    possible = _possible(counts)
    best = np.full(_ENDS, wish.childless / (1 - wish.keep))
    for _ in range(PLANNING_STEPS):
        sums = fixed + np.bincount(row, number * (energy + wish.keep * best)[end], _ROWS)
        sums += np.bincount(mother, born * wish.keep * wish.offspring * np.maximum(best - gone, 0)[start], _ROWS)
        coarse = _without_context(sums)
        rough = (_pooled(coarse) + gone / 2) / (_pooled(coarse_trials) + 0.5)
        coarse = (coarse + BACKOFF * rough) / (coarse_trials + BACKOFF)
        value = (sums.reshape(_ROW) + BACKOFF * np.repeat(coarse, CONTEXTS, axis=0)) / (trials.reshape(_ROW) + BACKOFF)
        best = np.minimum(_best(value, possible).ravel(), -gone)     # few counts can promise endless offspring
    return value


def _possible(counts: Counts) -> np.ndarray:
    """(FINE, H, A) how likely each action is allowed there."""
    seen = counts.seen.reshape(FINE, HABITATS, 1)
    coarse = _without_context(counts.allowed) / np.maximum(
        seen.reshape(STATES, CONTEXTS, HABITATS, 1).sum(axis=1), 1)
    possible = (counts.allowed.reshape(_ROW) + np.repeat(coarse, CONTEXTS, axis=0)) / (seen + 1)
    possible[..., Choice.WAIT] = 1
    return possible


def _best(value: np.ndarray, possible: np.ndarray) -> np.ndarray:
    """(FINE, H) the value of the best action that turns out to be possible."""
    order = np.argsort(-value, axis=2)
    chance = np.take_along_axis(possible, order, axis=2)
    untaken = np.cumprod(np.concatenate([np.ones((*chance.shape[:2], 1)), 1 - chance[..., :-1]], axis=2), axis=2)
    return (np.take_along_axis(value, order, axis=2) * chance * untaken).sum(axis=2)


@dataclass(frozen=True)
class Model:
    follow: np.ndarray       # (S, H, A, S, H) probabilities; with death they sum to 1
    death: np.ndarray        # (S, H, A)
    first_belief: np.ndarray  # (S, H) for a cell without a past
    value: np.ndarray        # (FINE, H, A) the plan

    @staticmethod
    def from_counts(counts: Counts, preferences: Preferences = PREFERENCES) -> Model:
        row, end = counts.follow.split()
        fine, rest = np.divmod(row, HABITATS * ACTIONS)
        next_fine, next_habitat = np.divmod(end, HABITATS)
        shape = (STATES, HABITATS * ACTIONS, STATES, HABITATS)
        at = np.ravel_multi_index((fine // CONTEXTS, rest, next_fine // CONTEXTS, next_habitat), shape)
        follow = np.bincount(at, counts.follow.number, int(np.prod(shape))).reshape(STATES, HABITATS, ACTIONS, STATES, HABITATS)
        death = _without_context(counts.death)
        trials = follow.sum(axis=(3, 4)) + death
        rough_trials = _pooled(trials) + 1
        rough = (_pooled(follow) + 0.5 / (STATES * HABITATS)) / rough_trials[..., None, None]
        n = trials + BACKOFF
        seen = counts.seen.reshape(STATES, CONTEXTS, HABITATS).sum(axis=1) + 1
        return Model(((follow + BACKOFF * rough) / n[..., None, None]).astype(np.float32),
                     (death + BACKOFF * (_pooled(death) + 0.5) / rough_trials) / n,
                     seen / seen.sum(axis=1, keepdims=True), _plan(counts, preferences))

    @cached_property
    def _gains(self) -> np.ndarray:
        return np.full((STATES, (BELIEF_STEPS + 1) ** 2, ACTIONS), np.nan, dtype=np.float32)

    def information(self, state: np.ndarray, belief: np.ndarray) -> np.ndarray:
        """(n, A) nats the next tick is expected to tell about the habitat, given (n, H) beliefs."""
        rough = np.rint(belief[:, :2] * BELIEF_STEPS).astype(np.int64)
        rough[:, 1] = np.minimum(rough[:, 1], BELIEF_STEPS - rough[:, 0])
        code = rough[:, 0] * (BELIEF_STEPS + 1) + rough[:, 1]
        missing = np.unique(np.stack([state, code], axis=1)[np.isnan(self._gains[state, code, 0])], axis=0)
        if len(missing):                # worked out once per situation and kept
            s, c = missing.T
            first, second = np.divmod(c, BELIEF_STEPS + 1)
            q = np.stack([first, second, BELIEF_STEPS - first - second], axis=1) / BELIEF_STEPS
            self._gains[s, c] = _mutual_information(np.einsum("nh,nhasg->nasg", q, self.follow[s]))
        return self._gains[state, code]


def _mutual_information(joint: np.ndarray) -> np.ndarray:
    """Between the last two axes, which need not sum to 1."""
    joint = joint / joint.sum(axis=(2, 3), keepdims=True)

    def entropy(p: np.ndarray) -> np.ndarray:
        return -(p * np.log(np.maximum(p, 1e-30))).reshape(*p.shape[:2], -1).sum(axis=2)
    return np.maximum(entropy(joint.sum(axis=3)) + entropy(joint.sum(axis=2)) - entropy(joint), 0)
