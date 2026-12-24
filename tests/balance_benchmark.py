"""Does species design decide games in the world people actually play?

Plays pairs of species in the world a server starts with: same settings
resolution, same world setup, same rules, wildlife included. Every pair plays
each seed twice with the starting places swapped. For every game the result is
the log ratio of the two species' cells, and its variance over all games is
split into:

  design   what a pair keeps over all seeds and both places
  matchup  what a pair keeps over both places, but only on this seed
  place    what flips with the starting place, whichever species is there

Prints one row per pair and a summary. This is a measurement script, not a
pass/fail test (tests/default_world_test.py checks the settings themselves).

Usage: python tests/balance_benchmark.py [--species balanced,hunter,guardian]
           [--ticks 300] [--seeds 4] [--world-preset lush] [--set move-cost=2]
           [--save games.json]
"""
from __future__ import annotations

import argparse
import itertools
import json
import multiprocessing as mp
import os
import sys
import time
from argparse import Namespace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cellgame.client.executor import to_intentions
from cellgame.client.rule_loader import load_rule
from cellgame.server.kernel import resolve_tick
from cellgame.server.main import manifest_for, world_parameters_for, world_rules_path
from cellgame.server.perception import gather_observation
from cellgame.server.settings import SERVER_OPTIONS, resolve_server_settings
from cellgame.server.sim_process import create_world
from cellgame.server.world_rules import apply_world_params, run_tick_event
from cellgame.shared.manifest import is_legacy
from cellgame.shared.observation import expand_observation, intentions_to_v2, to_legacy_batch
from cellgame.shared.properties import parse_properties
from cellgame.species import simple as sdk
from cellgame.species.flow_design import design_source, presets

LAB_PRESETS = tuple(presets())
EPOCH = 10
SAMPLE = 10          # ticks between population samples


def species_source(name: str) -> str:
    """A lab preset by name, otherwise species/<name>.py or a path to a rule file."""
    if name in LAB_PRESETS:
        return design_source(presets()[name]["design"])
    path = ROOT / "species" / f"{name}.py"
    return (path if path.exists() else Path(name)).read_text(encoding="utf-8")


def world_config(changes: str = "", seed: int = 0) -> dict:
    """What run_server hands the simulation for a server.properties with these lines."""
    unset = Namespace(**{option.dest: None for option in SERVER_OPTIONS})
    settings = resolve_server_settings(unset, parse_properties(changes, SERVER_OPTIONS), ROOT)
    manifest = manifest_for(settings)
    return {"manifest": manifest, "seed": seed, "world_rules_path": world_rules_path(settings),
            "world_parameters": world_parameters_for(settings),
            "spawn": {"mode": settings["spawn_mode"], "distance": settings["spawn_distance"],
                      "radius": settings["spawn_radius"]}}


def play(species: tuple[str, ...], seed: int, ticks: int = 300, changes: str = "", gap: int = 0) -> dict:
    """One game; species join in order, ``gap`` ticks apart, so the first one has the first starting place."""
    world, rules = create_world(world_config(changes, seed))
    manifest, legacy = world.manifest, is_legacy(world.manifest)
    deciders, memories = {}, {}
    for pid, name in enumerate(species, start=1):
        deciders[pid] = load_rule(species_source(name))
    cells, pending = [], {}
    kills, starved, acted, cell_ticks, first_kill, slowest = {}, 0, 0, 0, None, 0.0
    for tick in range(ticks):
        for pid in deciders:
            if tick == (pid - 1) * gap:
                world.spawn_player(pid, pid)
        counts = resolve_tick(world, pending, rules)
        starved += world._last_ecology
        for pid, n in world.last_kills.items():
            kills[pid] = kills.get(pid, 0) + n
            first_kill = tick if first_kill is None else first_kill
        error = run_tick_event(world, rules, dict(counts, ecology_deaths=world._last_ecology))
        if tick % EPOCH == 0 and not error:
            params, error = rules.on_epoch(world.summary(), tick)
            apply_world_params(world, params)
        if error:
            raise RuntimeError(error)
        pending = {}
        for pid, decide in deciders.items():
            # Players run in separate processes; keep their cell memories apart here too.
            sdk._MEMORY = memories.setdefault(pid, {})
            observation = expand_observation(gather_observation(world, pid, manifest, "bench"), manifest)
            batch = world.gather_sense(pid) if legacy else to_legacy_batch(observation)
            if not len(batch["cells"]):
                continue
            started = time.perf_counter()
            rows = to_intentions(decide(batch["cells"], batch["neighborhood"], batch["env"], batch["constraints"],
                                        tick, observation=observation), batch["cells"], world.w, world.h)
            slowest = max(slowest, time.perf_counter() - started)
            cell_ticks += len(batch["cells"])
            acted += len(rows)
            if not legacy:
                rows = world.intentions_from_v2(pid, intentions_to_v2(rows, observation))
            if len(rows):
                pending[pid] = (rows, np.full(len(rows), pid, dtype=np.int32))
        world.end_observation_window()
        world.tick += 1
        if (tick + 1) % SAMPLE == 0:
            cells.append([int((world.arrays.owner == pid).sum()) for pid in deciders])
    late = np.mean(cells[-max(1, len(cells) // 3):], axis=0)     # the last third, so one bad tick decides nothing
    return {"species": species, "seed": seed, "cells": cells, "late": late.tolist(), "final": cells[-1],
            "kills": sum(kills.values()), "first_kill": first_kill, "starved": starved,
            "acted": acted / max(1, cell_ticks), "slowest": slowest}


def _job(job: tuple) -> dict:
    return play(*job)


def play_all(jobs: list[tuple], processes: int | None = None) -> list[dict]:
    with mp.get_context("spawn").Pool(processes or os.cpu_count()) as pool:
        return pool.map(_job, jobs, chunksize=1)


def ratio(game: dict) -> float:
    """log(first species' late cells / second species'); 0 is an even game."""
    first, second = game["late"]
    return float(np.log((first + 1) / (second + 1)))


def split_variance(pairs: list[list[tuple[dict, dict]]]) -> dict[str, float]:
    """Shares of the variance of ``ratio``: design + matchup + place = 1.

    ``pairs`` holds, for every pair (a, b), one (a first, b first) couple of
    games per seed. Averages are corrected for the variance that a finite
    number of seeds leaves in them, so pure luck does not count as design.
    """
    design = matchup = place = 0.0
    for couples in pairs:
        there = np.array([ratio(first) for first, _ in couples])
        back = np.array([-ratio(second) for _, second in couples])
        kept, flipped = (there + back) / 2, (there - back) / 2
        spread = float(np.var(kept, ddof=1)) if len(kept) > 1 else 0.0
        steady = max(0.0, float(np.mean(kept)) ** 2 - spread / len(kept))
        design += steady
        matchup += float(np.mean(kept ** 2)) - steady
        place += float(np.mean(flipped ** 2))
    total = max(1e-9, design + matchup + place)
    return {"design": design / total, "matchup": matchup / total, "place": place / total}


def summarize(games: list[dict]) -> str:
    both = np.mean([min(g["final"]) > 0 for g in games])
    return (f"kills/game {np.mean([g['kills'] for g in games]):.1f}  games with a kill "
            f"{100 * np.mean([g['kills'] > 0 for g in games]):.0f}%  both alive {100 * both:.0f}%  "
            f"starved/game {np.mean([g['starved'] for g in games]):.0f}  acting {100 * np.mean([g['acted'] for g in games]):.0f}%  "
            f"cells {np.mean([sum(g['final']) for g in games]):.0f} (max {max(sum(c) for g in games for c in g['cells'])})  "
            f"slowest decision {max(g['slowest'] for g in games):.2f}s")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--species", default="balanced,forager,hunter,guardian,spider,cross,swarm")
    parser.add_argument("--ticks", type=int, default=300)
    parser.add_argument("--seeds", type=int, default=4)
    parser.add_argument("--first-seed", type=int, default=1)
    parser.add_argument("--world-preset", default="balanced")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="a server.properties line")
    parser.add_argument("--jobs", type=int)
    parser.add_argument("--save", help="write every game to this JSON file")
    args = parser.parse_args()
    changes = "\n".join([f"world-preset={args.world_preset}", *args.set])
    names = args.species.split(",")
    seeds = range(args.first_seed, args.first_seed + args.seeds)
    pairs = list(itertools.combinations(names, 2))
    jobs = [(order, seed, args.ticks, changes) for a, b in pairs for seed in seeds for order in ((a, b), (b, a))]
    games = play_all(jobs, args.jobs)
    if args.save:
        Path(args.save).write_text(json.dumps(games), encoding="utf-8")
    report(changes, args.ticks, names, games, args.seeds)


def report(changes: str, ticks: int, names: list[str], games: list[dict], seeds: int) -> None:
    print(f"{changes.replace(chr(10), ' ')} | {ticks} ticks, {seeds} seeds, both starting places")
    shares: dict[str, list[float]] = {name: [] for name in names}
    pairs = []
    for i, (a, b) in enumerate(itertools.combinations(names, 2)):
        block = games[i * 2 * seeds:(i + 1) * 2 * seeds]
        couples = list(zip(block[::2], block[1::2]))
        pairs.append(couples)
        first = sum(there["late"][0] + back["late"][1] for there, back in couples)
        second = sum(there["late"][1] + back["late"][0] for there, back in couples)
        share = first / max(1e-9, first + second)
        shares[a].append(share)
        shares[b].append(1 - share)
        wins = sum((there["late"][0] > there["late"][1]) + (back["late"][1] > back["late"][0]) for there, back in couples)
        print(f"  {a:>10} vs {b:<10} cells {100 * share:3.0f}%  wins {wins}/{len(block)}  "
              f"kills/game {np.mean([g['kills'] for g in block]):.1f}")
    print("  average share: " + "  ".join(f"{name} {100 * np.mean(values):.0f}%" for name, values in
                                         sorted(shares.items(), key=lambda item: -np.mean(item[1]))))
    causes = "  ".join(f"{cause} {100 * value:.0f}%" for cause, value in split_variance(pairs).items())
    print(f"  results decided by: {causes}")
    print("  " + summarize(games), flush=True)


if __name__ == "__main__":
    main()
