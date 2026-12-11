"""Spawn rules (server.properties spawn-mode, spawn-distance, spawn-x/y, spawn-radius)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from cellgame.server.settings import SPEED_TICK_MS, resolve_server_settings
from cellgame.server.spawning import SpawnRules, choose_center
from cellgame.server.world import WorldState

SIZE = 256


def grid_with_species_at(x, y, owner=1, half=3):
    grid = np.zeros((SIZE, SIZE), dtype=np.int32)
    grid[y - half:y + half + 1, x - half:x + half + 1] = owner
    return grid


def nearest_cell(grid, x, y, player_id):
    ys, xs = np.where((grid != 0) & (grid != player_id))
    return float(np.min(np.hypot(xs - x, ys - y)))


def test_near_lands_about_the_requested_distance_away():
    grid = grid_with_species_at(60, 60)
    for distance in (20, 40, 80):
        for seed in range(5):
            x, y = choose_center(grid, 2, SpawnRules("near", distance=distance), np.random.default_rng(seed))
            assert abs(nearest_cell(grid, x, y, 2) - distance) <= 12, (distance, seed, x, y)


def test_spread_goes_far_and_point_stays_inside_its_radius():
    grid = grid_with_species_at(60, 60)
    x, y = choose_center(grid, 2, SpawnRules("spread"), np.random.default_rng(1))
    assert nearest_cell(grid, x, y, 2) > 120
    rules = SpawnRules("point", point=(200, 40), radius=10)
    for seed in range(8):
        x, y = choose_center(grid, 2, rules, np.random.default_rng(seed))
        assert np.hypot(x - 200, y - 40) <= 10.5, (x, y)
    x, y = choose_center(grid, 2, SpawnRules("point", point=None, radius=0), np.random.default_rng(3))
    assert (x, y) == (SIZE // 2, SIZE // 2), "an empty spawn point is the map centre"


def test_random_ignores_other_species_and_stays_on_the_map():
    grid = grid_with_species_at(60, 60)
    seen = {choose_center(grid, 2, SpawnRules("random"), np.random.default_rng(seed)) for seed in range(20)}
    assert len(seen) > 15 and all(0 <= x < SIZE and 0 <= y < SIZE for x, y in seen)


def test_world_uses_its_spawn_rules_so_species_meet():
    world = WorldState(SIZE, SIZE, seed=4)
    world.spawn_rules = SpawnRules("near", distance=30)
    assert world.spawn_player(1, 1, seed=11) == 20
    assert world.spawn_player(2, 2, seed=12) == 20
    ys, xs = np.where(world.arrays.owner == 2)
    cx, cy = int(np.mean(xs)), int(np.mean(ys))
    assert 12 <= nearest_cell(world.arrays.owner, cx, cy, 2) <= 45


def test_speed_settings():
    class Args:
        pass
    def resolved(props, **cli):
        args = Args()
        for key, value in cli.items():
            setattr(args, key, value)
        settings = resolve_server_settings(args, props, ".")
        return settings["game_speed"], settings["tick_ms"]
    assert resolved({}) == ("normal", SPEED_TICK_MS["normal"])
    assert resolved({"game-speed": "fast", "tick-ms": 3000}) == ("fast", 500), "tick-ms is only for custom"
    assert resolved({"game-speed": "custom", "tick-ms": 750}) == ("custom", 750)
    assert resolved({"game-speed": "custom"}) == ("custom", 1000)
    assert resolved({"tick-ms": 3000}) == ("custom", 3000), "older files keep their tick-ms"
    assert resolved({"game-speed": "slow"}, tick_ms=300) == ("custom", 300), "--tick-ms wins"
    assert resolved({"tick-ms": 300}, game_speed="fast") == ("fast", 500)


def main():
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("SPAWN TEST PASSED")


if __name__ == "__main__":
    main()
