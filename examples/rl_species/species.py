"""The species: shared weights that decide, and one memory per entity."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .memory import NO_ACTION, TRACES, Memory, blank, recall, take_in, write_down
from .network import Weights, forward
from .options import MOVES, Choice, survey, threatened, to_rows
from .scene import CENTRE, OFFSETS, Scene


@dataclass(frozen=True)
class Decision:
    """One tick's actions, with what training needs to learn from them."""
    rows: list[list[int]]
    features: np.ndarray
    allowed: np.ndarray
    chosen: np.ndarray
    log_probability: np.ndarray
    value: np.ndarray
    origin: np.ndarray       # each cell's row in the previous decision, or its parent's


class RLSpecies:
    """Holds the memories between ticks; everything else is recomputed every tick."""

    def __init__(self, weights: Weights, seed: int | None = None, remembers: bool = True) -> None:
        self.weights = weights
        self.memory: Memory = blank()
        self.remembers = remembers       # False: start every tick blank, to measure what memory is worth
        self._rng = np.random.default_rng(seed)
        self._sizes = self._energies = np.empty(0, dtype=np.int64)

    def decide(self, scene: Scene, forced: Choice | None = None) -> Decision:
        """Choose for every cell; ``forced`` makes all cells that may do so take one choice."""
        memory, origin = recall(self.memory, scene)
        if not self.remembers:
            memory, _ = recall(blank(scene.world_run), scene)
        memory = take_in(memory, scene, threatened(scene))
        options = survey(scene, memory, self._rng)
        log_probabilities, value = forward(self.weights, options.features, options.allowed)
        if forced is None:
            gumbel = self._rng.gumbel(size=log_probabilities.shape)
            chosen = (log_probabilities + gumbel).argmax(axis=1)     # a sample from the policy
        else:
            chosen = np.where(options.allowed[:, forced], forced, Choice.WAIT)
        every = np.arange(len(chosen))
        self.memory = write_down(memory, scene, chosen, options.direction[every, chosen], np.isin(chosen, MOVES),
                                 np.isin(chosen, (Choice.BUD, Choice.GROW)))
        self._sizes, self._energies = scene.sizes, scene.per_entity(scene.energy).astype(np.int64)
        return Decision(to_rows(scene, options, chosen), options.features, options.allowed, chosen,
                        log_probabilities[every, chosen], value, origin)

    def describe(self) -> dict[str, Any]:
        """Every entity's memory as plain values, for people to read."""
        memory = self.memory
        return {"world_run": memory.world_run, "tick": memory.tick, "entities": [{
            "id": int(memory.ids[e]), "cells": int(self._sizes[e]), "energy": int(self._energies[e]),
            "age": int(memory.tick - memory.born[e]),
            "heading": None if memory.heading[e] == CENTRE else OFFSETS[memory.heading[e]].tolist(),
            "last_action": None if memory.last_action[e] == NO_ACTION else Choice(int(memory.last_action[e])).name.lower(),
            "traces": {name: round(float(value), 3) for name, value in zip(TRACES, memory.traces[e])},
            "remembered_food": [[int(x), int(y), round(float(food), 1), int(seen)]
                                for x, y, food, seen in memory.places[e] if food > 0],
        } for e in range(len(memory.ids))]}
