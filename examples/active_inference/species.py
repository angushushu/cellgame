"""The species: one shared model of the world, and one belief per entity.

Each tick every entity
1. updates its belief about its habitat from what its cells saw happen (Bayes' rule);
2. works out the expected free energy G of every possible action:
   G = -(expected log probability of preferred outcomes) - (expected information about the habitat);
3. draws an action from softmax(-precision * G).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from celltide.examples.rl_species.memory import NO_ACTION, Memory, blank, find, recall, take_in, write_down
from celltide.examples.rl_species.options import MOVES, Choice, survey, threatened, to_rows
from celltide.examples.rl_species.scene import Scene

from .model import CONTEXTS, HABITAT_NAMES, HABITATS, Model, contexts_of, states_of

PRECISION = 3.0          # how strictly the action with the lowest G is taken
CURIOSITY = 1.0          # weight of the information term; 1 is the theory, 0 switches it off
UNUSED = (Choice.GROW, Choice.SHARE)     # the model describes single cells, so none are connected


@dataclass(frozen=True)
class Decision:
    """One tick's actions, with what the trainer counts. All arrays have a row per cell."""
    rows: list[list[int]]
    x: np.ndarray
    y: np.ndarray
    state: np.ndarray
    context: np.ndarray
    allowed: np.ndarray
    chosen: np.ndarray
    free_energy: np.ndarray  # (n, actions); infinite where not allowed
    origin: np.ndarray       # the row it, or its parent, had in the previous decision; -1: none
    survived: np.ndarray     # it was there itself in the previous decision


class AIFSpecies:
    """Holds the beliefs and memories between ticks; the model never changes during play."""

    def __init__(self, model: Model, seed: int | None = None, curiosity: float = CURIOSITY,
                 precision: float = PRECISION, infers: bool = True) -> None:
        self.model = model
        self.memory: Memory = blank()
        self._curiosity, self._precision = curiosity, precision
        self._infers = infers            # False: every tick only the first guess, to measure what inference is worth
        self._rng = np.random.default_rng(seed)
        self._belief = np.empty((0, HABITATS))
        self._state = self._chosen = self._sizes = self._energies = np.empty(0, dtype=np.int64)

    def decide(self, scene: Scene, forced: Choice | None = None) -> Decision:
        """Choose for every cell; ``forced`` makes all cells that may do so take one choice."""
        before = still_valid(self.memory, scene)
        memory, origin = recall(before, scene)
        survived = find(before.cell_ids, scene.cell_id) >= 0
        state = states_of(scene)
        belief = self._infer(before, scene, state, origin, survived)
        memory = take_in(memory, scene, threatened(scene))
        context = contexts_of(scene, memory)
        options = survey(scene, memory, self._rng)
        allowed = options.allowed.copy()
        allowed[:, UNUSED] = False
        free_energy = np.where(allowed, self._expected_free_energy(state, context, belief[scene.entity]), np.inf)
        if forced is None:
            score = -self._precision * np.where(allowed, free_energy, 0) + self._rng.gumbel(size=allowed.shape)
            chosen = np.where(allowed, score, -np.inf).argmax(axis=1)      # a sample from softmax(-precision * G)
        else:
            chosen = np.where(allowed[:, forced], forced, Choice.WAIT)
        self.memory = write_down(memory, scene, chosen, options.direction[np.arange(len(chosen)), chosen],
                                 np.isin(chosen, MOVES), chosen == Choice.BUD)
        self._belief, self._state, self._chosen = belief, state, chosen
        self._sizes, self._energies = scene.sizes, scene.per_entity(scene.energy).astype(np.int64)
        return Decision(to_rows(scene, options, chosen), scene.x, scene.y, state, context, allowed, chosen, free_energy,
                        origin, survived)

    def _expected_free_energy(self, state: np.ndarray, context: np.ndarray, belief: np.ndarray) -> np.ndarray:
        """(n, actions) from each cell's state in its context and its entity's belief."""
        pragmatic = np.einsum("nh,nha->na", belief, self.model.value[state * CONTEXTS + context])
        return -pragmatic - self._curiosity * self.model.information(state, belief)

    def _infer(self, before: Memory, scene: Scene, state: np.ndarray, origin: np.ndarray,
               survived: np.ndarray) -> np.ndarray:
        """(E, H) every entity's belief after this tick's observation."""
        entities = len(scene.entity_ids)
        guess = np.log(self.model.first_belief[state])
        if not self._infers:
            return normalised(average(guess, scene.entity, entities))
        row = previous_rows(before, scene, origin)
        known = row >= 0
        prior = np.vstack([self._belief, np.full(HABITATS, 1 / HABITATS)])[row]
        # Each cell that was there last tick is evidence: P(its state now, habitat now | what it was and did).
        cell = np.flatnonzero(survived)
        old = origin[cell]
        change = self.model.follow[self._state[old], :, self._chosen[old], state[cell]]      # (m, H before, H now)
        now = np.einsum("nh,nhg->ng", prior[scene.entity[cell]], change)
        evidence = average(np.log(now), scene.entity[cell], entities)
        watched = np.bincount(scene.entity[cell], minlength=entities) > 0
        belief = np.where((known & watched)[:, None], normalised(evidence), prior)
        return np.where(known[:, None], belief, normalised(average(guess, scene.entity, entities)))

    def describe(self) -> dict[str, Any]:
        """Every entity's belief and memory as plain values, for people to read."""
        memory = self.memory
        return {"world_run": memory.world_run, "tick": memory.tick, "entities": [{
            "id": int(memory.ids[e]), "cells": int(self._sizes[e]), "energy": int(self._energies[e]),
            "age": int(memory.tick - memory.born[e]),
            "belief": {name: round(float(p), 3) for name, p in zip(HABITAT_NAMES, self._belief[e])},
            "last_action": None if memory.last_action[e] == NO_ACTION else Choice(int(memory.last_action[e])).name.lower(),
            "remembered_food": [[int(x), int(y), round(float(food), 1), int(seen)]
                                for x, y, food, seen in memory.places[e] if food > 0],
        } for e in range(len(memory.ids))]}


def previous_rows(before: Memory, scene: Scene, origin: np.ndarray) -> np.ndarray:
    """(E,) each entity's own row last tick, or its parent's for a new entity; -1 without a past."""
    same = find(before.ids, scene.entity_ids)
    return np.where(same >= 0, same, np.append(before.cell_entity, -1)[origin[scene.leaders]])


def still_valid(memory: Memory, scene: Scene) -> Memory:
    """The memory, or a blank one if this scene is from another world or an earlier time."""
    return memory if memory.world_run == scene.world_run and memory.tick <= scene.tick else blank()


def average(values: np.ndarray, group: np.ndarray, groups: int) -> np.ndarray:
    """(groups, columns) means of rows; neighbouring cells see much the same, so evidence is not added up."""
    sums = np.stack([np.bincount(group, weights=column, minlength=groups) for column in values.T], axis=1)
    return sums / np.maximum(np.bincount(group, minlength=groups), 1)[:, None]


def normalised(log_weights: np.ndarray) -> np.ndarray:
    weights = np.exp(log_weights - log_weights.max(axis=1, keepdims=True, initial=-np.inf, where=np.isfinite(log_weights)))
    return weights / weights.sum(axis=1, keepdims=True)
