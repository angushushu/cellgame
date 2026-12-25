"""The species: shared networks, and one belief and memory per entity.

Each tick every entity
1. updates its belief about its habitat with the belief network;
2. gets the expected free energy G of every action from the other network. G sums, over the
   ticks to come and all descendants, -(ln P(outcome) + information gained), see ``wish``;
3. draws an action from softmax(-precision * G).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from celltide.examples.active_inference.model import ENERGY_EDGES, HABITAT_NAMES, HABITATS, PREFERENCES
from celltide.examples.active_inference.species import average, normalised, previous_rows, still_valid
from celltide.examples.rl_species.learning import ENTROPY_WEIGHT
from celltide.examples.rl_species.memory import NO_ACTION, Memory, blank, recall, take_in, write_down
from celltide.examples.rl_species.network import forward
from celltide.examples.rl_species.options import MOVES, Choice, survey, threatened, to_rows
from celltide.examples.rl_species.scene import Scene

from .networks import SMALLEST_BELIEF, Networks, evidence

# Training rewards random choice with ENTROPY_WEIGHT per nat, and exactly then softmax(-G / ENTROPY_WEIGHT)
# is the best policy. So this is the precision at which the network's scores are free energies.
PRECISION = 1 / ENTROPY_WEIGHT
CURIOSITY = 1.0          # 1 is the theory: a nat learned is worth a nat of preference


def wish(energy: np.ndarray, information: np.ndarray, curiosity: float) -> np.ndarray:
    """What a tick in this condition is worth: ln P(condition) + information, against ln P(dead).

    In units of -ln P(dead), so that a comfortable cell is worth almost 1 and a dead one 0."""
    comfort = np.asarray(PREFERENCES.energy)[np.digitize(energy, ENERGY_EDGES)]
    return 1 - (comfort + curiosity * information) / PREFERENCES.dead


@dataclass(frozen=True)
class Decision:
    """One tick's actions, with what training needs. All arrays have a row per cell."""
    rows: list[list[int]]
    x: np.ndarray
    y: np.ndarray
    belief_inputs: np.ndarray
    prior: np.ndarray        # its entity's belief before this tick's observation
    features: np.ndarray     # what the free-energy network saw
    allowed: np.ndarray
    chosen: np.ndarray
    log_probability: np.ndarray
    value: np.ndarray        # minus the free energy expected from here on
    free_energy: np.ndarray  # (n, actions); infinite where not allowed
    earned: np.ndarray       # the wish fulfilled by being here now
    origin: np.ndarray       # its row, or its parent's, in the previous decision


class DeepSpecies:
    """Holds the beliefs and memories between ticks; the networks never change during play."""

    def __init__(self, networks: Networks, seed: int | None = None, believes: bool = True) -> None:
        self.networks = networks
        self.memory: Memory = blank()
        self.precision = PRECISION
        self._believes = believes and not networks.plain     # False: always unsure, to measure what beliefs are worth
        self._rng = np.random.default_rng(seed)
        self._belief = np.empty((0, HABITATS))
        self._sizes = self._energies = np.empty(0, dtype=np.int64)

    def held_belief(self, scene: Scene) -> np.ndarray:
        """(E, H) what every entity believes before it looks: its last belief, or its parent's."""
        before = still_valid(self.memory, scene)
        _, origin = recall(before, scene)
        return np.vstack([self._belief, np.full(HABITATS, 1 / HABITATS)])[previous_rows(before, scene, origin)]

    def decide(self, scene: Scene, forced: Choice | None = None) -> Decision:
        """Choose for every cell; ``forced`` makes all cells that may do so take one choice."""
        memory, origin = recall(still_valid(self.memory, scene), scene)
        held = self.held_belief(scene)
        memory = take_in(memory, scene, threatened(scene))
        options = survey(scene, memory, self._rng)
        prior = held[scene.entity]
        belief_inputs = np.concatenate([options.features, np.log(prior)], axis=1, dtype=np.float32)
        belief = self._look(held, average(evidence(self.networks.belief, belief_inputs), scene.entity, len(held)))
        information = (belief * np.log(belief / held)).sum(axis=1) / scene.sizes
        features = _with_belief(options.features, belief[scene.entity])
        logp, value = forward(self.networks.free_energy, features, options.allowed)
        if forced is None:
            chosen = (logp + self._rng.gumbel(size=logp.shape)).argmax(axis=1)
        else:
            chosen = np.where(options.allowed[:, forced], forced, Choice.WAIT)
        every = np.arange(len(chosen))
        self.memory = write_down(memory, scene, chosen, options.direction[every, chosen], np.isin(chosen, MOVES),
                                 np.isin(chosen, (Choice.BUD, Choice.GROW)))
        self._belief = belief
        self._sizes, self._energies = scene.sizes, scene.per_entity(scene.energy).astype(np.int64)
        earned = np.ones(len(chosen)) if self.networks.plain else wish(scene.energy, information[scene.entity], CURIOSITY)
        return Decision(to_rows(scene, options, chosen), scene.x, scene.y, belief_inputs, prior, features,
                        options.allowed, chosen, logp[every, chosen], value,
                        _free_energy(logp, value, options.allowed), earned, origin)

    def _look(self, held: np.ndarray, seen: np.ndarray) -> np.ndarray:
        if not self._believes or not len(held):
            return held
        belief = np.maximum(normalised(np.log(held) + seen), SMALLEST_BELIEF)
        return belief / belief.sum(axis=1, keepdims=True)

    def describe(self) -> dict[str, Any]:
        """Every entity's belief and memory as plain values, for people to read."""
        memory = self.memory
        return {"world_run": memory.world_run, "tick": memory.tick, "entities": [{
            "id": int(memory.ids[e]), "cells": int(self._sizes[e]), "energy": int(self._energies[e]),
            "age": int(memory.tick - memory.born[e]),
            "belief": {name: round(float(p), 3) for name, p in zip(HABITAT_NAMES, self._belief[e])},
            "last_action": None if memory.last_action[e] == NO_ACTION else Choice(int(memory.last_action[e])).name.lower(),
        } for e in range(len(memory.ids))]}


def _with_belief(features: np.ndarray, belief: np.ndarray) -> np.ndarray:
    uncertainty = -(belief * np.log(belief)).sum(axis=1, keepdims=True)
    return np.concatenate([features, belief, uncertainty], axis=1, dtype=np.float32)


def _free_energy(logp: np.ndarray, value: np.ndarray, allowed: np.ndarray) -> np.ndarray:
    """(n, actions) G, from ln softmax(-precision * G) and minus its average under the policy."""
    known = np.where(allowed, logp, 0)
    average_logp = (np.where(allowed, np.exp(known), 0) * known).sum(axis=1, keepdims=True)
    return np.where(allowed, -value[:, None] - (known - average_logp) / PRECISION, np.inf)
