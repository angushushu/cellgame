"""Wild animals: stocking, grazing, hunting both ways, breeding and the protocol layer."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cellgame.server import wildlife
from cellgame.server.kernel import resolve_tick
from cellgame.server.terrain import FOREST, LAVA, MEADOW, TUNDRA
from cellgame.server.wildlife import (DEER, MEAT, RABBIT, WOLF, POPULATION_CAP, box_sum, immigrate,
                                      population, seed_wildlife, step_wildlife)
from cellgame.server.world import WorldState
from cellgame.server.world_rules import apply_world_params
from cellgame.shared.manifest import build_manifest
from cellgame.shared.models import ARMOR_TYPE, INTENTION_DTYPE, Action, WorldArrays
from cellgame.shared.observation import DIED_ATTACK, EVENT_DIED, EVENT_RESULT, R_OK


def small_world(w=16, h=16):
    world = WorldState(w, h, 1)
    world.configure(build_manifest({"world": {"width": w, "height": h},
                                    "perception": {"model": "radius", "radius": 1}}))
    a = world.arrays
    a.env_material[:] = 0
    a.env_biome[:] = MEADOW
    a.env_temp[:] = 20.0
    a.env_food[:] = 0
    a.blocks[:] = 0
    return world


def put(world, kind, x, y, energy=20):
    world.arrays.fauna[y, x] = kind
    world.arrays.fauna_energy[y, x] = energy


def act(world, rows):
    """rows: (x, y, tx, ty, action) for player 1."""
    table = np.array([(x, y, tx, ty, action, 0, 0) for x, y, tx, ty, action in rows], dtype=INTENTION_DTYPE)
    return resolve_tick(world, {1: (table, np.ones(len(table), dtype=np.int32))})


def results(world):
    return [int(e["code"]) for e in world.events_for(1) if e["kind"] == EVENT_RESULT]


def test_stocking_is_reproducible_and_follows_home_biomes():
    a, b = WorldState(128, 128, 42), WorldState(128, 128, 42)
    for world in (a, b):
        world.seed_blocks(42)
        world.seed_wildlife(42)
    assert np.array_equal(a.arrays.fauna, b.arrays.fauna)
    counts = population(a.arrays)
    assert all(counts[name] > 0 for name in ("rabbit", "deer", "wolf")), counts
    fauna, biome = a.arrays.fauna, a.arrays.env_biome
    assert np.all(biome[fauna == RABBIT] == MEADOW)
    assert np.all(np.isin(biome[fauna == DEER], (FOREST, MEADOW)))
    assert np.all(np.isin(biome[fauna == WOLF], (FOREST, TUNDRA)))
    animals = fauna != 0
    assert not np.any(animals & (a.arrays.blocks != 0))
    assert not np.any(animals & (a.arrays.env_material >= LAVA))
    assert np.all(a.arrays.fauna_energy[animals] > 0)


def test_animals_block_moves_births_and_pushes():
    world = small_world()
    world.place_cell(1, 2, 2, energy=30)
    put(world, RABBIT, 3, 2)
    act(world, [(2, 2, 3, 2, Action.MOVE)])
    assert world.arrays.owner[2, 2] == 1 and results(world) != [R_OK]
    world = small_world()
    world.place_cell(1, 2, 2, energy=30)
    put(world, DEER, 3, 2)
    act(world, [(2, 2, 3, 2, Action.REPRODUCE)])
    assert int((world.arrays.owner != 0).sum()) == 1
    # A block cannot be pushed onto an animal.
    world = small_world()
    world.place_cell(1, 2, 2, energy=30)
    world.arrays.blocks[2, 3] = 2
    put(world, WOLF, 4, 2, energy=70)
    act(world, [(2, 2, 3, 2, Action.MOVE)])
    assert world.arrays.blocks[2, 3] == 2 and world.arrays.owner[2, 2] == 1
    try:
        world.place_cell(1, int(np.nonzero(world.arrays.fauna)[1][0]), int(np.nonzero(world.arrays.fauna)[0][0]))
    except ValueError:
        pass
    else:
        raise AssertionError("a founder cell must not be placed on an animal")


def test_a_strong_cell_hunts_and_eats_the_meat():
    world = small_world()
    world.place_cell(1, 2, 2, energy=20)
    put(world, DEER, 3, 2)
    counts = act(world, [(2, 2, 3, 2, Action.ATTACK)])
    assert counts["attack"] == 1 and results(world) == [R_OK]
    assert world.arrays.fauna[2, 3] == 0
    cost = world.constraints["attack_cost"]
    assert world.arrays.energy[2, 2] == 20 - cost + int(MEAT[DEER])
    assert world.last_rule_events[0]["type"] == "hunt" and world.last_rule_events[0]["animal"] == DEER
    # A cell no stronger than a wolf's toughness cannot take it down.
    world = small_world()
    world.place_cell(1, 2, 2, energy=8)
    put(world, WOLF, 3, 2, energy=70)
    assert act(world, [(2, 2, 3, 2, Action.ATTACK)])["attack"] == 0
    assert np.count_nonzero(world.arrays.fauna == WOLF) == 1


def test_grazers_eat_wander_on_open_ground_and_flee_wolves():
    world = small_world(16, 16)
    a = world.arrays
    a.env_food[:] = 4.0
    a.env_material[5, :] = LAVA
    a.blocks[:, 8] = 2
    put(world, RABBIT, 2, 2, energy=10)
    put(world, DEER, 12, 12, energy=10)
    rng = np.random.default_rng(3)
    start = a.env_food.sum()
    for _ in range(40):
        step_wildlife(a, rng)
        animals = a.fauna != 0
        assert not np.any(animals & ((a.env_material >= LAVA) | (a.blocks != 0)))
    assert a.env_food.sum() < start
    # A rabbit next to a wolf steps away when it can.
    world = small_world(16, 16)
    put(world, RABBIT, 4, 4, energy=10)
    put(world, WOLF, 0, 0, energy=70)   # sated wolves do not pounce
    world.arrays.fauna_energy[0, 0] = 79
    put(world, WOLF, 5, 4, energy=79)
    step_wildlife(world.arrays, np.random.default_rng(0))
    ys, xs = np.nonzero(world.arrays.fauna == RABBIT)
    assert len(xs) == 1 and xs[0] < 4


def test_wolves_prey_on_grazers_and_bite_lone_cells():
    world = small_world()
    put(world, WOLF, 4, 4, energy=10)
    put(world, RABBIT, 6, 4, energy=10)
    report = step_wildlife(world.arrays, np.random.default_rng(1))
    assert report.preyed == 1 and np.count_nonzero(world.arrays.fauna == RABBIT) == 0
    # A hungry wolf with no prey bites a lone cell; a drained cell dies attacked.
    world = small_world()
    world.manifest["observation"]["version"] = 2
    put(world, WOLF, 4, 4, energy=10)
    world.place_cell(1, 5, 4, energy=3)
    world.ecology()
    assert world.arrays.owner[4, 5] == 0
    died = [e for e in world.events_for(1) if e["kind"] == EVENT_DIED]
    assert died and int(died[0]["code"]) == DIED_ATTACK
    # Armoured and bonded cells are left alone.
    for protect in ("armor", "bond"):
        world = small_world()
        put(world, WOLF, 4, 4, energy=10)
        world.place_cell(1, 5, 4, energy=30)
        world.place_cell(1, 6, 4, energy=30)
        if protect == "armor":
            world.arrays.cell_type[4, 5] = ARMOR_TYPE
            world.arrays.cell_type[4, 6] = ARMOR_TYPE
        else:
            world._set_bond(5, 4, 6, 4, True)
        report = step_wildlife(world.arrays, np.random.default_rng(2))
        assert report.bites == [] and world.arrays.energy[4, 5] == 30


def test_starvation_frost_and_carcasses():
    world = small_world()
    put(world, DEER, 4, 4, energy=2)
    world.arrays.env_temp[:] = -5.0     # frost: grazers burn an extra point
    step_wildlife(world.arrays, np.random.default_rng(0))
    assert np.count_nonzero(world.arrays.fauna) == 0
    assert world.arrays.env_food.sum() == wildlife.CARCASS_FOOD[DEER]


def test_breeding_stops_at_the_population_cap():
    world = small_world(40, 40)
    a = world.arrays
    a.env_food[:] = 50.0
    cap = int(POPULATION_CAP[RABBIT] * 40 * 40)
    for k in range(cap):
        put(world, RABBIT, 2 * (k % 20), 2 * (k // 20), energy=29)
    rng = np.random.default_rng(5)
    for _ in range(30):
        step_wildlife(a, rng)
        assert np.count_nonzero(a.fauna == RABBIT) <= cap
    world = small_world(40, 40)
    world.arrays.env_food[:] = 50.0
    put(world, RABBIT, 20, 20, energy=29)
    put(world, RABBIT, 10, 10, energy=29)
    rng = np.random.default_rng(6)
    born = sum(step_wildlife(world.arrays, rng).born for _ in range(40))
    assert born > 0


def test_migrants_return_and_presets_choose_wildlife():
    world = WorldState(96, 96, 7)
    apply_world_params(world, {"wildlife": 3})
    counts = population(world.arrays)
    assert 0 < sum(counts.values()) <= 9, counts
    for bad in (-5, "9", None, 2.5, True):
        apply_world_params(world, {"wildlife": bad})
    apply_world_params(world, {"wildlife": 10 ** 9})
    assert immigrate(WorldArrays(4, 4), np.random.default_rng(0), 5) == 0
    from cellgame.server.default_world_rules import on_epoch as default
    from cellgame.server.worlds import go
    assert default({"mean_temp": 20.0}, 0)["wildlife"] > 0
    assert go.on_epoch({"mean_temp": 20.0}, 0)["wildlife"] == 0 and go.GENERATE_WILDLIFE is False
    assert "animals" in world.summary()


def test_fauna_travels_in_observations_deltas_and_replays():
    from cellgame.server.perception import gather_observation
    from cellgame.shared.contract import describe_contract
    from cellgame.shared.observation import observation_to_json, validate_observation
    manifest = build_manifest({"world": {"width": 16, "height": 16}, "perception": {"model": "radius", "radius": 2}})
    world = small_world()
    world.configure(manifest)
    world.place_cell(1, 4, 4, energy=20)
    world.delta_since_last_sent()
    put(world, WOLF, 5, 5, energy=70)
    obs = gather_observation(world, 1, manifest)
    validate_observation(obs, manifest)
    tiles = obs["tiles"]
    seen = {(int(t["x"]), int(t["y"])): int(f) for t, f in zip(tiles, obs["fauna"])}
    assert seen[(5, 5)] == WOLF and observation_to_json(obs)["fauna"].count(WOLF) == 1
    assert "fauna" in describe_contract()["extensions"]
    delta = world.delta_since_last_sent()
    assert np.array_equal(delta["environment"]["fauna"], world.arrays.fauna)
    copy = world.arrays.copy()
    assert copy.fauna_energy[5, 5] == 70 and "fauna" in world.arrays.to_dict()


def test_box_sum_counts_a_square_neighbourhood():
    mask = np.zeros((7, 7), dtype=bool)
    mask[3, 3] = True
    counts = box_sum(mask, 2)
    assert counts[1, 1] == 1 and counts[0, 0] == 0 and counts.sum() == 25


def test_a_full_world_keeps_every_kind_alive():
    from cellgame.server.default_world_rules import on_epoch
    world = WorldState(128, 128, 42)
    world.seed_blocks(42)
    world.seed_wildlife(42)
    total = 128 * 128
    for tick in range(1, 301):
        world.tick = tick
        world.ecology()
        if tick % 10 == 0:
            apply_world_params(world, on_epoch(world.summary(), tick))
    counts = population(world.arrays)
    assert counts["rabbit"] > 0 and counts["deer"] > 0 and counts["wolf"] > 0, counts
    assert counts["rabbit"] <= int(POPULATION_CAP[RABBIT] * total) + 3 * 4


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"WILDLIFE TEST PASSED ({len(tests)} checks)")
