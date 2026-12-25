"""Whole games without a network, in the world a server starts with.

Uses the server's own set-up and tick code, wildlife and seasons included, so
what is learned here holds in the real game.
"""
from __future__ import annotations

from argparse import Namespace
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np

from celltide.server.kernel import resolve_tick
from celltide.server.main import manifest_for, world_parameters_for, world_rules_path
from celltide.server.perception import gather_observation
from celltide.server.settings import SERVER_OPTIONS, resolve_server_settings
from celltide.server.sim_process import create_world
from celltide.server.world_rules import apply_world_params, run_tick_event
from celltide.shared.observation import expand_observation, to_legacy_batch
from celltide.shared.properties import parse_properties
from celltide.species.flow_design import design_source, presets
from celltide.species.runtime import load_rule, to_intentions

from .learning import Batch, lineage_advantages
from .network import Weights
from .scene import scene_from_observation
from .species import RLSpecies

ROOT = Path(__file__).resolve().parents[2]
RL, RL_FORGETFUL = "rl", "rl-forgetful"     # the second one has its memory wiped every tick
EPOCH = 10
GAMMA, LAMBDA = 0.97, 0.9
SAMPLES_PER_GAME = 12_000


@dataclass(frozen=True)
class Game:
    players: tuple[str, ...]     # lab presets, RL or RL_FORGETFUL, in the order they join
    seed: int
    ticks: int = 300
    gap: int = 0                 # ticks between two arrivals
    settings: str = ""           # server.properties lines


def world_config(game: Game) -> dict[str, Any]:
    unset = Namespace(**{option.dest: None for option in SERVER_OPTIONS})
    settings = resolve_server_settings(unset, parse_properties(game.settings, SERVER_OPTIONS), ROOT)
    return {"manifest": manifest_for(settings), "seed": game.seed, "world_rules_path": world_rules_path(settings),
            "world_parameters": world_parameters_for(settings),
            "spawn": {"mode": settings["spawn_mode"], "distance": settings["spawn_distance"], "radius": settings["spawn_radius"]}}


def _lab_player(name: str) -> Callable[[dict[str, Any], Any], Any]:
    rule = load_rule(design_source(presets()[name]["design"]))

    def decide(observation: dict[str, Any], manifest: Any) -> Any:
        batch = to_legacy_batch(expand_observation(observation, manifest))
        return rule(batch["cells"], batch["neighborhood"], batch["env"], batch["constraints"], batch["tick"],
                    observation=batch["observation"])
    return decide


def play(game: Game, weights: Weights | None, makers: Mapping[str, Callable[..., Any]] | None = None,
         watch: Callable[[Any, int, Any], None] | None = None) -> tuple[np.ndarray, dict[int, list[Any]]]:
    """(cells of every player at every tick, the decisions of every species that is not a lab preset).

    ``makers`` adds species by name: seed= -> an object with RLSpecies' ``decide``. ``watch`` is
    called with the world, the player and each such decision."""
    world, rules = create_world(world_config(game))
    makers = {**{name: partial(RLSpecies, weights, remembers=name == RL) for name in (RL, RL_FORGETFUL)}, **(makers or {})}
    learners = {pid: makers[name](seed=game.seed * 10 + pid)
                for pid, name in enumerate(game.players, start=1) if name in makers}
    others = {pid: _lab_player(name) for pid, name in enumerate(game.players, start=1) if pid not in learners}
    history: dict[int, list[Any]] = {pid: [] for pid in learners}
    counts, pending = [], {}
    for tick in range(game.ticks):
        for pid in range(1, len(game.players) + 1):
            if tick == (pid - 1) * game.gap:
                world.spawn_player(pid, pid)
        done = resolve_tick(world, pending, rules)
        error = run_tick_event(world, rules, dict(done, ecology_deaths=world._last_ecology))
        if tick % EPOCH == 0 and not error:
            params, error = rules.on_epoch(world.summary(), tick)
            apply_world_params(world, params)
        if error:
            raise RuntimeError(error)
        pending = {}
        for pid in range(1, len(game.players) + 1):
            observation = gather_observation(world, pid, world.manifest, f"game-{game.seed}-{pid}")
            cells = observation["cells"]
            if pid in learners:
                decision = learners[pid].decide(scene_from_observation(observation))
                history[pid].append(decision)
                if watch is not None:
                    watch(world, pid, decision)
                rows = decision.rows
            else:
                rows = others[pid](observation, world.manifest) if len(cells) else []
            rows = np.asarray(rows, dtype=np.int64).reshape(-1, 7)
            intents = to_intentions(rows, np.stack([cells["x"], cells["y"]], axis=1), world.w, world.h)
            if len(intents):
                pending[pid] = (intents, np.full(len(intents), pid, dtype=np.int32))
        world.end_observation_window()
        world.tick += 1
        counts.append(np.bincount(world.arrays.owner.ravel(), minlength=len(game.players) + 1)[1:])
    return np.array(counts), history


def experience(game: Game, weights: Weights) -> tuple[np.ndarray, list[Batch]]:
    """One game's cell counts and a random part of what its RL players went through."""
    counts, history = play(game, weights)
    rng, batches = np.random.default_rng(game.seed), []
    for decisions in history.values():
        values = [decision.value.astype(np.float64) for decision in decisions]
        advantages = lineage_advantages(values, [decision.origin for decision in decisions], GAMMA, LAMBDA)
        decisions = decisions[:-1]          # nobody knows yet how the last tick turned out
        advantage, value = np.concatenate(advantages), np.concatenate(values[:-1])
        whole = Batch(*(np.concatenate([getattr(d, name) for d in decisions])
                        for name in ("features", "allowed", "chosen", "log_probability")),
                      advantage=advantage.astype(np.float32), target=(advantage + value).astype(np.float32))
        rows = rng.permutation(len(value))[:SAMPLES_PER_GAME]
        batches.append(whole.pick(rows))
    return counts, batches
