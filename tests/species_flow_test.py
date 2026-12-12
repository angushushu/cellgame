"""Species flowcharts: every old composer configuration, converted to a
flowchart and generated as code, decides exactly like the composer did."""
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cellgame.client.executor import to_intentions
from cellgame.server.world import WorldState
from cellgame.server.world_rules import apply_world_params
from cellgame.shared.arbiter import arbitrate
from cellgame.species.composer import BEHAVIORS, FORMATIONS, PRESETS, decide_with_config, validate_config
from cellgame.species.flow_design import (ACTIONS, CONDITIONS, DEFAULT_DESIGN, as_design, config_to_design,
                                          design_source, presets, validate_design)
from cellgame.species.runtime import load_rule

TICKS = 60
LINE = [[0, 0], [1, 0], [2, 0], [1, 1]]


def busy_world(seed: int, size: int = 40) -> WorldState:
    world = WorldState(size, size, seed=seed)
    for pid in (1, 2, 3):
        world.spawn_player(pid, pid, count=16, seed=pid + seed)
    ys, xs = np.where(world.arrays.owner == 1)
    for x, y in zip(xs[:6], ys[:6]):
        for dx, dy in ((1, 0), (0, 1)):
            nx, ny = x + dx, y + dy
            if nx < size and ny < size and world.arrays.owner[ny, nx] == 1:
                world._set_bond(int(x), int(y), int(nx), int(ny), True)
    return world


def random_config(rng: random.Random) -> dict:
    while True:
        order = list(BEHAVIORS)
        rng.shuffle(order)
        formation = rng.choice(["free", "free", "spider", "cross", "custom"])
        release = formation == "free" and rng.random() < .2
        config = {
            "enabled": {b: rng.random() < .7 for b in BEHAVIORS}, "order": order,
            "eat_below": rng.randint(1, 40), "reproduce_at": rng.randint(10, 40), "move_above": rng.randint(2, 30),
            "move_style": rng.choice(["food", "wander"]),
            "bond_newborn": not release and rng.random() < .5, "bond_neighbors": not release and rng.random() < .3,
            "release_bonds": release, "share_energy": rng.random() < .5,
            "share_below": rng.randint(2, 30), "share_amount": rng.randint(1, 20), "group_move": rng.random() < .5,
            "formation": formation, "formation_shape": LINE if formation == "custom" else [],
            "budding": rng.random() < .6, "collective": rng.random() < .4,
        }
        try:
            return validate_config(config)
        except ValueError:
            continue


def flow_decider(config: dict):
    namespace: dict = {}
    exec(compile(design_source(config_to_design(config)), "<flow>", "exec"), namespace)
    rule = load_rule_from(namespace)
    return rule


def load_rule_from(namespace: dict):
    decide = namespace["decide"]
    return lambda c, n, e, k, t: decide(c, n, e, k, t)


def compare_in_world(configs: dict, seed: int) -> tuple[int, int]:
    """Run a world with the composer; at every tick the flow version of each
    species must choose the same rows. Returns (decisions, non-wait rows)."""
    world = busy_world(seed)
    flows = {pid: flow_decider(config) for pid, config in configs.items()}
    decisions = active = 0
    for _ in range(TICKS):
        intents, pids = [], []
        for pid, config in configs.items():
            b = world.gather_sense(pid)
            args = (b["cells"], b["neighborhood"], b["env"], b["constraints"], b["tick"])
            old = decide_with_config(config, *args)
            new = flows[pid](*args)
            assert np.array_equal(old, new), (seed, pid, b["tick"], config)
            decisions += len(old)
            active += int((old[:, 4] != 0).sum()) if len(old) else 0
            rows = to_intentions(old, b["cells"])
            if len(rows):
                intents.append(rows)
                pids.append(np.full(len(rows), pid, dtype=np.int32))
        if intents:
            resolved = arbitrate(np.concatenate(intents), world, world.constraints,
                                 tick=world.tick, player_ids=np.concatenate(pids))
            if len(resolved):
                world.apply_intentions(resolved, world.arrays.owner[resolved["src_y"], resolved["src_x"]])
        world.ecology()
        world.organisms.update(world.arrays, world.tick)
        if world.tick % 10 == 0:
            apply_world_params(world, {"food_regrow": 300, "food_regrow_near_cells": 30})
        world.tick += 1
    return decisions, active


def test_presets_and_random_configs_decide_the_same():
    names = list(PRESETS)
    total = moves = 0
    for i in range(0, len(names), 3):
        group = {pid + 1: PRESETS[name] for pid, name in enumerate(names[i:i + 3])}
        d, m = compare_in_world(group, seed=i + 1)
        total, moves = total + d, moves + m
    rng = random.Random(7)
    for seed in range(12):
        d, m = compare_in_world({pid: random_config(rng) for pid in (1, 2, 3)}, seed=100 + seed)
        total, moves = total + d, moves + m
    assert total > 20000 and moves > 5000, (total, moves)
    print(f"  {total} decisions compared, {moves} of them actions")


def test_generated_code_loads_and_reads_well():
    source = design_source(DEFAULT_DESIGN)
    assert "def species_flow(cell, b):" in source and "decide = species_program(species_flow, SETTINGS)" in source
    assert "# 判断：能量低于 20" in source and "b.eat(cell) or" in source
    rule = load_rule(source)   # the lab's real loader
    world = busy_world(3)
    b = world.gather_sense(1)
    rows = rule(b["cells"], b["neighborhood"], b["env"], b["constraints"], b["tick"], None)
    assert len(rows) == len(b["cells"])
    # A negated question, an exit with no arrow, an unreachable box.
    design = {"flow": {"start": "q", "nodes": [
        {"id": "q", "if": "food_here", "not": True, "yes": "m"},
        {"id": "m", "do": "wander", "value": 2},
        {"id": "lost", "do": "eat"}]}, "settings": {"collective": True}}
    source = design_source(design)
    assert "if not b.food_here(cell):" in source and "return b.wait(cell)" in source
    assert "b.wander(cell, 2) or b.wait(cell)" in source and "lost" not in source
    load_rule(source)
    empty = design_source({"flow": {"start": None, "nodes": []}})
    assert "return b.wait(cell)" in empty
    load_rule(empty)


def test_checks():
    bad = [
        ({"flow": {"start": "a", "nodes": [{"id": "a", "do": "move_to_target"}]}}, "未知动作"),
        ({"flow": {"start": "a", "nodes": [{"id": "a", "do": "reproduce", "value": "x"}]}}, "数值"),
        ({"flow": {"start": "a", "nodes": [{"id": "a", "do": "eat", "value": 3}]}}, "不带数值"),
        ({"flow": {"start": "a", "nodes": [{"id": "a", "if": "food_here", "yes": "a"}]}}, "回路"),
        ({"flow": {"start": None, "nodes": []}, "settings": {"formation": "blob"}}, "形态"),
        ({"flow": {"start": None, "nodes": []}, "settings": {"formation": "custom", "formation_shape": [[0, 0], [2, 2]]}}, "连在一起"),
        ({"flow": {"start": None, "nodes": []}, "settings": {"budding": 1}}, "开关"),
        ({"flow": {"start": None, "nodes": []}, "extra": 1}, "物种流程图"),
        ({"settings": {}}, "物种流程图"),
    ]
    for raw, message in bad:
        try:
            validate_design(raw)
        except ValueError as e:
            assert message in str(e), (raw, e)
        else:
            raise AssertionError(raw)
    wait = validate_design({"flow": {"start": "w", "nodes": [{"id": "w", "do": "wait", "else": "w2"},
                                                            {"id": "w2", "do": "eat"}]}})
    assert "else" not in wait["flow"]["nodes"][0], "wait always happens"
    assert as_design(PRESETS["hunter"]) == config_to_design(PRESETS["hunter"])
    table = presets()
    assert list(table) == ["balanced", "forager", "hunter", "guardian", "spider", "cross", "swarm"]
    assert table["spider"]["design"]["settings"]["formation"] == "spider"
    assert set(CONDITIONS) >= {"food_here", "energy_below", "partner_hungry"} and "wait" in ACTIONS
    hunter = [n["do"] if "do" in n else n["if"] for n in table["hunter"]["design"]["flow"]["nodes"]]
    assert hunter == ["attack", "energy_below", "eat", "reproduce", "break_block", "move_to_food", "wait"], hunter
    assert set(FORMATIONS) <= {"spider", "cross"}


if __name__ == "__main__":
    test_checks()
    test_generated_code_loads_and_reads_well()
    test_presets_and_random_configs_decide_the_same()
    print("SPECIES FLOW TEST PASSED")
