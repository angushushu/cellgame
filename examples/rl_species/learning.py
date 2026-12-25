"""PPO in NumPy, with returns that follow a cell's descendants.

A cell's reward is one point for every tick it is alive, and a cell that gives
birth also earns what its offspring will earn. So the value of a cell is the
discounted size of its future family, which is what the game's scoreboard counts.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .network import Weights, log_softmax

CLIP = 0.2
VALUE_WEIGHT = 0.5
ENTROPY_WEIGHT = 0.005


@dataclass(frozen=True)
class Batch:
    features: np.ndarray
    allowed: np.ndarray
    chosen: np.ndarray
    log_probability: np.ndarray    # of the choice, when it was made
    advantage: np.ndarray
    target: np.ndarray             # what the value network should have said

    def pick(self, rows: np.ndarray) -> Batch:
        return Batch(*(getattr(self, name)[rows] for name in self.__dataclass_fields__))

    @staticmethod
    def join(batches: list[Batch]) -> Batch:
        return Batch(*(np.concatenate([getattr(batch, name) for batch in batches]) for name in Batch.__dataclass_fields__))


def lineage_advantages(values: list[np.ndarray], origins: list[np.ndarray], gamma: float, lam: float,
                       earned: list[np.ndarray] | None = None) -> list[np.ndarray]:
    """Generalised advantage estimates on a family tree.

    ``origins[t]`` gives, for every cell at tick t, the row at t-1 of itself or
    of its parent (-1: neither). The last tick only supplies values.
    ``earned[t]`` is what each cell is worth for being there at tick t; 1 by default.
    """
    alive = 1 - gamma            # so that a cell that lives on alone forever is worth 1
    result: list[np.ndarray] = []
    later = np.zeros_like(values[-1])
    for t in range(len(values) - 2, -1, -1):
        origin = origins[t + 1]
        known = origin >= 0
        worth = alive * (1 if earned is None else earned[t + 1]) + gamma * values[t + 1] + gamma * lam * later
        later = np.bincount(origin[known], weights=worth[known], minlength=len(values[t])) - values[t]
        result.append(later)
    return result[::-1]


def loss_and_gradients(weights: Weights, batch: Batch) -> tuple[float, Weights]:
    n, every = len(batch.chosen), np.arange(len(batch.chosen))
    policy = np.tanh(batch.features @ weights["policy_in"] + weights["policy_bias"])
    logp = log_softmax(policy @ weights["policy_out"] + weights["policy_prior"], batch.allowed)
    p = np.exp(logp)
    ratio = np.exp(logp[every, batch.chosen] - batch.log_probability)
    free, clipped = ratio * batch.advantage, np.clip(ratio, 1 - CLIP, 1 + CLIP) * batch.advantage
    plogp = np.where(batch.allowed, p * logp, 0)
    entropy = -plogp.sum(axis=1)
    critic = np.tanh(batch.features @ weights["value_in"] + weights["value_bias"])
    miss = (critic @ weights["value_out"] + weights["value_prior"])[:, 0] - batch.target
    loss = float(np.mean(-np.minimum(free, clipped) - ENTROPY_WEIGHT * entropy + VALUE_WEIGHT * miss ** 2))

    # d loss / d score; a clipped ratio no longer pulls.
    pull = np.where(free <= clipped, -free, 0)[:, None]
    chosen = np.zeros_like(p)
    chosen[every, batch.chosen] = 1
    scores = (pull * (chosen - p) + ENTROPY_WEIGHT * (plogp + p * entropy[:, None])) / n
    values = (2 * VALUE_WEIGHT * miss / n)[:, None]
    into_policy = scores @ weights["policy_out"].T * (1 - policy ** 2)
    into_value = values @ weights["value_out"].T * (1 - critic ** 2)
    return loss, {
        "policy_in": batch.features.T @ into_policy, "policy_bias": into_policy.sum(axis=0),
        "policy_out": policy.T @ scores, "policy_prior": scores.sum(axis=0),
        "value_in": batch.features.T @ into_value, "value_bias": into_value.sum(axis=0),
        "value_out": critic.T @ values, "value_prior": values.sum(axis=0)}


@dataclass(frozen=True)
class Adam:
    """The optimiser's running averages; ``step`` returns new weights and a new Adam."""
    first: Weights
    second: Weights
    count: int = 0

    @staticmethod
    def start(weights: Weights) -> Adam:
        zeros = {name: np.zeros_like(value) for name, value in weights.items()}
        return Adam(zeros, zeros)

    def step(self, weights: Weights, gradients: Weights, rate: float, max_norm: float = 0.5) -> tuple[Weights, Adam]:
        norm = float(np.sqrt(sum(float((g ** 2).sum()) for g in gradients.values())))
        shrink, count = min(1.0, max_norm / (norm + 1e-8)), self.count + 1
        first = {k: 0.9 * self.first[k] + 0.1 * shrink * g for k, g in gradients.items()}
        second = {k: 0.999 * self.second[k] + 0.001 * (shrink * g) ** 2 for k, g in gradients.items()}
        moved = {k: (w - rate * (first[k] / (1 - 0.9 ** count)) / (np.sqrt(second[k] / (1 - 0.999 ** count)) + 1e-8)
                     ).astype(w.dtype) for k, w in weights.items()}
        return moved, Adam(first, second, count)


def improve(weights: Weights, optimiser: Adam, batch: Batch, rng: np.random.Generator, *, rate: float,
            epochs: int = 3, size: int = 4096) -> tuple[Weights, Adam]:
    """A few passes of minibatch PPO over one batch of games."""
    spread = batch.advantage.std() + 1e-8
    centred = Batch(**{**batch.__dict__, "advantage": ((batch.advantage - batch.advantage.mean()) / spread).astype(np.float32)})
    for _ in range(epochs):
        order = rng.permutation(len(batch.chosen))
        for start in range(0, len(order) - size + 1, size) or (0,):
            _, gradients = loss_and_gradients(weights, centred.pick(order[start:start + size]))
            weights, optimiser = optimiser.step(weights, gradients, rate)
    return weights, optimiser
