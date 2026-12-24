"""Selections and orders: real-time command of your own cells.

The lab sends the cells inside a lasso; the book turns them into cell ids
(and, for whole entities, entity ids) and follows them from tick to tick.
An order binds a macro (see macros.py) and an optional target point to the
selected cells. Each tick ``apply`` lets every ordered cell run its macro
and replaces the species program's action for that cell; cells without an
order keep the program's action.

Everything happens in the client, so the server and the protocol are
unchanged and still validate every action. Orders need cell ids, which
every 0.2 server sends with each tick (``observation`` in the batch).

Step and flowchart macros run here; code macros run in a separate process
with a time limit (macro_worker.py). A code macro that is too slow is
withdrawn: its cells go back to the species program.

When there is no species program (or it is paused) cells without an order
keep one reflex: eat the food they stand on.
"""
import threading
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from cellgame.shared.models import INTENTION_DTYPE, Action
from cellgame.species.runtime import to_intentions, world_size
from cellgame.species.units import _per_cell_views
from .macro_code import code_id, flow_source, make_cell
from .macro_worker import MacroRunner
from .macros import Context, evaluate, steps_to_flow, validate_macro

MAX_ORDERS = 32
MAX_SELECT = 20000
SNAPSHOT_CELLS = 4000
UNITS = ("cell", "entity")
MODES = ("replace", "add", "remove")


@dataclass(frozen=True)
class Group:
    """Cells chosen by id, plus whole entities whose new members join."""
    cells: frozenset = frozenset()
    entities: frozenset = frozenset()

    def __bool__(self) -> bool:
        return bool(self.cells)


@dataclass(frozen=True)
class Order:
    id: int
    macro: dict
    target: tuple | None
    group: Group
    issued: int


@dataclass(frozen=True)
class Living:
    """Own cells in the latest observation."""
    position: dict   # cell id -> (x, y)
    entity: dict     # cell id -> entity id (0 when unknown)
    at: dict         # (x, y) -> cell id

    @classmethod
    def of(cls, observation: dict | None) -> "Living":
        if observation is None:
            return cls({}, {}, {})
        cells = observation["cells"]
        ids = [int(c) for c in cells["cell_id"]]
        xs, ys, es = cells["x"].tolist(), cells["y"].tolist(), cells["entity"].tolist()
        position = {cid: (int(x), int(y)) for cid, x, y in zip(ids, xs, ys)}
        return cls(position, dict(zip(ids, (int(e) for e in es))), {p: cid for cid, p in position.items()})

    def members(self, entities: frozenset) -> frozenset:
        return frozenset(cid for cid, e in self.entity.items() if e and e in entities)


def follow(group: Group, living: Living) -> Group:
    """The same group one tick later: dead cells leave, new cells of its
    entities join, and entities are re-read from the cells still in it."""
    cells = frozenset(c for c in group.cells if c in living.position) | living.members(group.entities)
    if not group.entities:
        return Group(cells)
    entities = frozenset(living.entity[c] for c in cells if living.entity.get(c))
    return Group(cells, entities)


def _without(group: Group, other: Group) -> Group:
    return Group(group.cells - other.cells, group.entities - other.entities)


def _positions(raw: Any, width: int, height: int) -> list[tuple[int, int]]:
    if not isinstance(raw, list) or len(raw) > MAX_SELECT:
        raise ValueError(f"选区最多 {MAX_SELECT} 格")
    out = []
    for item in raw:
        if (not isinstance(item, list) or len(item) != 2 or not all(type(v) is int for v in item)
                or not (0 <= item[0] < width and 0 <= item[1] < height)):
            raise ValueError("选区的每一格须为地图内的 [x, y]")
        out.append((item[0], item[1]))
    return out


def parse_target(raw: Any, width: int, height: int) -> tuple | None:
    if raw is None:
        return None
    if (not isinstance(raw, list) or len(raw) != 2 or not all(type(v) is int for v in raw)
            or not (0 <= raw[0] < width and 0 <= raw[1] < height)):
        raise ValueError("目标须为地图内的 [x, y]")
    return (raw[0], raw[1])


GAME_MODES = ("mixed", "auto", "manual")   # the server's game-mode (server.properties)
AUTO_REFUSAL = "这个服务器是自动模式：生物只听物种程序，不能实时指挥"
MANUAL_REFUSAL = "这个服务器是手动模式：物种程序不会运行，只能实时指挥"


class OrderBook:
    """Thread-safe: the HTTP thread edits it, the game loop applies it.

    The server's game mode decides what the lab may do: in "mixed" both the
    species program and live commands steer cells; "auto" refuses commands;
    "manual" keeps the species program paused. The server cannot check this
    (commands are applied here); the bundled client follows it.
    """

    def __init__(self, *, allow_code=True) -> None:
        self.lock = threading.Lock()
        self.runner = MacroRunner() if allow_code else None
        self.reset()

    def close(self) -> None:
        if self.runner is not None:
            self.runner.close()

    def reset(self) -> None:
        with self.lock:
            self.living = Living({}, {}, {})
            self.selection = Group()
            self.orders: tuple[Order, ...] = ()
            self.mode = "mixed"
            self._paused = False
            self.available = False
            self.size = (256, 256)
            self.tick = 0
            self.next_id = 1
            self.code_error = None

    def set_mode(self, mode: Any) -> None:
        """The server's game mode; anything unknown (an older server) is "mixed"."""
        with self.lock:
            self.mode = mode if mode in GAME_MODES else "mixed"
            if self.mode == "auto":
                self.selection, self.orders = Group(), ()

    @property
    def paused(self) -> bool:
        """True when the species program does not run this tick."""
        return self.mode == "manual" or (self.mode == "mixed" and self._paused)

    def _allow_commands(self) -> None:
        if self.mode == "auto":
            raise ValueError(AUTO_REFUSAL)

    # ── edits from the lab ────────────────────────────────────────────────
    def select(self, positions: Any = None, mode: str = "replace", unit: str = "cell",
               everything: bool = False) -> dict:
        if mode not in MODES or unit not in UNITS:
            raise ValueError("未知的选择方式")
        with self.lock:
            self._allow_commands()
            living = self.living
            if everything:
                chosen = frozenset(living.position)
            else:
                chosen = frozenset(c for p in _positions(positions or [], *self.size) if (c := living.at.get(p)))
            entities = frozenset(living.entity[c] for c in chosen if living.entity.get(c)) if unit == "entity" else frozenset()
            picked = Group(chosen | living.members(entities), entities)
            if mode == "replace":
                self.selection = picked
            elif mode == "add":
                self.selection = Group(self.selection.cells | picked.cells, self.selection.entities | picked.entities)
            else:
                self.selection = _without(self.selection, picked)
            return self._snapshot()

    def clear_selection(self) -> dict:
        with self.lock:
            self.selection = Group()
            return self._snapshot()

    def issue(self, raw_macro: Any, raw_target: Any) -> dict:
        macro = validate_macro(raw_macro)
        if "code" in macro:
            if self.runner is None:
                raise ValueError("安卓试玩版不支持代码宏")
            try:
                self.runner.ensure()
            except (TimeoutError, OSError) as exc:
                raise ValueError(f"无法启动宏进程：{exc}") from None
        with self.lock:
            self._allow_commands()
            target = parse_target(raw_target, *self.size)
            if macro["needs_target"] and target is None:
                raise ValueError(f"“{macro['name']}”需要在地图上指定目标")
            if not self.selection:
                raise ValueError("先在地图上用右键圈选自己的细胞")
            kept = tuple(o for o in (replace(o, group=_without(o.group, self.selection)) for o in self.orders) if o.group)
            order = Order(self.next_id, macro, target, self.selection, self.tick)
            self.next_id += 1
            self.orders = (kept + (order,))[-MAX_ORDERS:]
            self.code_error = None
            return self._snapshot()

    def clear_orders(self, scope: str = "selection") -> dict:
        if scope not in ("selection", "all"):
            raise ValueError("未知的清除范围")
        with self.lock:
            self.code_error = None
            if scope == "all":
                self.orders = ()
            else:
                self.orders = tuple(o for o in (replace(o, group=_without(o.group, self.selection)) for o in self.orders) if o.group)
            return self._snapshot()

    def set_paused(self, paused: bool) -> dict:
        with self.lock:
            if self.mode != "mixed":
                raise ValueError(AUTO_REFUSAL if self.mode == "auto" else MANUAL_REFUSAL)
            self._paused = bool(paused)
            return self._snapshot()

    @property
    def active(self) -> bool:
        return bool(self.orders)

    # ── the tick ──────────────────────────────────────────────────────────
    def apply(self, batch: dict, program: np.ndarray, reflex: bool) -> np.ndarray:
        """This tick's intentions: the program's, with ordered cells replaced
        by their macros, plus the eating reflex when there is no program."""
        observation = batch.get("observation")
        width, height = world_size(batch)
        with self.lock:
            self.size, self.tick = (width, height), int(batch.get("tick", 0))
            self.available = observation is not None
            self.living = Living.of(observation)
            self.selection = follow(self.selection, self.living)
            self.orders = tuple(o for o in (replace(o, group=follow(o.group, self.living)) for o in self.orders) if o.group)
            orders, auto = self.orders, self.mode == "auto"
        if auto:   # programs only: no orders, no reflex
            return np.asarray(program, dtype=INTENTION_DTYPE)
        cells = np.asarray(batch["cells"])
        rows, taken, released = [], set(), {}
        if orders and observation is not None and len(cells):
            rows, taken, released = self._run_orders(batch, observation, orders)
            if released:
                self._release(released)
        if reflex and len(cells):
            env = np.asarray(batch["env"])
            for i in np.nonzero(env[:, 1] > 0)[0]:
                x, y = int(cells[i, 0]), int(cells[i, 1])
                if (x, y) not in taken:
                    rows.append([x, y, x, y, int(Action.EAT), 0, 0])
                    taken.add((x, y))
        program = np.asarray(program, dtype=INTENTION_DTYPE)
        if taken and len(program):
            keep = np.array([(int(x), int(y)) not in taken for x, y in zip(program["src_x"], program["src_y"])], dtype=bool)
            program = program[keep]
        own = to_intentions(rows, cells[:, :2] if len(cells) else None, width, height) if rows else np.empty((0,), INTENTION_DTYPE)
        return np.concatenate([program, own]) if len(own) else program

    def _run_orders(self, batch: dict, observation: dict, orders: tuple) -> tuple[list, set, dict]:
        """Rows from macros, the positions they decided for, and cells done with their order."""
        assigned = {cid: order for order in orders for cid in order.group.cells}   # newest wins
        cells, ids = np.asarray(batch["cells"]), observation["cells"]["cell_id"]
        aligned = len(ids) == len(cells) and all(
            (int(a), int(b)) == (int(c), int(d)) for a, b, c, d in
            zip(observation["cells"]["x"], observation["cells"]["y"], cells[:, 0], cells[:, 1]))
        if not aligned:   # unexpected: decide nothing rather than steer the wrong cells
            return [], set(), {}
        views = _per_cell_views(observation, len(cells))
        centres = self._centres(observation)
        constraints, tick = batch.get("constraints") or {}, int(batch.get("tick", 0))
        rows, taken, released = [], set(), {}

        def record(cid: int, order: Order, index: int, decision: tuple) -> None:
            if decision[0] == "act":
                rows.append(decision[1])
            if decision[0] in ("act", "wait"):
                taken.add((int(cells[index, 0]), int(cells[index, 1])))
            elif decision[0] == "release":
                released.setdefault(order.id, set()).add(cid)

        jobs, coded = [], []
        for i, cid in enumerate(int(c) for c in ids):
            order = assigned.get(cid)
            if order is None:
                continue
            if "code" in order.macro:
                jobs.append((i, code_id(order.macro["code"]), list(order.target) if order.target else None))
                coded.append((cid, order, i))
                continue
            cell = make_cell(batch, views, i)
            record(cid, order, i, evaluate(order.macro, cell, Context(order.target, centres, constraints, tick)))
        if jobs:
            for (cid, order, i), decision in zip(coded, self._run_code(batch, jobs, coded, centres)):
                record(cid, order, i, tuple(decision))
        return rows, taken, released

    def _run_code(self, batch: dict, jobs: list, coded: list, centres: dict) -> list:
        """Decisions from the macro process. A failed or slow tick withdraws
        every code order (its cells go back to the program) and says why."""
        sources = {code_id(o.macro["code"]): o.macro["code"] for _, o, _ in coded}
        names = {code_id(o.macro["code"]): o.macro["name"] for _, o, _ in coded}
        try:
            reply = self.runner.run(batch, jobs, sources, centres)
        except (TimeoutError, ValueError, OSError, EOFError) as exc:
            with self.lock:
                self.orders = tuple(o for o in self.orders if "code" not in o.macro)
                self.code_error = f"代码宏已撤销：{exc}"
            return []
        if reply["errors"]:
            code, text = next(iter(reply["errors"].items()))
            with self.lock:
                self.code_error = f"宏“{names.get(code, '?')}”出错（这些细胞交给物种程序）：{text}"
        return reply["decisions"]

    @staticmethod
    def _centres(observation: dict) -> dict:
        cells = observation["cells"]
        sums: dict = {}
        for x, y, e in zip(cells["x"].tolist(), cells["y"].tolist(), cells["entity"].tolist()):
            if e:
                sx, sy, n = sums.get(e, (0, 0, 0))
                sums[e] = (sx + x, sy + y, n + 1)
        return {e: (sx / n, sy / n) for e, (sx, sy, n) in sums.items()}

    def _release(self, released: dict) -> None:
        """A finished cell leaves its order; a bonded group leaves together."""
        with self.lock:
            living, kept = self.living, []
            for order in self.orders:
                done = released.get(order.id, set())
                entities = frozenset(living.entity[c] for c in done if living.entity.get(c) in order.group.entities)
                group = _without(order.group, Group(frozenset(done) | living.members(entities), entities))
                if group:
                    kept.append(replace(order, group=group))
            self.orders = tuple(kept)

    # ── for the lab ───────────────────────────────────────────────────────
    def snapshot(self) -> dict:
        with self.lock:
            return self._snapshot()

    def _snapshot(self) -> dict:
        where = self.living.position
        selected = [list(where[c]) for c in self.selection.cells if c in where][:SNAPSHOT_CELLS]
        ordered, orders = [], []
        for index, order in enumerate(self.orders):
            places = [where[c] for c in order.group.cells if c in where]
            ordered.extend([x, y, index] for x, y in places[:SNAPSHOT_CELLS - len(ordered)])
            orders.append({"id": order.id, "name": order.macro["name"], "key": order.macro["key"],
                           "target": list(order.target) if order.target else None, "count": len(places),
                           "entities": len(order.group.entities)})
        return {"available": self.available, "mode": self.mode, "error": self.code_error, "paused": self.paused, "tick": self.tick,
                "selection": {"count": len(self.selection.cells), "entities": len(self.selection.entities),
                              "cells": selected},
                "orders": orders, "ordered": ordered}


def check_macro(raw: Any, form: Any = None) -> dict:
    """A normalized macro; with form "flow" a step macro comes back as its
    flowchart, with form "code" any step or flowchart macro as its code."""
    if form not in (None, "flow", "code"):
        raise ValueError('as 须为 "flow"、"code" 或不填')
    macro = validate_macro(raw)
    if form == "code" and "code" not in macro:
        return validate_macro({"name": macro["name"], "key": macro["key"], "code": flow_source(macro)})
    if form == "flow" and "code" in macro:
        raise ValueError("代码宏不能转回流程图")
    if form == "flow" and "steps" in macro:
        flow = {k: v for k, v in macro.items() if k != "steps"}
        flow["flow"] = steps_to_flow(macro)
        macro = validate_macro(flow)
    return macro


COMMAND_ROUTES = ("/api/select", "/api/orders", "/api/program", "/api/macros/check")


def command_route(path: str, body: dict, book: OrderBook) -> dict:
    """Handle one of the lab's command requests; ValueError for bad input.

    POST /api/select   {positions: [[x, y]…], mode: replace|add|remove, unit: cell|entity}
                       or {all: true} or {clear: true}
    POST /api/orders   {macro: {…}, target: [x, y] | null}  or  {clear: "selection" | "all"}
    POST /api/program  {paused: bool}   pause the species program (manual play)
    POST /api/macros/check {macro, as?: "flow" | "code"}  -> {macro: normalized}, as a flowchart or code if asked
    Returns {"command": snapshot}, or {"macro": …} for the check.
    """
    if path == "/api/macros/check":
        return {"macro": check_macro(body.get("macro"), body.get("as"))}
    if path == "/api/select":
        if body.get("clear") is True:
            return {"command": book.clear_selection()}
        return {"command": book.select(body.get("positions"), body.get("mode", "replace"), body.get("unit", "cell"),
                                       everything=body.get("all") is True)}
    if path == "/api/orders":
        if "clear" in body:
            return {"command": book.clear_orders(body["clear"])}
        return {"command": book.issue(body.get("macro"), body.get("target"))}
    paused = body.get("paused")
    if type(paused) is not bool:
        raise ValueError("paused 须为 true 或 false")
    return {"command": book.set_paused(paused)}
