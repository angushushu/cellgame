"""Real-time command: macro checks, the order book on a real world, and a live lab."""
import json
import os
import subprocess
import sys
import time
import urllib.request

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(ROOT))

from cellgame.client.macros import BUILTIN_MACROS, builtin_macros, validate_macro, vocabulary
from cellgame.client.orders import OrderBook, command_route
from cellgame.server.kernel import resolve_tick
from cellgame.server.perception import gather_observation
from cellgame.server.world import WorldState
from cellgame.shared.manifest import build_manifest
from cellgame.shared.models import INTENTION_DTYPE, Action
from cellgame.shared.observation import expand_observation, to_legacy_batch

WS_PORT, SERVER_HTTP, CLIENT_HTTP = 19665, 19666, 19667
MACROS = {m["id"]: m for m in builtin_macros()}
EMPTY = np.empty((0,), dtype=INTENTION_DTYPE)


def expect_error(fn, text):
    try:
        fn()
    except ValueError as exc:
        assert text in str(exc), exc
        return
    raise AssertionError(f"expected ValueError containing {text!r}")


def test_macro_checks():
    assert [m["key"] for m in builtin_macros()] == ["M", "A", "F", "G", "H", "R"]
    assert MACROS["move"]["needs_target"] and not MACROS["hold"]["needs_target"]
    words = vocabulary()
    assert {"at_target", "energy_below"} <= {c["id"] for c in words["conditions"]}
    assert next(c for c in words["conditions"] if c["id"] == "energy_below")["value"]["max"] == 1000
    custom = validate_macro({"name": " 冲锋 ", "key": "1", "steps": [{"when": [{"if": "energy_below"}], "do": "eat"},
                                                                      {"do": "move_to_target"}]})
    assert custom["name"] == "冲锋" and custom["steps"][0]["when"][0]["value"] == 10 and custom["needs_target"]
    expect_error(lambda: validate_macro({"name": "x", "steps": [{"do": "fly"}]}), "未知动作")
    expect_error(lambda: validate_macro({"name": "x", "steps": [{"when": [{"if": "rain"}], "do": "eat"}]}), "未知条件")
    expect_error(lambda: validate_macro({"name": "x", "steps": [{"when": [{"if": "energy_below", "value": -1}], "do": "eat"}]}), "0–1000")
    expect_error(lambda: validate_macro({"name": "x", "steps": [{"when": [{"if": "food_here", "value": 3}], "do": "eat"}]}), "不带数值")
    expect_error(lambda: validate_macro({"name": "x", "key": "S", "steps": [{"do": "eat"}]}), "快捷键")
    expect_error(lambda: validate_macro({"name": "x", "steps": [{"do": "eat"}] * 17}), "1–16")
    expect_error(lambda: validate_macro({"name": "", "steps": [{"do": "eat"}]}), "名字")
    for raw in BUILTIN_MACROS:   # the built-ins survive a JSON round trip unchanged
        assert validate_macro(json.loads(json.dumps(raw)))["steps"] == validate_macro(raw)["steps"]


def make_world(size=24):
    world = WorldState(size, size, seed=1)
    world.arrays.env_food[:] = 0
    world.configure(build_manifest({"world": {"width": size, "height": size}}))
    return world


def batch_for(world, pid, legacy=False):
    """What a client receives for one tick: a v2 observation, or a classic
    sense batch with the local observation attached (as the 0.2 server sends)."""
    world.refresh_entities()   # the simulation reconciles entity ids before observing
    observation = expand_observation(gather_observation(world, pid, world.manifest), world.manifest)
    if not legacy:
        return to_legacy_batch(observation)
    batch = world.gather_sense(pid)
    batch["observation"] = observation
    return batch


def step(world, book, pid=1, program=EMPTY, reflex=False, legacy=False):
    intents = book.apply(batch_for(world, pid, legacy), program, reflex)
    resolve_tick(world, {pid: (intents, np.full(len(intents), pid, np.int32))})
    return intents


def own_cells(world, pid=1):
    ys, xs = np.nonzero(world.arrays.owner == pid)
    return sorted(zip(xs.tolist(), ys.tolist()))


def test_move_order_reaches_target_and_releases():
    for legacy in (False, True):
        world, book = make_world(), OrderBook()
        for x, y in ((3, 5), (4, 5), (3, 6)):
            world.place_cell(1, x, y, energy=60)
        step(world, book, legacy=legacy)          # the book learns where the cells are
        book.select([[3, 5], [4, 5]])
        snapshot = book.issue(MACROS["move"], [16, 5])
        assert snapshot["selection"]["count"] == 2 and snapshot["orders"][0]["count"] == 2
        for _ in range(14):
            step(world, book, legacy=legacy)
        cells = own_cells(world)
        assert (3, 6) in cells, cells                       # the unselected cell did not move
        assert sum(1 for x, y in cells if x >= 14) == 2, cells
        assert not book.active, "orders end when every cell has arrived"
        assert book.snapshot()["selection"]["count"] == 2   # the selection followed the cells


def test_attack_order_and_program_override():
    world, book = make_world(), OrderBook()
    world.place_cell(1, 10, 10, energy=40)
    world.place_cell(1, 2, 2, energy=40)
    world.place_cell(2, 11, 10, energy=4)
    step(world, book)
    book.select([[10, 10]])
    book.issue(MACROS["attack"], [11, 10])
    program = np.zeros(2, dtype=INTENTION_DTYPE)
    program[0] = (10, 10, 10, 10, int(Action.EAT), 0, 0)
    program[1] = (2, 2, 2, 2, int(Action.EAT), 0, 0)
    rows = book.apply(batch_for(world, 1), program, False)
    by_source = {(int(r["src_x"]), int(r["src_y"])): r for r in rows}
    assert int(by_source[(10, 10)]["action"]) == int(Action.ATTACK) and int(by_source[(10, 10)]["tgt_x"]) == 11
    assert int(by_source[(2, 2)]["action"]) == int(Action.EAT), "cells without an order keep the program"
    assert len(rows) == 2


def bonded_square(world, pid, x0, y0, energy=40):
    ids = {(x, y): world.place_cell(pid, x, y, energy=energy) for y in (y0, y0 + 1) for x in (x0, x0 + 1)}
    for x, y in ids:
        for dx, dy in ((1, 0), (0, 1), (1, 1), (-1, 1)):
            if (x + dx, y + dy) in ids:
                world._set_bond(x, y, x + dx, y + dy, True)
    return ids


def test_entity_selection_moves_as_a_group():
    world, book = make_world(), OrderBook()
    bonded_square(world, 1, 4, 10)
    world.place_cell(1, 4, 14, energy=40)
    step(world, book)
    snapshot = book.select([[4, 10]], unit="entity")
    assert snapshot["selection"] == {**snapshot["selection"], "count": 4, "entities": 1}
    book.issue(MACROS["move"], [14, 10])
    rows = book.apply(batch_for(world, 1), EMPTY, False)
    moves = {(int(r["tgt_x"]) - int(r["src_x"]), int(r["tgt_y"]) - int(r["src_y"])) for r in rows}
    assert len(rows) == 4 and set(rows["action"].tolist()) == {int(Action.MOVE_GROUP)} and moves == {(1, 0)}
    resolve_tick(world, {1: (rows, np.full(len(rows), 1, np.int32))})
    for _ in range(14):
        step(world, book)
    assert not book.active and min(x for x, y in own_cells(world) if y < 14) >= 12, own_cells(world)
    assert (4, 14) in own_cells(world)


def test_hold_newest_order_wins_and_clearing():
    world, book = make_world(), OrderBook()
    for x in (5, 6, 7):
        world.place_cell(1, x, 5, energy=30)
    step(world, book)
    book.select(everything=True)
    book.issue(MACROS["move"], [20, 20])
    book.select([[7, 5]])
    snapshot = book.issue(MACROS["hold"], None)
    assert [(o["name"], o["count"]) for o in snapshot["orders"]] == [("移动", 2), ("守住", 1)]
    rows = book.apply(batch_for(world, 1), EMPTY, False)
    assert (7, 5) not in {(int(r["src_x"]), int(r["src_y"])) for r in rows}, "holding cells wait"
    assert book.clear_orders("selection")["orders"][0]["count"] == 2
    assert book.clear_orders("all")["orders"] == []
    assert book.select([[7, 5]], mode="add")["selection"]["count"] == 1
    assert book.select(everything=True)["selection"]["count"] == 3
    assert book.select([[5, 5]], mode="remove")["selection"]["count"] == 2
    assert book.set_paused(True)["paused"] is True


def test_reflex_without_program():
    world, book = make_world(), OrderBook()
    world.place_cell(1, 3, 3, energy=10)
    world.place_cell(1, 8, 8, energy=10)
    world.arrays.env_food[3, 3] = 5
    rows = book.apply(batch_for(world, 1), EMPTY, True)
    assert [(int(r["src_x"]), int(r["src_y"]), int(r["action"])) for r in rows] == [(3, 3, int(Action.EAT))]
    assert len(book.apply(batch_for(world, 1), EMPTY, False)) == 0


def test_game_modes():
    world, book = make_world(), OrderBook()
    world.place_cell(1, 3, 3, energy=10)
    world.arrays.env_food[3, 3] = 5
    program = np.zeros(1, dtype=INTENTION_DTYPE)
    program[0] = (3, 3, 4, 3, int(Action.MOVE), 0, 0)
    step(world, book)
    assert book.snapshot()["mode"] == "mixed" and not book.paused
    book.set_mode("auto")   # programs only: no commands, and the program's rows pass untouched
    assert book.snapshot()["mode"] == "auto"
    expect_error(lambda: command_route("/api/select", {"all": True}, book), "自动模式")
    expect_error(lambda: book.issue(MACROS["hold"], None), "自动模式")
    expect_error(lambda: book.set_paused(True), "自动模式")
    rows = book.apply(batch_for(world, 1), program, True)
    assert rows.tolist() == program.tolist(), rows
    book.set_mode("manual")   # the program never runs and cannot be switched back on
    assert book.paused and book.snapshot()["paused"] is True
    expect_error(lambda: book.set_paused(False), "手动模式")
    assert command_route("/api/select", {"all": True}, book)["command"]["selection"]["count"] == 1
    book.set_mode("creative")   # unknown (or missing, from an older server): mixed
    assert book.mode == "mixed" and not book.paused
    from cellgame.server.settings import resolve_server_settings
    from types import SimpleNamespace
    assert resolve_server_settings(SimpleNamespace(), {"game-mode": "auto"}, ROOT)["game_mode"] == "auto"
    assert resolve_server_settings(SimpleNamespace(), {}, ROOT)["game_mode"] == "mixed"


def test_route_checks():
    world, book = make_world(), OrderBook()
    world.place_cell(1, 3, 3, energy=10)
    step(world, book)
    expect_error(lambda: command_route("/api/orders", {"macro": MACROS["move"], "target": [1, 1]}, book), "圈选")
    expect_error(lambda: command_route("/api/select", {"positions": [[99, 1]]}, book), "地图内")
    expect_error(lambda: command_route("/api/select", {"positions": [[1, 1]], "mode": "xor"}, book), "选择方式")
    command_route("/api/select", {"all": True}, book)
    expect_error(lambda: command_route("/api/orders", {"macro": MACROS["move"], "target": None}, book), "目标")
    expect_error(lambda: command_route("/api/orders", {"macro": MACROS["move"], "target": [1, 99]}, book), "目标")
    expect_error(lambda: command_route("/api/program", {"paused": "yes"}, book), "paused")
    assert command_route("/api/select", {"clear": True}, book)["command"]["selection"]["count"] == 0
    assert command_route("/api/macros/check", {"macro": MACROS["hold"]}, book)["macro"]["name"] == "守住"
    expect_error(lambda: command_route("/api/macros/check", {"macro": {"name": "x", "steps": []}}, book), "1–16")


def request(path, body=None):
    url = f"http://127.0.0.1:{CLIENT_HTTP}{path}"
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=5) as response:
        return json.loads(response.read())


def wait_for(probe, timeout=40):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = probe()
            if value:
                return value
        except OSError:
            pass
        time.sleep(0.3)
    raise AssertionError("timed out")


def test_live_lab():
    """A classic world in manual mode: the program stays off, select every cell, order a move."""
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    server = subprocess.Popen(
        [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(WS_PORT), "--http-port",
         str(SERVER_HTTP), "--tick-ms", "300", "--world-size", "64", "--seed", "3", "--game-mode", "manual"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    client = subprocess.Popen(
        [sys.executable, "-m", "client.main", "--server", f"ws://127.0.0.1:{WS_PORT}", "--name", "commander",
         "--http-port", str(CLIENT_HTTP)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_for(lambda: request("/api/state")["command"]["available"])
        macros = request("/api/macros")
        assert len(macros["builtin"]) == 6 and macros["vocabulary"]["actions"]
        command = request("/api/state")["command"]
        assert command["mode"] == "manual" and command["paused"] is True, command
        refused = request("/api/program", {"paused": False})
        assert refused["ok"] is False and "手动模式" in refused["error"], refused
        selected = request("/api/select", {"all": True})["command"]["selection"]
        assert selected["count"] > 0
        cells = selected["cells"]
        cx = sum(x for x, _ in cells) / len(cells)
        target = [0 if cx > 32 else 63, int(sum(y for _, y in cells) / len(cells))]
        reply = request("/api/orders", {"macro": next(m for m in macros["builtin"] if m["key"] == "M"), "target": target})
        assert reply["ok"] and reply["command"]["orders"][0]["target"] == target, reply
        start = abs(cx - target[0])

        def closer():
            now = request("/api/state")["command"]["selection"]["cells"]
            return now and abs(sum(x for x, _ in now) / len(now) - target[0]) < start - 4
        wait_for(closer, timeout=30)
        assert request("/api/orders", {"clear": "all"})["command"]["orders"] == []
        assert request("/api/orders", {"macro": {"name": "x", "steps": [{"do": "fly"}]}, "target": None})["ok"] is False
    finally:
        for process in (client, server):
            process.terminate()
            process.wait(timeout=10)


def main():
    test_macro_checks()
    test_move_order_reaches_target_and_releases()
    test_attack_order_and_program_override()
    test_entity_selection_moves_as_a_group()
    test_hold_newest_order_wins_and_clearing()
    test_reflex_without_program()
    test_game_modes()
    test_route_checks()
    test_live_lab()
    print("ORDERS TEST PASSED")


if __name__ == "__main__":
    main()
