"""The policy and value networks: one hidden layer each, in plain NumPy."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .options import CHOICES, FEATURE_NAMES

Weights = dict[str, np.ndarray]
WEIGHTS_FILE = Path(__file__).with_name("weights.npz")
HIDDEN = 64
FORBIDDEN = -1e9      # the score of a masked choice


def shapes(hidden: int = HIDDEN) -> dict[str, tuple[int, ...]]:
    inputs, outputs = len(FEATURE_NAMES), len(CHOICES)
    return {"policy_in": (inputs, hidden), "policy_bias": (hidden,), "policy_out": (hidden, outputs), "policy_prior": (outputs,),
            "value_in": (inputs, hidden), "value_bias": (hidden,), "value_out": (hidden, 1), "value_prior": (1,)}


def random_weights(rng: np.random.Generator, hidden: int = HIDDEN) -> Weights:
    scale = {"policy_in": len(FEATURE_NAMES) ** -0.5, "value_in": len(FEATURE_NAMES) ** -0.5,
             "policy_out": 0.01, "value_out": hidden ** -0.5}
    return {name: (rng.normal(size=shape) * scale.get(name, 0)).astype(np.float32) for name, shape in shapes(hidden).items()}


def log_softmax(scores: np.ndarray, allowed: np.ndarray) -> np.ndarray:
    scores = np.where(allowed, scores, FORBIDDEN)
    scores = scores - scores.max(axis=1, keepdims=True)
    return scores - np.log(np.exp(scores).sum(axis=1, keepdims=True))


def forward(weights: Weights, features: np.ndarray, allowed: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(n, choices) log-probabilities and (n,) values."""
    policy = np.tanh(features @ weights["policy_in"] + weights["policy_bias"])
    value = np.tanh(features @ weights["value_in"] + weights["value_bias"])
    return (log_softmax(policy @ weights["policy_out"] + weights["policy_prior"], allowed) if len(features)
            else np.empty((0, len(CHOICES)), dtype=np.float32),
            (value @ weights["value_out"] + weights["value_prior"])[:, 0])


def save(path: Path, weights: Weights) -> None:
    np.savez_compressed(path, features=np.array(FEATURE_NAMES), choices=np.array([choice.name for choice in CHOICES]), **weights)


def load(path: Path) -> Weights:
    """Weights that were trained for exactly this code's inputs and choices."""
    with np.load(path, allow_pickle=False) as data:
        if tuple(data["features"]) != FEATURE_NAMES or tuple(data["choices"]) != tuple(choice.name for choice in CHOICES):
            raise ValueError(f"{path} was trained for other inputs or choices; run the training again")
        weights = {name: data[name] for name in shapes()}
    for name, shape in shapes(weights["policy_bias"].shape[0]).items():
        if weights[name].shape != shape or not np.isfinite(weights[name]).all():
            raise ValueError(f"{path} holds unusable weights: {name}")
    return weights
