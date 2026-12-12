"""Code macros: checks, the same decisions as flowcharts, and the macro process."""
import os
import random
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(ROOT))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from macro_flow_test import EMPTY, GUERRILLA, busy_world, cells_of, expect_error, random_macro

from cellgame.client.macro_code import MAX_CODE, check_code, flow_source, load_code, run_code, uses_target
from cellgame.client.macro_worker import MacroRunner, decide
from cellgame.client.macros import Context, builtin_macros, evaluate, validate_macro
from cellgame.client.orders import OrderBook, command_route
from cellgame.server.perception import gather_observation
from cellgame.server.world import WorldState
from cellgame.shared.manifest import build_manifest
from cellgame.shared.observation import expand_observation, to_legacy_batch

CHASE = """
def macro(cell, m):
    if m.weaker_enemy_near(cell):
        return m.attack(cell) or m.move_to_target(cell)
    if m.energy_below(cell, 5):
        return m.eat(cell) or m.wait()
    return m.move_to_target(cell)
"""


def test_checks():
    expect_error(lambda: check_code(""), "不能为空")
    expect_error(lambda: check_code("def macro(cell, m):\n  return (\n"), "第 2 行")
    expect_error(lambda: check_code("def other(cell, m):\n    pass\n"), "def macro")
    expect_error(lambda: check_code("def macro(cell):\n    pass\n"), "两个参数")
    expect_error(lambda: check_code("#" * (MAX_CODE + 1)), str(MAX_CODE))
    assert uses_target(CHASE)
    assert not uses_target("def macro(cell, m):\n    return m.eat(cell) or m.wait()\n")
    assert uses_target("def macro(cell, m):\n    return None if m.target else m.wait()\n")
    macro = validate_macro({"name": "追击", "key": "q", "code": CHASE})
    assert macro["code"] == CHASE and macro["key"] == "Q" and macro["needs_target"]
    expect_error(lambda: validate_macro({"name": "x", "code": CHASE, "steps": [{"do": "eat"}]}), "其中之一")
    expect_error(lambda: evaluate(macro, None, Context(None, {}, {})), "宏进程")
    book = OrderBook()
    coded = command_route("/api/macros/check", {"macro": GUERRILLA, "as": "code"}, book)["macro"]
    assert coded["name"] == "游击" and coded["key"] == "1" and coded["needs_target"] and "flow" not in coded
    assert "def macro(cell, m):" in coded["code"] and "m.attack(cell) or" in coded["code"]
    same = command_route("/api/macros/check", {"macro": coded, "as": "code"}, book)["macro"]
    assert same["code"] == coded["code"]
    expect_error(lambda: command_route("/api/macros/check", {"macro": coded, "as": "flow"}, book), "不能转回")
    # An empty flowchart becomes code that always hands back to the program.
    empty = validate_macro({"name": "空", "flow": {"start": None, "nodes": []}})
    assert "    return m.program()" in flow_source(empty) and load_code(flow_source(empty))


def test_code_decides_like_flow():
    rng = random.Random(11)
    macros = builtin_macros() + [random_macro(rng) for _ in range(120)]
    compared = moves = 0
    for seed in (1, 2, 3):
        cells, centres, constraints, tick = cells_of(busy_world(seed))
        for macro in macros:
            source = flow_source(macro)
            entry = load_code(source)
            assert uses_target(source) == macro["needs_target"], source
            for target in (None, (2, 2), (17, 9)):
                ctx = Context(target, centres, constraints, tick)
                for cell in cells:
                    expected, got = evaluate(macro, cell, ctx), run_code(entry, cell, ctx)
                    assert expected == got, (source, target, (cell.x, cell.y), expected, got)
                    compared += 1
                    moves += expected[0] == "act"
    assert compared > 10000 and moves > 1000, (compared, moves)
    print(f"  {compared} decisions compared, {moves} of them moves")


def one_cell_batch():
    world = WorldState(16, 16, seed=1)
    world.configure(build_manifest({"world": {"width": 16, "height": 16}}))
    world.place_cell(1, 3, 3, energy=50)
    world.refresh_entities()
    return to_legacy_batch(expand_observation(gather_observation(world, 1, world.manifest), world.manifest))


def test_errors_in_worker_function():
    batch = one_cell_batch()
    message = {"batch": batch, "centres": {}, "jobs": [[0, "a", None], [0, "b", None], [0, "c", None], [0, "d", [9, 3]]],
               "sources": {"a": "def macro(cell, m):\n    return 1 / 0\n",
                           "b": "def macro(cell, m):\n    return 'go'\n",
                           "c": "import no_such_module\ndef macro(cell, m):\n    pass\n",
                           "d": "def macro(cell, m):\n    return cell.move((1, 0)) if m.target else m.release()\n"}}
    entries = {"old": object()}
    reply = decide(entries, message)
    assert reply["decisions"][:3] == [("program",)] * 3
    assert reply["decisions"][3][0] == "act" and reply["decisions"][3][1][:4] == [3, 3, 4, 3]
    assert "ZeroDivisionError" in reply["errors"]["a"] and "str" in reply["errors"]["b"]
    assert "no_such_module" in reply["errors"]["c"] and "d" not in reply["errors"]
    assert set(entries) == {"a", "b", "c", "d"}     # unused macros are dropped


def test_runner_and_orders():
    batch = one_cell_batch()
    runner = MacroRunner(timeout=0.5)
    try:
        slow = "def macro(cell, m):\n    while True:\n        pass\n"
        quick = "def macro(cell, m):\n    return m.wait()\n"
        assert [tuple(d) for d in runner.run(batch, [[0, "q", None]], {"q": quick}, {})["decisions"]] == [("wait",)]
        started = time.monotonic()
        try:
            runner.run(batch, [[0, "s", None]], {"s": slow}, {})
            raise AssertionError("expected a timeout")
        except TimeoutError:
            pass
        assert time.monotonic() - started < 3 and runner.process is None
        reply = runner.run(batch, [[0, "q", None]], {"q": quick}, {})    # starts again
        assert [tuple(d) for d in reply["decisions"]] == [("wait",)]
    finally:
        runner.close()

    book = OrderBook()
    book.runner.timeout = 0.5
    try:
        book.apply(batch, EMPTY, False)
        book.select([[3, 3]])
        book.issue({"name": "东进", "code": "def macro(cell, m):\n    return cell.move((1, 0))\n"}, None)
        rows = book.apply(batch, EMPTY, False)
        assert len(rows) == 1 and (int(rows["src_x"][0]), int(rows["tgt_x"][0])) == (3, 4)
        book.issue({"name": "卡住", "code": slow}, None)
        assert len(book.apply(batch, EMPTY, False)) == 0
        snapshot = book.snapshot()
        assert snapshot["orders"] == [] and "已撤销" in snapshot["error"], snapshot
        book.issue({"name": "出错", "code": "def macro(cell, m):\n    return m.nope(cell)\n"}, None)
        book.apply(batch, EMPTY, False)
        assert "出错" in book.snapshot()["error"] and book.snapshot()["orders"]
    finally:
        book.close()


if __name__ == "__main__":
    test_checks()
    test_code_decides_like_flow()
    test_errors_in_worker_function()
    test_runner_and_orders()
    print("MACRO CODE TEST PASSED")
