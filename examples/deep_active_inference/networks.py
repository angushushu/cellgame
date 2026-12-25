"""Two small networks in plain NumPy.

belief       what a cell sees and its entity's belief so far -> a better belief about the habitat
free_energy  what a cell sees and its entity's belief -> the expected free energy of every action
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from celltide.examples.active_inference.model import HABITATS
from celltide.examples.rl_species.network import Weights
from celltide.examples.rl_species.options import CHOICES, FEATURE_NAMES

NETWORKS_FILE = Path(__file__).with_name("networks.npz")
HIDDEN, BELIEF_HIDDEN = 64, 32
BELIEF_INPUTS = len(FEATURE_NAMES) + HABITATS        # and the log of the belief so far
ENERGY_INPUTS = len(FEATURE_NAMES) + HABITATS + 1    # the belief and how uncertain it is
SMALLEST_BELIEF = 0.01                               # so that a belief can always recover


@dataclass(frozen=True)
class Networks:
    belief: Weights
    free_energy: Weights     # names as in rl_species.learning, which trains them
    plain: bool = False      # without beliefs, information and wishes: ordinary RL, for comparison


def shapes() -> dict[str, dict[str, tuple[int, ...]]]:
    actions = len(CHOICES)
    return {"belief": {"in": (BELIEF_INPUTS, BELIEF_HIDDEN), "bias": (BELIEF_HIDDEN,), "out": (BELIEF_HIDDEN, HABITATS),
                       "prior": (HABITATS,)},
            "free_energy": {"policy_in": (ENERGY_INPUTS, HIDDEN), "policy_bias": (HIDDEN,), "policy_out": (HIDDEN, actions),
                            "policy_prior": (actions,), "value_in": (ENERGY_INPUTS, HIDDEN), "value_bias": (HIDDEN,),
                            "value_out": (HIDDEN, 1), "value_prior": (1,)}}


def fresh(rng: np.random.Generator, plain: bool = False) -> Networks:
    def draw(name: str, shape: tuple[int, ...]) -> np.ndarray:
        scale = 0.0 if len(shape) == 1 else 0.01 if name in ("out", "policy_out") else shape[0] ** -0.5
        return (rng.normal(size=shape) * scale).astype(np.float32)
    return Networks(**{part: {name: draw(name, shape) for name, shape in sizes.items()} for part, sizes in shapes().items()},
                    plain=plain)


def evidence(weights: Weights, inputs: np.ndarray) -> np.ndarray:
    """(n, H) how much each cell's view speaks for each habitat, as a change of log probability."""
    return np.tanh(inputs @ weights["in"] + weights["bias"]) @ weights["out"] + weights["prior"]


def _log_normalised(scores: np.ndarray) -> np.ndarray:
    scores = scores - scores.max(axis=1, keepdims=True, initial=-np.inf)
    return scores - np.log(np.exp(scores).sum(axis=1, keepdims=True))


def log_belief(weights: Weights, inputs: np.ndarray, prior: np.ndarray) -> np.ndarray:
    return _log_normalised(np.log(prior) + evidence(weights, inputs))


def belief_loss(weights: Weights, inputs: np.ndarray, prior: np.ndarray, truth: np.ndarray) -> tuple[float, Weights]:
    """Surprise about the true habitat, and its gradients."""
    n, every = len(truth), np.arange(len(truth))
    hidden = np.tanh(inputs @ weights["in"] + weights["bias"])
    logp = _log_normalised(np.log(prior) + hidden @ weights["out"] + weights["prior"])
    miss = np.exp(logp)
    miss[every, truth] -= 1
    miss /= n
    back = miss @ weights["out"].T * (1 - hidden ** 2)
    return float(-logp[every, truth].mean()), {
        "in": inputs.T @ back, "bias": back.sum(axis=0), "out": hidden.T @ miss, "prior": miss.sum(axis=0)}


def _names() -> np.ndarray:
    return np.array([*FEATURE_NAMES, *(choice.name for choice in CHOICES)])


def save(path: Path, networks: Networks) -> None:
    np.savez_compressed(path, inputs=_names(), plain=np.array(networks.plain),
                        **{f"{part}.{name}": value for part in shapes() for name, value in getattr(networks, part).items()})


def load(path: Path) -> Networks:
    """Raises ValueError for a file trained for other inputs, or damaged."""
    with np.load(path, allow_pickle=False) as data:
        if data["inputs"].tolist() != _names().tolist():
            raise ValueError(f"{path} was trained for other inputs or actions; run the training again")
        parts = {}
        for part, sizes in shapes().items():
            parts[part] = {}
            for name, shape in sizes.items():
                key = f"{part}.{name}"
                if key not in data or data[key].shape != shape or not np.isfinite(data[key]).all():
                    raise ValueError(f"{path} holds unusable weights: {key}")
                parts[part][name] = data[key]
        return Networks(**parts, plain=bool(data["plain"]))
