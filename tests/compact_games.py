"""Real games played offline, tick by tick, for the tests of the compact formats."""
import sys
from pathlib import Path
from typing import NamedTuple

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from celltide.client.executor import to_intentions
from celltide.client.rule_loader import load_rule
from celltide.server.kernel import resolve_tick
from celltide.server.perception import gather_observation
from celltide.server.sim_process import create_world
from celltide.server.world_rules import apply_world_params, run_tick_event
from celltide.shared.manifest import build_manifest, is_legacy
from celltide.shared.models import WORLD_FIELDS, WorldArrays
from celltide.shared.observation import expand_observation, intentions_to_v2, to_legacy_batch
from celltide.species import simple as sdk

EPOCH = 10


class Tick(NamedTuple):
    number: int
    world: WorldArrays
    organisms: dict       # as the server's mirror has them after this tick
    delta: dict
    observations: dict    # player -> what the server sends
    batches: dict         # player -> the older arrays, None in worlds without them
    answers: dict         # player -> INTENTION_DTYPE rows


def _look(world, player, manifest, legacy):
    seen = gather_observation(world, player, manifest, "test")
    return seen, world.gather_sense(player) if legacy else None


def play(species, width, height, ticks, seed, manifest_changes=None):
    """A list of Ticks; player n plays species[n - 1]."""
    manifest = build_manifest({**(manifest_changes or {}), "world": {"width": width, "height": height}})
    world, rules = create_world({"manifest": manifest, "seed": seed,
                                 "world_rules_path": str(ROOT / "server" / "default_world_rules.py")})
    manifest, legacy = world.manifest, is_legacy(world.manifest)
    programs = {player: load_rule((ROOT / "species" / f"{name}.py").read_text(encoding="utf-8"))
                for player, name in enumerate(species, start=1)}
    memories = {player: {} for player in programs}
    for player in programs:
        world.spawn_player(player, player)
    pending, organisms, out = {}, {}, []
    for number in range(ticks):
        counts = resolve_tick(world, pending, rules)
        run_tick_event(world, rules, dict(counts, ecology_deaths=world._last_ecology))
        if number % EPOCH == 0:
            apply_world_params(world, rules.on_epoch(world.summary(), number)[0])
        pending, looks, answers = {}, {}, {}
        for player, decide in programs.items():
            looks[player] = _look(world, player, manifest, legacy)
            seen = expand_observation(looks[player][0], manifest)
            batch = to_legacy_batch(seen)
            sdk._MEMORY = memories[player]
            rows = to_intentions(decide(batch["cells"], batch["neighborhood"], batch["env"], batch["constraints"],
                                        number, observation=seen), batch["cells"], width, height) if len(batch["cells"]) else []
            answers[player] = rows
            if len(rows):
                rows = rows if legacy else world.intentions_from_v2(player, intentions_to_v2(rows, seen))
                pending[player] = (rows, np.full(len(rows), player, dtype=np.int32))
        world.end_observation_window()
        delta = world.delta_since_last_sent()
        organisms = {**organisms, **delta["organism_updates"]}
        organisms = {key: record for key, record in organisms.items() if key not in set(delta["organism_removed"])}
        out.append(Tick(number, WorldArrays.from_dict({name: getattr(world.arrays, name) for name in WORLD_FIELDS}, width, height),
                        organisms, delta, {player: look[0] for player, look in looks.items()},
                        {player: look[1] for player, look in looks.items()}, answers))
        world.tick += 1
    return out
