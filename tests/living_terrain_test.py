"""Climate-driven terrain generation and the living-terrain ecology steps."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cellgame.server import ecosystem
from cellgame.server.ecosystem import grow_plants, grow_trees, growth_factor, neighbour_count
from cellgame.server.terrain import (DESERT, FOREST, LAVA, MEADOW, SAND, STONE, TUNDRA, WOOD,
                                     generate_terrain)
from cellgame.server.world import WorldState
from cellgame.server.world_rules import apply_world_params
from cellgame.shared.models import WorldArrays


def flat_world(w=12, h=12, biome=MEADOW, temp=20.0):
    a = WorldArrays(w, h)
    a.env_biome[:] = biome
    a.env_temp[:] = temp
    return a


def test_generation_is_deterministic_and_climatic():
    a, b = generate_terrain(256, 256, 42), generate_terrain(256, 256, 42)
    for field in ("biome", "temperature", "material", "food"):
        assert np.array_equal(getattr(a, field), getattr(b, field)), field
    assert not np.array_equal(a.biome, generate_terrain(256, 256, 43).biome)
    assert set(np.unique(a.biome)) == {MEADOW, FOREST, DESERT, TUNDRA}
    # Biomes follow a climate gradient: deserts never touch tundra directly.
    biome = a.biome
    for horizontal in (True, False):
        left, right = (biome[:, :-1], biome[:, 1:]) if horizontal else (biome[:-1], biome[1:])
        assert not np.any(((left == DESERT) & (right == TUNDRA)) | ((left == TUNDRA) & (right == DESERT)))
    mean = {b: a.temperature[biome == b].mean() for b in (MEADOW, FOREST, DESERT, TUNDRA)}
    assert mean[TUNDRA] + 10 < mean[MEADOW] < mean[DESERT], mean
    assert not np.any(a.food[a.material >= LAVA])


def test_lava_gathers_in_pools():
    t = generate_terrain(256, 256, 7)
    lava = t.material == LAVA
    assert 0.003 < lava.mean() < 0.01
    with_neighbour = (neighbour_count(lava) > 0)[lava].mean()
    assert with_neighbour > 0.6, with_neighbour  # scattered tiles would be ~0.05


def test_tiny_worlds_generate():
    for w, h in ((1, 1), (3, 3), (5, 2), (16, 16)):
        t = generate_terrain(w, h, 3)
        assert t.biome.shape == (h, w) and t.biome.min() >= 1


def test_blocks_follow_biomes():
    world = WorldState(256, 256, seed=42)
    world.seed_blocks(42)
    a = world.arrays
    forest, desert, tundra = (a.env_biome == b for b in (FOREST, DESERT, TUNDRA))
    assert (a.blocks[forest] == WOOD).mean() > 0.05
    assert (a.blocks[desert] == SAND).mean() > 0.05
    assert (a.blocks[tundra] == STONE).mean() > 0.03
    assert not np.any(a.blocks[desert] == WOOD)
    assert not np.any((a.blocks != 0) & (a.env_material >= LAVA))


def test_plants_spread_only_from_plants_and_respect_capacity():
    a = flat_world()
    a.env_food[6, 6] = 10.0
    rng = np.random.default_rng(0)
    for _ in range(40):
        grow_plants(a, rng, 100)
    planted = a.env_food >= 1
    assert planted.sum() > 9, planted.sum()
    assert a.env_food.max() <= ecosystem.FOOD_CAPACITY[MEADOW] + 1e-4
    # A bare world with no plants stays bare.
    empty = flat_world()
    for _ in range(40):
        grow_plants(empty, rng, 100)
    assert empty.env_food.sum() == 0


def test_plants_skip_lava_and_blocks_and_rate_zero():
    a = flat_world(5, 5)
    a.env_food[:] = 5.0
    a.env_food[2, 2] = 0
    a.env_material[2, 2] = LAVA
    a.blocks[0, 0] = STONE
    rng = np.random.default_rng(1)
    for _ in range(30):
        grow_plants(a, rng, 100)
    assert a.env_food[2, 2] == 0
    assert a.env_food[0, 0] <= 5.0
    before = a.env_food.copy()
    assert grow_plants(a, rng, 0) == 0.0 and np.array_equal(before, a.env_food)


def test_frost_stops_growth_and_withers_plants():
    assert growth_factor(np.array([0.0, 20.0, 40.0])).tolist() == [0.0, 1.0, 0.0]
    a = flat_world(temp=0.0)
    a.env_food[:] = 8.0
    rng = np.random.default_rng(2)
    for _ in range(10):
        grow_plants(a, rng, 100)
    assert a.env_food.sum() < 8.0 * a.env_food.size * 0.2


def test_trees_reseed_near_trees_and_stop_at_cover():
    a = flat_world(40, 40, biome=MEADOW)
    a.blocks[20, 20] = WOOD
    a.owner[20, 21] = 1
    a.env_material[21, 20] = LAVA
    rng = np.random.default_rng(3)
    for _ in range(200):
        grow_trees(a, rng, 400)
    wood = a.blocks == WOOD
    assert wood.sum() > 1
    assert a.blocks[20, 21] == 0 and a.blocks[21, 20] == 0
    assert wood.mean() <= ecosystem.TREE_COVER[MEADOW] + 0.01
    # Deserts never grow trees, even beside one.
    d = flat_world(10, 10, biome=DESERT)
    d.blocks[5, 5] = WOOD
    for _ in range(50):
        grow_trees(d, rng, 100)
    assert (d.blocks == WOOD).sum() == 1


def test_climate_cycles_keep_geography():
    world = WorldState(64, 64, seed=5)
    cold, hot = world.arrays.env_biome == TUNDRA, world.arrays.env_biome == DESERT
    gap = world.arrays.env_temp[hot].mean() - world.arrays.env_temp[cold].mean()
    for delta in (25.0, -25.0) * 4:
        apply_world_params(world, {"temp_delta": delta})
    assert np.allclose(world.arrays.env_temp, world.base_temp, atol=1e-4)
    assert abs(world.arrays.env_temp[hot].mean() - world.arrays.env_temp[cold].mean() - gap) < 1e-3
    # A field replaced from outside becomes the new base instead of being lost.
    world.arrays.env_temp[:] = 15.0
    apply_world_params(world, {"temp_delta": 2.0})
    assert np.allclose(world.arrays.env_temp, 17.0)


def test_params_are_bounded():
    world = WorldState(16, 16, seed=1)
    for bad in ("10", 1e9, True, None, -5):
        apply_world_params(world, {"plant_growth": bad, "tree_growth": bad})
    apply_world_params(world, {"plant_growth": 10 ** 9, "tree_growth": 10 ** 12})


def test_presets_choose_their_ecology():
    from cellgame.server.default_world_rules import on_epoch as default
    from cellgame.server.worlds import challenging, deep_dive, go, lush
    summary = {"mean_temp": 20.0}
    assert default(summary, 0)["plant_growth"] > 0 and default(summary, 0)["tree_growth"] > 0
    assert go.on_epoch(summary, 0)["tree_growth"] == 0
    assert deep_dive.on_epoch(summary, 0)["plant_growth"] == 0
    assert lush.on_epoch(summary, 0)["plant_growth"] > default(summary, 0)["plant_growth"]
    assert challenging.on_epoch(summary, 0)["plant_growth"] < default(summary, 0)["plant_growth"]


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"LIVING TERRAIN TEST PASSED ({len(tests)} checks)")
