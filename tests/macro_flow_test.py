"""Flowchart macros: checks, and the same decisions as the step form."""
import json
import os
import random
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(ROOT))

from cellgame.client.macros import (ACTIONS, CONDITIONS, MAX_NODES, Context, builtin_macros, evaluate,
                                    reachable, steps_to_flow, validate_macro)
from cellgame.client.orders import OrderBook, command_route
from cellgame.server.perception import gather_observation
from cellgame.server.world import WorldState
from cellgame.shared.manifest import build_manifest
from cellgame.shared.models import ARMOR_TYPE, INTENTION_DTYPE
from cellgame.shared.observation import expand_observation, to_legacy_batch
from cellgame.species.simple import Cell
from cellgame.species.units import _per_cell_views

EMPTY = np.empty((0,), dtype=INTENTION_DTYPE)
GUERRILLA = {"name": "游击", "key": "1", "flow": {"start": "a", "nodes": [
    {"id": "a", "if": "weaker_enemy_near", "yes": "b", "no": "c", "x": 0, "y": 80},
    {"id": "b", "do": "attack", "else": "c", "x": -100.4, "y": 180},
    {"id": "c", "do": "move_to_target"}]}}


def expect_error(fn, text):
    try:
        fn()
    except ValueError as exc:
        assert text in str(exc), exc
        return
    raise AssertionError(f"expected ValueError containing {text!r}")


def flow_macro(nodes, start="a"):
    return {"name": "x", "flow": {"start": start, "nodes": nodes}}


def test_checks():
    macro = validate_macro(GUERRILLA)
    assert macro["needs_target"] and macro["flow"]["nodes"][1]["x"] == -100   # positions are rounded
    assert reachable(macro["flow"]) == ["a", "b", "c"]
    assert validate_macro(json.loads(json.dumps(macro)))["flow"] == macro["flow"]
    # A box nothing points at does not make the macro need a target.
    lone = validate_macro(flow_macro([{"id": "a", "do": "eat"},
                                      {"id": "z", "do": "move_to_target"}]))
    assert not lone["needs_target"] and reachable(lone["flow"]) == ["a"]
    # wait / program / release always happen, so their "else" is dropped.
    assert "else" not in validate_macro(flow_macro([{"id": "a", "do": "wait", "else": "b"},
                                                    {"id": "b", "do": "eat"}]))["flow"]["nodes"][0]
    empty = validate_macro({"name": "空", "flow": {"start": None, "nodes": []}})
    assert empty["flow"] == {"start": None, "nodes": []} and not empty["needs_target"]
    expect_error(lambda: validate_macro(flow_macro([{"id": "a", "if": "enemy_near", "yes": "b"},
                                                    {"id": "b", "do": "eat", "else": "a"}])), "回路")
    expect_error(lambda: validate_macro(flow_macro([{"id": "a", "do": "eat", "else": "a"}])), "回路")
    expect_error(lambda: validate_macro(flow_macro([{"id": "a", "do": "eat", "else": "q"}])), "不存在")
    expect_error(lambda: validate_macro(flow_macro([{"id": "a", "do": "eat"}], start="q")), "不存在")
    expect_error(lambda: validate_macro(flow_macro([{"id": "a", "do": "eat"}, {"id": "a", "do": "wait"}])), "重复")
    expect_error(lambda: validate_macro(flow_macro([{"id": "a", "do": "eat", "if": "food_here"}])), "判断")
    expect_error(lambda: validate_macro(flow_macro([{"id": "a", "do": "fly"}])), "未知动作")
    expect_error(lambda: validate_macro(flow_macro([{"id": "a", "if": "energy_below", "value": 9999}])), "0–1000")
    expect_error(lambda: validate_macro(flow_macro([{"id": "a", "do": "eat", "yes": "a"}])), "多余")
    expect_error(lambda: validate_macro(flow_macro([{"id": "a b", "do": "eat"}])), "id")
    expect_error(lambda: validate_macro(flow_macro([{"id": "a", "do": "eat", "x": "left"}])), "位置")
    expect_error(lambda: validate_macro(flow_macro([{"id": f"n{i}", "do": "eat"} for i in range(MAX_NODES + 1)])),
                 str(MAX_NODES))
    expect_error(lambda: validate_macro({"name": "x", "steps": [{"do": "eat"}], "flow": {"nodes": []}}), "其中之一")
    expect_error(lambda: validate_macro({"name": "x"}), "其中之一")
    # A long chain is fine (no recursion limit).
    chain = [{"id": f"n{i}", "if": "food_here", "no": f"n{i + 1}"} for i in range(MAX_NODES - 1)]
    validate_macro(flow_macro(chain + [{"id": f"n{MAX_NODES - 1}", "do": "eat"}], start="n0"))


def test_check_route_converts_steps():
    book = OrderBook()
    move = next(m for m in builtin_macros() if m["id"] == "move")
    converted = command_route("/api/macros/check", {"macro": move, "as": "flow"}, book)["macro"]
    assert "steps" not in converted and converted["name"] == "移动" and converted["key"] == "M"
    assert converted["needs_target"] and len(converted["flow"]["nodes"]) == 11
    again = command_route("/api/macros/check", {"macro": converted, "as": "flow"}, book)["macro"]
    assert again["flow"] == converted["flow"]          # already a flowchart: unchanged
    expect_error(lambda: command_route("/api/macros/check", {"macro": move, "as": "chart"}, book), "as")
    # An order can be given with a flowchart macro.
    world = WorldState(16, 16, seed=1)
    world.configure(build_manifest({"world": {"width": 16, "height": 16}}))
    world.place_cell(1, 3, 3, energy=50)
    world.refresh_entities()
    book.apply(to_legacy_batch(expand_observation(gather_observation(world, 1, world.manifest), world.manifest)),
               EMPTY, False)
    book.select([[3, 3]])
    assert book.issue(GUERRILLA, [10, 3])["orders"][0]["name"] == "游击"


def busy_world(seed):
    """Own cells in every state the conditions can tell apart."""
    rng = random.Random(seed)
    size = 20
    world = WorldState(size, size, seed=seed)
    world.configure(build_manifest({"world": {"width": size, "height": size}}))
    world.arrays.env_food[:] = 0
    for _ in range(60):
        world.arrays.env_food[rng.randrange(size), rng.randrange(size)] = rng.choice((0, 2, 9, 30))
    placed = []
    for _ in range(70):
        x, y = rng.randrange(1, size - 1), rng.randrange(1, size - 1)
        if world.arrays.owner[y, x]:
            continue
        world.place_cell(rng.choice((1, 1, 2)), x, y, energy=rng.choice((1, 3, 5, 9, 12, 25, 70)))
        placed.append((x, y))
    for x, y in placed:
        if world.arrays.owner[y, x] == 1 and rng.random() < .25:
            world.arrays.cell_type[y, x] = ARMOR_TYPE
        nx, ny = x + 1, y
        if (nx, ny) in placed and world.arrays.owner[y, x] == world.arrays.owner[ny, nx] and rng.random() < .5:
            world._set_bond(x, y, nx, ny, True)
    world.refresh_entities()
    return world


def cells_of(world, pid=1):
    observation = expand_observation(gather_observation(world, pid, world.manifest), world.manifest)
    batch = to_legacy_batch(observation)
    cells = np.asarray(batch["cells"])
    views = _per_cell_views(observation, len(cells))
    constraints, tick = batch.get("constraints") or {}, int(batch.get("tick", 0))
    neighborhood, env = np.asarray(batch["neighborhood"]), np.asarray(batch["env"])
    centres = OrderBook._centres(observation)
    return [Cell(cells[i], neighborhood[i], env[i], constraints, tick, **views[i]) for i in range(len(cells))], \
        centres, constraints, tick


def random_macro(rng):
    conditions, actions = list(CONDITIONS), list(ACTIONS)
    steps = []
    for _ in range(rng.randint(1, 8)):
        when = []
        for name in rng.sample(conditions, rng.randint(0, 3)):
            spec, cond = CONDITIONS[name], {"if": name}
            if spec.value:
                cond["value"] = rng.choice((0, 1, 3, 8, 20, spec.value[0]))
            if rng.random() < .3:
                cond["not"] = True
            when.append(cond)
        steps.append({"when": when, "do": rng.choice(actions)})
    return validate_macro({"name": "随机", "steps": steps})


def test_flow_decides_like_steps():
    rng = random.Random(7)
    macros = builtin_macros() + [random_macro(rng) for _ in range(150)]
    compared = differing_cells = 0
    for seed in (1, 2, 3):
        world = busy_world(seed)
        cells, centres, constraints, tick = cells_of(world)
        assert len(cells) > 15, len(cells)
        for macro in macros:
            flow = validate_macro({"name": macro["name"], "flow": steps_to_flow(macro)})
            assert flow["needs_target"] == macro["needs_target"]
            for target in (None, (2, 2), (17, 9), (10, 10)):
                ctx = Context(target, centres, constraints, tick)
                for cell in cells:
                    expected, got = evaluate(macro, cell, ctx), evaluate(flow, cell, ctx)
                    assert expected == got, (macro, target, (cell.x, cell.y), expected, got)
                    compared += 1
                    differing_cells += expected[0] == "act"
    assert compared > 10000 and differing_cells > 1000, (compared, differing_cells)
    print(f"  {compared} decisions compared, {differing_cells} of them moves")


def test_flow_branches():
    """A real branch: the "no" side runs something the "yes" side never reaches."""
    world = busy_world(4)
    cells, centres, constraints, tick = cells_of(world)
    split = validate_macro(flow_macro([
        {"id": "a", "if": "energy_below", "value": 6, "yes": "b", "no": "c"},
        {"id": "b", "do": "wait"},
        {"id": "c", "do": "release"}]))
    ctx = Context(None, centres, constraints, tick)
    for cell in cells:
        assert evaluate(split, cell, ctx) == (("wait",) if cell.energy < 6 else ("release",))
    # A missing arrow hands the cell to the species program.
    dangling = validate_macro(flow_macro([{"id": "a", "if": "energy_below", "value": 6, "yes": "b"},
                                          {"id": "b", "do": "wait"}]))
    for cell in cells:
        assert evaluate(dangling, cell, ctx) == (("wait",) if cell.energy < 6 else ("program",))


if __name__ == "__main__":
    test_checks()
    test_check_route_converts_steps()
    test_flow_decides_like_steps()
    test_flow_branches()
    print("MACRO FLOW TEST PASSED")
