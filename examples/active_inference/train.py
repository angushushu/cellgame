"""Count the world model in offline games, or measure the species.

    python -m celltide.examples.active_inference.train learn
    python -m celltide.examples.active_inference.train measure

``learn`` starts from random behaviour; each round plays with the model of the
round before, adds what happened to the counts, and keeps the model that does
best on the validation games. There are no gradients and no reward.
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import os
import time
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np

from celltide.examples.rl_species.arena import RL, Game, play
from celltide.examples.rl_species.network import WEIGHTS_FILE
from celltide.examples.rl_species.network import load as load_weights
from celltide.examples.rl_species.train import (
    NATIVE, NATIVE_ARRIVES, TEST_SEEDS, VALIDATION_SEEDS, late_cells, score_line, scores)

from .model import MODEL_FILE, Counts, Model, habitat_of, load, save, total
from .species import AIFSpecies, Decision

AIF, RANDOM = "aif", "aif-random"
VARIANTS = {AIF: {}, "no-curiosity": {"curiosity": 0.0}, "no-inference": {"infers": False}, RANDOM: {"precision": 0.0}}
RIVALS = (NATIVE, "balanced", "forager", "spider", RL)
TRAINING_RIVALS = (NATIVE, NATIVE, "balanced", "forager", AIF)
FIRST_TRAINING_SEED = 50_000
_model: dict[str, Model] = {}            # per worker process: reading and planning take a while


def _makers(path: Path, version: float) -> dict[str, Any]:
    key = f"{path}:{version}"
    if key not in _model:
        _model.clear()
        _model[key] = load(path)
    return {name: partial(AIFSpecies, _model[key], **options) for name, options in VARIANTS.items()}


def _outcome(path: Path, version: float, game: Game) -> list[float]:
    weights = load_weights(WEIGHTS_FILE) if RL in game.players else None
    return late_cells(weights, game, _makers(path, version))


def _observe(path: Path, version: float, game: Game) -> Counts:
    """One game as counts, with the habitats read from the simulation."""
    truths: dict[int, list[np.ndarray]] = {}

    def watch(world: Any, pid: int, decision: Decision) -> None:
        truths.setdefault(pid, []).append(habitat_of(world.arrays.env_food, decision.x, decision.y))
    _, history = play(game, None, _makers(path, version), watch)
    return total(Counts.of_game(decisions, truths[pid]) for pid, decisions in history.items())


def _games(rng: np.random.Generator, name: str, count: int, seed: int, ticks: int) -> list[Game]:
    games = []
    for i in range(count):
        rival = str(rng.choice(TRAINING_RIVALS))
        rival = name if rival == AIF else rival
        players = (name, rival) if rng.random() < 0.7 else (rival, name)
        games.append(Game(players, seed + i, ticks, gap=int(rng.choice((0, NATIVE_ARRIVES)))))
    return games


def _validate(pool: Any, path: Path, version: float, args: argparse.Namespace, label: str) -> float:
    table = scores(pool, partial(_outcome, path, version), AIF, RIVALS[:3], VALIDATION_SEEDS, args.ticks, "")
    share = float(np.mean([row["share"] for row in table.values()]))
    print(f"[{label}] validation share {share:.3f}  " + "  ".join(
        f"{rival} {row['share']:.2f} ({row['cells']:.0f}:{row['theirs']:.0f})" for rival, row in table.items()), flush=True)
    return share


def learn(args: argparse.Namespace, pool: Any) -> None:
    rng, counts, best = np.random.default_rng(args.seed), total([]), -1.0
    draft = args.model.with_name(args.model.stem + ".draft.npz")
    save(draft, Model.from_counts(counts))
    try:
        for round_ in range(args.iterations + 1):
            started = time.perf_counter()
            games = _games(rng, RANDOM if round_ == 0 else AIF, args.games, FIRST_TRAINING_SEED + round_ * args.games, args.ticks)
            counts = total([counts, *pool.map(partial(_observe, draft, round_), games, chunksize=1)])
            model = Model.from_counts(counts)
            save(draft, model)
            share = _validate(pool, draft, round_ + 1, args, f"{round_}: {counts.seen.sum():.0f} cell-ticks")
            print(f"[{round_}] {time.perf_counter() - started:.1f}s", flush=True)
            if share > best:
                best = share
                save(args.model, model)
    finally:
        draft.unlink(missing_ok=True)
    print(f"best validation share {best:.3f}, saved in {args.model}")


def measure(args: argparse.Namespace, pool: Any) -> None:
    print(f"{2 * len(TEST_SEEDS)} games per row, {args.ticks} ticks, average cells over the last third; {args.settings or 'default world'}")
    for name in VARIANTS:
        outcome = partial(_outcome, args.model, args.model.stat().st_mtime)
        for rival, row in scores(pool, outcome, name, RIVALS, TEST_SEEDS, args.ticks, args.settings).items():
            print(score_line(name, rival, row), flush=True)


def run(arguments: list[str] | None = None, pool: Any = None) -> None:
    """The command line; ``pool`` replaces the worker processes (anything with their ``map``)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("learn", "measure"))
    parser.add_argument("--model", type=Path, default=MODEL_FILE)
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--games", type=int, default=32, help="games per round")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--ticks", type=int, default=300)
    parser.add_argument("--settings", default="", help="measure: a server.properties line, such as world-preset=lush")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    args = parser.parse_args(arguments)
    command = learn if args.command == "learn" else measure
    if pool is not None:
        command(args, pool)
        return
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")      # inherited by the workers: they are the parallelism
    with mp.get_context("spawn").Pool(args.jobs) as workers:
        command(args, workers)


if __name__ == "__main__":
    run()
