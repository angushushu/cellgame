"""Train the species in games against the lab presets and itself, or measure it.

    python -m celltide.examples.rl_species.train learn --fresh
    python -m celltide.examples.rl_species.train measure
    python -m celltide.examples.rl_species.train measure --settings world-preset=lush

``learn`` continues from weights.npz (``--fresh`` starts over) and replaces the
file whenever the species does better on the validation games.
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import os
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np

from .arena import RL, RL_FORGETFUL, Game, experience, play
from .learning import Adam, Batch, improve
from .network import WEIGHTS_FILE, Weights, load, random_weights, save

NATIVE = "hunter"               # what the server sends against a lone player
NATIVE_ARRIVES = 25             # ticks after them
TRAINING_TICKS = (200, 300, 400)
TRAINING_RIVALS = (NATIVE, NATIVE, "balanced", "forager", RL)
RIVALS = (NATIVE, "balanced", "forager", "spider")
# Seeds of games that are never trained on: one set picks the weights, the other reports.
VALIDATION_SEEDS, TEST_SEEDS = range(200, 206), range(900, 912)
FIRST_TRAINING_SEED = 10_000


def training_game(rng: np.random.Generator, seed: int, settings: str) -> Game:
    rival = str(rng.choice(TRAINING_RIVALS))
    players = (RL, rival) if rng.random() < 0.7 else (rival, RL)
    return Game(players, seed, ticks=int(rng.choice(TRAINING_TICKS)), gap=int(rng.choice((0, NATIVE_ARRIVES))),
                settings=settings)


def share_games(name: str, rival: str, seeds: range, ticks: int, settings: str) -> list[Game]:
    """Every seed twice, with the starting places swapped."""
    return [Game(players, seed, ticks, settings=settings) for seed in seeds for players in ((name, rival), (rival, name))]


def late_cells(weights: Weights | None, game: Game, makers: Any = None) -> list[float]:
    """Average cells over the last third, so that one bad tick decides nothing."""
    counts, _ = play(game, weights, makers)
    return counts[-len(counts) // 3:].mean(axis=0).tolist()


def scores(pool: Any, outcome: Callable[[Game], list[float]], name: str, rivals: tuple[str, ...], seeds: range, ticks: int,
           settings: str) -> dict[str, dict[str, float]]:
    """Against each rival: cells, the rival's cells, share of all cells (average and worst) and games won."""
    games = [game for rival in rivals for game in share_games(name, rival, seeds, ticks, settings)]
    results = pool.map(outcome, games, chunksize=1)
    table, per_rival = {}, 2 * len(seeds)
    for i, rival in enumerate(rivals):
        block = results[i * per_rival:(i + 1) * per_rival]
        mine = np.array([cells[k % 2] for k, cells in enumerate(block)])
        theirs = np.array([cells[1 - k % 2] for k, cells in enumerate(block)])
        shares = mine / np.maximum(mine + theirs, 1)
        table[rival] = {"cells": float(mine.mean()), "theirs": float(theirs.mean()), "share": float(shares.mean()),
                        "worst": float(shares.min()), "won": float((mine > theirs).mean())}
    return table


def score_line(name: str, rival: str, row: dict[str, float]) -> str:
    return (f"  {name:>12} vs {rival:<9} cells {row['cells']:4.0f} : {row['theirs']:<4.0f} "
            f"share {100 * row['share']:3.0f}% (worst {100 * row['worst']:3.0f}%)  won {100 * row['won']:3.0f}%")


def learn(args: argparse.Namespace, pool: Any) -> None:
    rng = np.random.default_rng(args.seed)
    weights = random_weights(rng) if args.fresh or not args.weights.exists() else load(args.weights)
    optimiser, best = Adam.start(weights), -1.0
    seed = FIRST_TRAINING_SEED + args.seed * 1_000_000
    for iteration in range(args.iterations + 1):
        if iteration % args.validate_every == 0:
            table = scores(pool, partial(late_cells, weights), RL, RIVALS[:3], VALIDATION_SEEDS, args.ticks, args.settings)
            share = float(np.mean([row["share"] for row in table.values()]))
            print(f"[{iteration}] validation share {share:.3f}  " + "  ".join(
                f"{rival} {row['share']:.2f} ({row['cells']:.0f}:{row['theirs']:.0f})" for rival, row in table.items()), flush=True)
            if share > best:
                best = share
                save(args.weights, weights)
        if iteration == args.iterations:
            break
        started = time.perf_counter()
        games = [training_game(rng, seed + i, args.settings) for i in range(args.games)]
        seed += args.games
        played = pool.map(partial(experience, weights=weights), games, chunksize=1)
        batch = Batch.join([batch for _, batches in played for batch in batches])
        weights, optimiser = improve(weights, optimiser, batch, rng, rate=args.rate * (1 - 0.9 * iteration / args.iterations))
        cells = np.mean([counts[-1][game.players.index(RL)] for game, (counts, _) in zip(games, played)])
        print(f"[{iteration}] {len(batch.chosen)} samples, final cells {cells:.0f}, value {batch.target.mean():.2f}, "
              f"{time.perf_counter() - started:.1f}s", flush=True)
    print(f"best validation share {best:.3f}, saved in {args.weights}")


def measure(args: argparse.Namespace, pool: Any) -> None:
    weights = load(args.weights)
    print(f"{2 * len(TEST_SEEDS)} games per row, {args.ticks} ticks, average cells over the last third; {args.settings or 'default world'}")
    for name in (RL, RL_FORGETFUL):
        for rival, row in scores(pool, partial(late_cells, weights), name, RIVALS, TEST_SEEDS, args.ticks, args.settings).items():
            print(score_line(name, rival, row), flush=True)


def run(arguments: list[str] | None = None, pool: Any = None) -> None:
    """The command line; ``pool`` replaces the worker processes (anything with their ``map``)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("learn", "measure"))
    parser.add_argument("--weights", type=Path, default=WEIGHTS_FILE)
    parser.add_argument("--iterations", type=int, default=24)
    parser.add_argument("--games", type=int, default=48, help="games per iteration")
    parser.add_argument("--validate-every", type=int, default=6)
    parser.add_argument("--rate", type=float, default=1e-3)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--fresh", action="store_true", help="start from random weights")
    parser.add_argument("--ticks", type=int, default=300, help="length of a measured game")
    parser.add_argument("--settings", default="", help="a server.properties line, such as world-preset=lush")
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
