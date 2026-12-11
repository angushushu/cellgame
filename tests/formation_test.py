"""Shape presets grow through real, server-arbitrated connected births."""
import sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cellgame.server.world import WorldState
from cellgame.shared.arbiter import arbitrate
from cellgame.client.executor import to_intentions
from cellgame.species.composer import PRESETS, FORMATIONS, decide_with_config, validate_config

from cellgame.species.composer import shape_cells

CUSTOM = [[0, 0], [1, 0], [2, 0], [2, 1], [2, 2]]       # an L drawn in the lab's 5x5 editor


def grow(config, ticks, owner=1):
    """Run only the species' reproduction on a 16x16 world seeded with one cell."""
    world = WorldState(16, 16, seed=2)
    a = world.arrays
    a.owner[8, 8] = a.species[8, 8] = owner
    births = []
    for t in range(ticks):
        a.energy[a.owner == owner] = 30
        b = world.gather_sense(owner)
        rows = decide_with_config(config, b["cells"], b["neighborhood"], b["env"], b["constraints"], t)
        if not len(rows):
            break
        actions = to_intentions(rows, b["cells"])
        births.append(actions)
        world.apply_intentions(arbitrate(actions, world, world.constraints,
                                         player_ids=np.full(len(actions), owner, dtype=np.int32)))
    return world, births


def exact_shapes():
    for name, shape in (("spider", "spider"), ("cross", "cross"), ("custom", CUSTOM)):
        config = validate_config({**PRESETS["spider"], "formation": name,
                                  "formation_shape": CUSTOM if name == "custom" else [], "budding": False})
        config["enabled"] = {key: key == "reproduce" for key in config["enabled"]}
        pattern = shape_cells(shape)
        world, births = grow(config, len(pattern) + 3)
        a = world.arrays
        assert all(actions["param"].tolist() == [1] * len(actions) for actions in births), "formation births are bonded"
        assert len(births) < len(pattern) - 1, (name, "slots fill in parallel, not one per tick")
        positions = {(int(x), int(y)) for y, x in zip(*np.where(a.owner == 1))}
        assert len(positions) == len(pattern), (name, positions)
        assert any(positions == {(ax + dx, ay + dy) for dx, dy in pattern} for ax, ay in positions), (name, positions)
        assert all(a.bonds[y, x] for x, y in positions)


def budding():
    config = validate_config(PRESETS["cross"])
    config["enabled"] = {key: key == "reproduce" for key in config["enabled"]}
    world, births = grow(config, 12)
    unbonded = [row for actions in births for row in actions if row["param"] == 0]
    assert unbonded, "a grown cross buds a new, unconnected cell"
    assert (world.arrays.owner == 1).sum() > len(FORMATIONS["cross"]), "budding keeps the species growing"


def rejects_bad_shapes():
    for shape in ([[0, 0], [2, 2]], [[1, 0], [2, 0]], [[0, 0], [3, 0]], [[0, 0], [0, 0]]):
        try:
            validate_config({**PRESETS["spider"], "formation": "custom", "formation_shape": shape})
        except ValueError:
            continue
        raise AssertionError(f"accepted {shape}")
    old = {k: v for k, v in PRESETS["spider"].items() if k not in ("formation_shape", "budding")}
    assert validate_config(old)["budding"] is True, "older saved settings keep working"


exact_shapes()
budding()
rejects_bad_shapes()
print("FORMATION TEST PASSED")
