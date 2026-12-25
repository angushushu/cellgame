"""How long does one tick take, and where does the time go?

Plays a game without networking in one process and prints the mean time of each
phase, for the server and for the players' clients. A digest of every tick's
world comes last: a change that only makes things faster must not change it
(on the same computer with the same NumPy). This is a measurement script, not
a pass/fail test.

Usage: python tests/speed_benchmark.py [--species balanced,forager,hunter,cross]
           [--set world-size=256] [--ticks 160] [--warm 100] [--crowd 3000]
           [--profile client.decide]
"""
from __future__ import annotations

import argparse
import cProfile
import hashlib
import pstats
import sys
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from celltide.client.executor import to_intentions
from celltide.client.rule_loader import load_rule
from celltide.server.kernel import resolve_tick
from celltide.server.perception import gather_observation
from celltide.server.sim_process import create_world
from celltide.server.world_rules import apply_world_params, run_tick_event
from celltide.shared.observation import expand_observation, intentions_to_v2, to_legacy_batch
from celltide.shared.protocol import decode_msg, encode_msg
from celltide.species import simple as sdk
from tests.balance_benchmark import EPOCH, species_source, world_config

SEED = 7


class Clock:
    """Mean milliseconds per tick of each phase, once the warm-up is over."""

    def __init__(self, profiled: str | None) -> None:
        self.running, self.ticks = False, 0
        self.seconds: dict[str, float] = defaultdict(float)
        self.profiled, self.profile = profiled, cProfile.Profile()

    @contextmanager
    def phase(self, name: str):
        watched = self.running and name == self.profiled
        if watched:
            self.profile.enable()
        started = time.perf_counter()
        yield
        if self.running:
            self.seconds[name] += time.perf_counter() - started
        if watched:
            self.profile.disable()

    def report(self) -> None:
        for name, seconds in sorted(self.seconds.items(), key=lambda item: -item[1]):
            print(f"  {name:16s}{1000 * seconds / self.ticks:9.2f} ms")
        for side in ("server", "client"):
            total = sum(seconds for name, seconds in self.seconds.items() if name.startswith(side))
            print(f"  {side + ' in all':16s}{1000 * total / self.ticks:9.2f} ms")
        if self.profiled:
            pstats.Stats(self.profile).sort_stats("tottime").print_stats(25)


def crowd(world, count: int, players: int) -> None:
    """Scatter extra cells over free, safe ground."""
    rng, a = np.random.default_rng(5), world.arrays
    ys, xs = np.nonzero((a.owner == 0) & (a.blocks == 0) & (a.fauna == 0) & (a.env_material < 2))
    for i in rng.permutation(len(ys))[:count]:
        world.place_cell(int(rng.integers(1, players + 1)), int(xs[i]), int(ys[i]), 60)


def play(names: list[str], changes: str, ticks: int, warm: int, extra: int, clock: Clock) -> str:
    world, rules = create_world(world_config(changes, SEED))
    programs = {pid: load_rule(species_source(name)) for pid, name in enumerate(names, 1)}
    memories: dict[int, dict] = {pid: {} for pid in programs}
    for pid in programs:
        world.spawn_player(pid, pid)
    crowd(world, extra, len(programs))
    pending, digest, cells = {}, hashlib.sha256(), 0
    for tick in range(ticks):
        clock.running = tick >= warm
        clock.ticks += clock.running
        with clock.phase("server.resolve"):
            counts = resolve_tick(world, pending, rules)
        with clock.phase("server.rules"):
            run_tick_event(world, rules, dict(counts, ecology_deaths=world._last_ecology))
            if tick % EPOCH == 0:
                apply_world_params(world, rules.on_epoch(world.summary(), tick)[0])
        for name, layer in sorted(vars(world.arrays).items()):
            if isinstance(layer, np.ndarray):
                digest.update(layer.tobytes())
        pending = {}
        for pid, decide in programs.items():
            sdk._MEMORY = memories[pid]      # every player has a process of their own in a real game
            with clock.phase("server.observe"):
                observation = gather_observation(world, pid, world.manifest, "speed")
            with clock.phase("server.encode"):
                message = encode_msg("observation", **observation)
            with clock.phase("client.decode"):
                observation = expand_observation(decode_msg(message)[1], world.manifest)
                batch = to_legacy_batch(observation)
            if not len(batch["cells"]):
                continue
            cells += clock.running * len(batch["cells"])
            with clock.phase("client.decide"):
                actions = decide(batch["cells"], batch["neighborhood"], batch["env"], batch["constraints"], tick,
                                 observation=observation)
            with clock.phase("client.reply"):
                rows = intentions_to_v2(to_intentions(actions, batch["cells"], world.w, world.h), observation)
            with clock.phase("server.receive"):
                accepted = world.intentions_from_v2(pid, rows)
            pending[pid] = (accepted, np.full(len(accepted), pid, dtype=np.int32))
        world.end_observation_window()
        with clock.phase("server.delta"):
            world.delta_since_last_sent()
        world.tick += 1
    print(f"{world.w}x{world.h}, {len(names)} players, {cells / max(1, clock.ticks):.0f} cells")
    return digest.hexdigest()[:16]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--species", default="balanced,forager,hunter,cross")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="a server setting")
    parser.add_argument("--ticks", type=int, default=160)
    parser.add_argument("--warm", type=int, default=100, help="ticks played before the clock starts")
    parser.add_argument("--crowd", type=int, default=0, help="extra cells scattered at the start")
    parser.add_argument("--profile", metavar="PHASE", help="also list the slowest functions of one phase")
    args = parser.parse_args()
    clock = Clock(args.profile)
    digest = play(args.species.split(","), "\n".join(args.set), args.ticks, min(args.warm, args.ticks - 1),
                  args.crowd, clock)
    clock.report()
    print("digest", digest)


if __name__ == "__main__":
    main()
