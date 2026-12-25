"""Train the networks in games against the other species and itself, or measure them.

    python -m celltide.examples.deep_active_inference.train learn --fresh
    python -m celltide.examples.deep_active_inference.train measure --settings world-preset=lush

The belief network learns to name the true habitat, which only the simulation knows. The
free-energy network learns from how the wishes of whole families came true (``wish``), with
the learning code of the RL species. ``--plain`` trains the same network on the same games
without beliefs, information and energy wishes: whatever beats that is due to them.
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import os
import time
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from celltide.examples.active_inference.model import MODEL_FILE, habitat_of
from celltide.examples.active_inference.model import load as load_model
from celltide.examples.active_inference.species import AIFSpecies
from celltide.examples.rl_species.arena import GAMMA, LAMBDA, RL, SAMPLES_PER_GAME, Game, play
from celltide.examples.rl_species.learning import Adam, Batch, improve, lineage_advantages
from celltide.examples.rl_species.network import WEIGHTS_FILE, Weights
from celltide.examples.rl_species.network import load as load_weights
from celltide.examples.rl_species.train import (
    NATIVE, NATIVE_ARRIVES, TEST_SEEDS, TRAINING_TICKS, VALIDATION_SEEDS, late_cells, score_line, scores)

from .networks import NETWORKS_FILE, Networks, belief_loss, fresh, load, save
from .species import Decision, DeepSpecies

DEEP, UNSURE, AIF = "deep", "no-belief", "aif"
VARIANTS = {DEEP: {}, UNSURE: {"believes": False}}
RIVALS = (NATIVE, "balanced", "forager", "spider", AIF, RL)
TRAINING_RIVALS = (NATIVE, "balanced", "forager", RL, RL, DEEP)
VALIDATION_RIVALS = (NATIVE, "forager", RL)
FIRST_TRAINING_SEED = 100_000
BELIEF_RATE, BELIEF_BATCH = 2e-3, 2048


class Experience(NamedTuple):
    cells: float             # at the end
    batch: Batch
    beliefs: tuple[np.ndarray, np.ndarray, np.ndarray]     # inputs, prior, true habitat


def _outcome(networks: Networks, game: Game) -> list[float]:
    makers = {name: partial(DeepSpecies, networks, **options) for name, options in VARIANTS.items()}
    if AIF in game.players:
        makers[AIF] = partial(AIFSpecies, load_model(MODEL_FILE))
    return late_cells(load_weights(WEIGHTS_FILE) if RL in game.players else None, game, makers)


def experience(networks: Networks, game: Game) -> list[Experience]:
    """What every player of these networks went through in one game."""
    truths: dict[int, list[np.ndarray]] = {}

    def watch(world: Any, pid: int, decision: Decision) -> None:
        if game.players[pid - 1] == DEEP:
            truths.setdefault(pid, []).append(habitat_of(world.arrays.env_food, decision.x, decision.y))
    counts, history = play(game, load_weights(WEIGHTS_FILE) if RL in game.players else None,
                           {DEEP: partial(DeepSpecies, networks)}, watch)
    rng = np.random.default_rng(game.seed)
    return [_learned(history[pid], truth, float(counts[-1][pid - 1]), rng) for pid, truth in truths.items()]


def _learned(decisions: list[Decision], truth: list[np.ndarray], cells: float, rng: np.random.Generator) -> Experience:
    values = [d.value.astype(np.float64) for d in decisions]
    advantages = lineage_advantages(values, [d.origin for d in decisions], GAMMA, LAMBDA, [d.earned for d in decisions])
    past = decisions[:-1]                    # nobody knows yet how the last tick turned out
    advantage, value = np.concatenate(advantages), np.concatenate(values[:-1])

    def column(name: str) -> np.ndarray:
        return np.concatenate([getattr(d, name) for d in past])
    rows = rng.permutation(len(value))[:SAMPLES_PER_GAME]
    batch = Batch(*(column(name) for name in ("features", "allowed", "chosen", "log_probability")),
                  advantage=advantage.astype(np.float32), target=(advantage + value).astype(np.float32))
    return Experience(cells, batch.pick(rows), (column("belief_inputs")[rows], column("prior")[rows].astype(np.float32),
                                                np.concatenate(truth[:-1])[rows]))


def _games(rng: np.random.Generator, count: int, seed: int) -> list[Game]:
    games = []
    for i in range(count):
        rival = str(rng.choice(TRAINING_RIVALS))
        players = (DEEP, rival) if rng.random() < 0.5 else (rival, DEEP)
        games.append(Game(players, seed + i, int(rng.choice(TRAINING_TICKS)), gap=int(rng.choice((0, 0, NATIVE_ARRIVES)))))
    return games


def _improve_beliefs(weights: Weights, optimiser: Adam, parts: list[Experience],
                     rng: np.random.Generator) -> tuple[Weights, Adam, float]:
    inputs, prior, truth = (np.concatenate([part.beliefs[i] for part in parts]) for i in range(3))
    order, losses = rng.permutation(len(truth)), []
    for start in range(0, len(order), BELIEF_BATCH):
        rows = order[start:start + BELIEF_BATCH]
        loss, gradients = belief_loss(weights, inputs[rows], prior[rows], truth[rows])
        weights, optimiser = optimiser.step(weights, gradients, BELIEF_RATE)
        losses.append(loss)
    return weights, optimiser, float(np.mean(losses))


def _validate(pool: Any, networks: Networks, ticks: int, label: int) -> float:
    table = scores(pool, partial(_outcome, networks), DEEP, VALIDATION_RIVALS, VALIDATION_SEEDS, ticks, "")
    share = float(np.mean([row["share"] for row in table.values()]))
    print(f"[{label}] validation share {share:.3f}  " + "  ".join(
        f"{rival} {row['share']:.2f} ({row['cells']:.0f}:{row['theirs']:.0f})" for rival, row in table.items()), flush=True)
    return share


def learn(args: argparse.Namespace, pool: Any) -> None:
    rng, best = np.random.default_rng(args.seed), -1.0
    networks = fresh(rng, args.plain) if args.fresh or not args.networks.exists() else load(args.networks)
    beliefs, energies = Adam.start(networks.belief), Adam.start(networks.free_energy)
    for iteration in range(args.iterations + 1):
        if iteration % args.validate_every == 0:
            share = _validate(pool, networks, args.ticks, iteration)
            if share > best:
                best = share
                save(args.networks, networks)
        if iteration == args.iterations:
            break
        started = time.perf_counter()
        games = _games(rng, args.games, FIRST_TRAINING_SEED + args.seed * 1_000_000 + iteration * args.games)
        parts = [part for parts in pool.map(partial(experience, networks), games, chunksize=1) for part in parts]
        batch = Batch.join([part.batch for part in parts])
        rate = args.rate * (1 - 0.9 * iteration / args.iterations)
        free_energy, energies = improve(networks.free_energy, energies, batch, rng, rate=rate)
        belief, beliefs, surprise = _improve_beliefs(networks.belief, beliefs, parts, rng)
        networks = Networks(belief, free_energy, networks.plain)
        print(f"[{iteration}] {len(batch.chosen)} samples, final cells {np.mean([part.cells for part in parts]):.0f}, "
              f"habitat surprise {surprise:.3f}, {time.perf_counter() - started:.1f}s", flush=True)
    print(f"best validation share {best:.3f}, saved in {args.networks}")


def measure(args: argparse.Namespace, pool: Any) -> None:
    networks = load(args.networks)
    print(f"{2 * len(TEST_SEEDS)} games per row, {args.ticks} ticks, average cells over the last third; {args.settings or 'default world'}")
    for name in VARIANTS:
        for rival, row in scores(pool, partial(_outcome, networks), name, RIVALS, TEST_SEEDS, args.ticks, args.settings).items():
            print(score_line(name, rival, row), flush=True)


def run(arguments: list[str] | None = None, pool: Any = None) -> None:
    """The command line; ``pool`` replaces the worker processes (anything with their ``map``)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("learn", "measure"))
    parser.add_argument("--networks", type=Path, default=NETWORKS_FILE)
    parser.add_argument("--fresh", action="store_true", help="start from random networks")
    parser.add_argument("--plain", action="store_true", help="with --fresh: ordinary RL, for comparison")
    parser.add_argument("--iterations", type=int, default=40)
    parser.add_argument("--games", type=int, default=48, help="games per iteration")
    parser.add_argument("--validate-every", type=int, default=5)
    parser.add_argument("--rate", type=float, default=1e-3)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--ticks", type=int, default=300, help="length of a measured game")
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
