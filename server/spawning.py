"""Where a new species lands (server.properties spawn-mode and friends).

near    about ``distance`` tiles from the nearest other species, so species meet,
        on ground about as fertile as everyone else gets
spread  as far as possible from every other species (the original behaviour)
random  anywhere on the map
point   within ``radius`` tiles of a fixed spawn point, away from the crowd there

Only the centre of the starting cluster is chosen here; WorldState.spawn_player
scatters the cells around it on free ground.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

CANDIDATES = 96          # random centres considered per spawn
NEAR_CANDIDATES = 512    # near needs several at the right distance to choose the ground from
DISTANCE_SLACK = 4       # near: tiles off the requested distance that are as good as exact
FERTILE_SHARE = 0.7      # near: starts have more food around them than this share of the map
MAX_SAMPLED_CELLS = 2048  # bounded work in crowded late-game worlds
CLUSTER_MARGIN = 8       # cells land up to this far from the centre


@dataclass(frozen=True)
class SpawnRules:
    mode: str = "spread"
    distance: int = 20
    point: tuple[int, int] | None = None   # None: the map centre
    radius: int = 24

    @classmethod
    def from_config(cls, config: dict | None) -> "SpawnRules":
        if not config:
            return cls()
        point = config.get("point")
        return cls(mode=config.get("mode", "spread"), distance=int(config.get("distance", 20)),
                   point=tuple(point) if point is not None else None, radius=int(config.get("radius", 24)))


def _others(owner: np.ndarray, player_id: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    ys, xs = np.where((owner != 0) & (owner != player_id))
    if len(xs) > MAX_SAMPLED_CELLS:
        selection = rng.choice(len(xs), MAX_SAMPLED_CELLS, replace=False)
        xs, ys = xs[selection], ys[selection]
    return xs, ys


def _nearest(cx: np.ndarray, cy: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Distance from each candidate to the nearest other cell."""
    squared = (cx[:, None] - xs[None, :]) ** 2 + (cy[:, None] - ys[None, :]) ** 2
    return np.sqrt(np.min(squared, axis=1))


def _food_around(food: np.ndarray, cx: np.ndarray, cy: np.ndarray) -> np.ndarray:
    """Share of tiles with food where a cluster around each candidate would land."""
    height, width = food.shape
    total = np.zeros((height + 1, width + 1))
    total[1:, 1:] = np.cumsum(np.cumsum(food > 0, axis=0), axis=1)
    x0, x1 = np.maximum(cx - CLUSTER_MARGIN, 0), np.minimum(cx + CLUSTER_MARGIN + 1, width)
    y0, y1 = np.maximum(cy - CLUSTER_MARGIN, 0), np.minimum(cy + CLUSTER_MARGIN + 1, height)
    inside = total[y1, x1] - total[y0, x1] - total[y1, x0] + total[y0, x0]
    return inside / ((x1 - x0) * (y1 - y0))


def _candidates(width: int, height: int, rules: SpawnRules, rng: np.random.Generator):
    margin_x = min(CLUSTER_MARGIN, max(0, (width - 1) // 2))
    margin_y = min(CLUSTER_MARGIN, max(0, (height - 1) // 2))
    if rules.mode != "point":
        count = NEAR_CANDIDATES if rules.mode == "near" else CANDIDATES
        return (rng.integers(margin_x, width - margin_x, size=count),
                rng.integers(margin_y, height - margin_y, size=count))
    px, py = rules.point if rules.point is not None else (width // 2, height // 2)
    angle = rng.uniform(0, 2 * np.pi, size=CANDIDATES)
    reach = rules.radius * np.sqrt(rng.uniform(0, 1, size=CANDIDATES))   # uniform over the disc
    cx = np.clip(np.rint(px + reach * np.cos(angle)).astype(int), 0, width - 1)
    cy = np.clip(np.rint(py + reach * np.sin(angle)).astype(int), 0, height - 1)
    return cx, cy


def choose_center(owner: np.ndarray, player_id: int, rules: SpawnRules,
                  rng: np.random.Generator, food: np.ndarray | None = None) -> tuple[int, int]:
    """Centre of the new species' starting cluster on an (h, w) owner grid.

    With the ``food`` grid, near mode gives every species similar ground: the
    place should matter less than the design."""
    height, width = owner.shape
    cx, cy = _candidates(width, height, rules, rng)
    xs, ys = _others(owner, player_id, rng)
    if rules.mode == "near":
        # Never inside another species' cluster, otherwise as close to the
        # requested distance as the candidates allow.
        error = np.zeros(len(cx))
        if len(xs):
            nearest = _nearest(cx, cy, xs, ys)
            error = np.abs(nearest - rules.distance) + np.where(nearest < 2 * CLUSTER_MARGIN, 10_000, 0)
        if food is None:
            best = int(np.argmin(error))
        else:
            around = _food_around(food, cx, cy)
            unlike = np.abs(around - np.quantile(around, FERTILE_SHARE))
            best = int(np.lexsort((unlike, np.maximum(error, DISTANCE_SLACK)))[0])
    elif rules.mode == "random" or not len(xs):
        best = 0
    else:                                   # spread, or the least crowded spot near the point
        best = int(np.argmax(_nearest(cx, cy, xs, ys)))
    return int(cx[best]), int(cy[best])
