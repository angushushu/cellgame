"""Operation macros: small decision lists that steer selected cells.

A macro is plain data, so it can be typed as JSON or drawn as a flowchart in
the species lab. It comes in two forms that use the same words. Steps::

    {"name": "进攻", "key": "A", "steps": [
        {"when": [], "do": "attack"},
        {"when": [{"if": "at_target", "value": 2}, {"if": "enemy_near", "not": true}], "do": "release"},
        {"when": [], "do": "move_to_target"},
        {"when": [], "do": "wait"}]}

Every tick each ordered cell tries the steps from top to bottom. A step is
taken when all of its conditions hold ("not" inverts one) and its action is
possible right now; otherwise the next step is tried. When no step is taken
the cell follows the species program, as it would without an order.

Actions that end in a decision instead of a move: ``wait`` (do nothing this
tick), ``program`` (let the species program decide) and ``release`` (the
order is finished for this cell, or for its whole bonded group).

A flowchart::

    {"name": "游击", "key": "1", "flow": {"start": "a", "nodes": [
        {"id": "a", "if": "weaker_enemy_near", "yes": "b", "no": "c"},
        {"id": "b", "do": "attack", "else": "c"},
        {"id": "c", "do": "move_to_target"}]}}

A cell starts at ``start``. A question ("if") follows "yes" or "no"; an
action ("do") is taken when possible, otherwise the cell follows "else". An
arrow that is missing means: let the species program decide. Arrows may meet
but never loop. Nodes may carry "x" and "y" for the editor's layout. Every
step macro has an exact flowchart (``steps_to_flow``).
"""
import math
import re
from dataclasses import dataclass
from typing import Any

from cellgame.shared.models import ARMOR_TYPE, FAUNA_TOUGHNESS

Macro = dict[str, Any]
Row = list[int]
Decision = tuple

MAX_STEPS = 16
MAX_CONDITIONS = 4
MAX_NAME = 24
MACRO_KEYS = "ABCDEFGHIJKLMNOPQRTUVWXYZ0123456789"  # S stops orders
MAX_NODES = 96          # a 16-step macro with 4 conditions a step is 80 boxes
NODE_ID = re.compile(r"[A-Za-z0-9_-]{1,16}")
LAYOUT_LIMIT = 100000   # editor coordinates


@dataclass(frozen=True)
class Spec:
    label: str
    value: tuple | None = None   # (default, minimum, maximum) when the word takes a number
    target: bool = False         # needs the order's target point


CONDITIONS = {
    "food_here": Spec("脚下有食物"),
    "food_near": Spec("旁边有食物"),
    "enemy_near": Spec("旁边有敌方细胞"),
    "weaker_enemy_near": Spec("旁边有打得过的敌人"),
    "animal_near": Spec("旁边有野生动物"),
    "energy_below": Spec("能量低于", (10, 0, 1000)),
    "energy_at_least": Spec("能量至少", (10, 0, 1000)),
    "at_target": Spec("离目标不超过（格）", (1, 0, 512), True),
    "far_from_target": Spec("离目标超过（格）", (8, 0, 512), True),
    "bonded": Spec("与同伴相连"),
    "armored": Spec("已装甲"),
    "can_grow": Spec("能繁殖"),
}

ACTIONS = {
    "eat": Spec("进食"),
    "attack": Spec("攻击打得过的敌人"),
    "hunt": Spec("猎杀野生动物"),
    "defend": Spec("变成装甲"),
    "move_to_target": Spec("向目标移动", target=True),
    "move_away": Spec("远离目标", target=True),
    "move_to_food": Spec("向食物移动"),
    "explore": Spec("随意走动"),
    "grow_to_target": Spec("向目标繁殖", target=True),
    "grow": Spec("繁殖"),
    "wait": Spec("原地等待"),
    "program": Spec("交给物种程序"),
    "release": Spec("完成，交还程序"),
}


def _step(action: str, *conditions: dict) -> dict:
    return {"when": [dict(c) for c in conditions], "do": action}


def _if(name: str, value: int | None = None, negate: bool = False) -> dict:
    out = {"if": name}
    if value is not None:
        out["value"] = value
    if negate:
        out["not"] = True
    return out


BUILTIN_MACROS = (
    # Cells are small: a move costs 2 of their few energy, so the marching
    # macros eat on the way and only march with something in reserve.
    {"id": "move", "name": "移动", "key": "M", "steps": [
        _step("release", _if("at_target", 1)),
        _step("eat", _if("food_here"), _if("energy_below", 10)),
        _step("move_to_target", _if("energy_at_least", 4)),
        _step("eat", _if("food_here")),
        _step("move_to_food"),
        _step("wait")]},
    {"id": "attack", "name": "进攻", "key": "A", "steps": [
        _step("attack"),
        _step("release", _if("at_target", 2), _if("enemy_near", negate=True)),
        _step("eat", _if("food_here"), _if("energy_below", 10)),
        _step("move_to_target", _if("energy_at_least", 4)),
        _step("eat", _if("food_here")),
        _step("move_to_food"),
        _step("wait")]},
    {"id": "forage", "name": "觅食", "key": "F", "steps": [
        _step("eat", _if("food_here"), _if("energy_below", 60)),
        _step("move_to_target", _if("far_from_target", 6)),
        _step("move_to_food"),
        _step("grow", _if("energy_at_least", 20)),
        _step("explore")]},
    {"id": "expand", "name": "扩张", "key": "G", "steps": [
        _step("release", _if("at_target", 1)),
        _step("eat", _if("food_here"), _if("energy_below", 14)),
        _step("grow_to_target"),
        _step("eat", _if("food_here")),
        _step("wait")]},
    {"id": "hold", "name": "守住", "key": "H", "steps": [
        _step("attack"),
        _step("defend", _if("enemy_near")),
        _step("eat", _if("food_here")),
        _step("wait")]},
    {"id": "retreat", "name": "撤退", "key": "R", "steps": [
        _step("release", _if("far_from_target", 16)),
        _step("move_away"),
        _step("eat", _if("food_here")),
        _step("wait")]},
)


def _int(value: Any, low: int, high: int, what: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{what}须为 {low}–{high} 的整数")
    return value


def _condition(raw: Any) -> dict:
    if not isinstance(raw, dict) or not set(raw) <= {"if", "value", "not"}:
        raise ValueError("条件须为 {\"if\": 名称, \"value\": 数值, \"not\": 布尔}")
    spec = CONDITIONS.get(raw.get("if"))
    if spec is None:
        raise ValueError(f"未知条件：{raw.get('if')}")
    negate = raw.get("not", False)
    if type(negate) is not bool:
        raise ValueError("条件的 not 须为 true 或 false")
    out = {"if": raw["if"]}
    if spec.value is not None:
        default, low, high = spec.value
        out["value"] = _int(raw.get("value", default), low, high, f"“{spec.label}”的数值")
    elif "value" in raw:
        raise ValueError(f"条件“{spec.label}”不带数值")
    if negate:
        out["not"] = True
    return out


def _step_of(raw: Any) -> dict:
    if not isinstance(raw, dict) or not set(raw) <= {"when", "do"}:
        raise ValueError("步骤须为 {\"when\": [条件…], \"do\": 动作}")
    when = raw.get("when", [])
    if not isinstance(when, list) or len(when) > MAX_CONDITIONS:
        raise ValueError(f"每个步骤最多 {MAX_CONDITIONS} 个条件")
    if raw.get("do") not in ACTIONS:
        raise ValueError(f"未知动作：{raw.get('do')}")
    return {"when": [_condition(c) for c in when], "do": raw["do"]}


def needs_target(macro: Macro) -> bool:
    """True when a box a cell can reach reads the target point (steps after an
    unconditional wait, program or release are never reached)."""
    flow = macro["flow"] if "flow" in macro else steps_to_flow(macro)
    nodes = {n["id"]: n for n in flow["nodes"]}
    return any(CONDITIONS[nodes[i]["if"]].target if "if" in nodes[i] else ACTIONS[nodes[i]["do"]].target
               for i in reachable(flow))


# ── flowcharts ──────────────────────────────────────────────────────────────

EXITS = {"if": ("yes", "no"), "do": ("else",)}


def _layout(raw: dict, out: dict) -> None:
    for axis in ("x", "y"):
        if axis not in raw:
            continue
        value = raw[axis]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("方块的位置须为数字")
        out[axis] = max(-LAYOUT_LIMIT, min(LAYOUT_LIMIT, int(round(value))))


def _node_of(raw: Any) -> dict:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not NODE_ID.fullmatch(raw["id"]):
        raise ValueError("每个方块须有 1–16 个字母、数字、_ 或 - 组成的 id")
    if ("if" in raw) == ("do" in raw):
        raise ValueError("方块须是一个判断（if）或一个动作（do）")
    kind = "if" if "if" in raw else "do"
    exits = EXITS[kind]
    words = ("if", "value", "not") if kind == "if" else ("do",)
    if not set(raw) <= {"id", "x", "y", *exits, *words}:
        raise ValueError(f"方块 {raw['id']} 有多余的字段")
    if kind == "if":
        node = {"id": raw["id"], **_condition({k: raw[k] for k in words if k in raw})}
    elif raw["do"] in ACTIONS:
        node = {"id": raw["id"], "do": raw["do"]}
    else:
        raise ValueError(f"未知动作：{raw['do']}")
    for name in exits:
        target = raw.get(name)
        if target is not None and not isinstance(target, str):
            raise ValueError(f"方块 {raw['id']} 的箭头须指向一个方块 id")
        if target is not None and not (kind == "do" and raw["do"] in DECISIONS):
            node[name] = target   # wait, program and release always happen: no "else"
    _layout(raw, node)
    return node


def _exits(node: dict) -> list:
    return [node[k] for k in ("yes", "no", "else") if node.get(k) is not None]


def _check_acyclic(nodes: dict) -> None:
    """ValueError when some arrows form a loop (depth-first, no recursion)."""
    done: set = set()
    for root in nodes:
        if root in done:
            continue
        path, stack = {root}, [(root, iter(_exits(nodes[root])))]
        while stack:
            node_id, children = stack[-1]
            child = next(children, None)
            if child is None:
                done.add(node_id)
                path.discard(node_id)
                stack.pop()
            elif child in path:
                raise ValueError("流程图不能有回路：箭头不能连回前面的方块")
            elif child not in done:
                path.add(child)
                stack.append((child, iter(_exits(nodes[child]))))


def validate_flow(raw: Any) -> dict:
    """A normalized copy of a flowchart, or ValueError with a Chinese message."""
    if not isinstance(raw, dict) or not set(raw) <= {"start", "nodes", "x", "y"}:
        raise ValueError('流程图须为 {"start": 方块 id, "nodes": [方块…]}')
    items = raw.get("nodes", [])
    if not isinstance(items, list) or len(items) > MAX_NODES:
        raise ValueError(f"流程图最多 {MAX_NODES} 个方块")
    nodes: dict = {}
    for item in items:
        node = _node_of(item)
        if node["id"] in nodes:
            raise ValueError(f"方块 id 重复：{node['id']}")
        nodes[node["id"]] = node
    start = raw.get("start")
    if start is not None and not isinstance(start, str):
        raise ValueError("开始的箭头须指向一个方块 id")
    for source, target in [("开始", start), *((n["id"], t) for n in nodes.values() for t in _exits(n))]:
        if target is not None and target not in nodes:
            raise ValueError(f"{source} 的箭头指向不存在的方块 {target}")
    _check_acyclic(nodes)
    flow = {"start": start, "nodes": list(nodes.values())}
    _layout(raw, flow)
    return flow


def reachable(flow: dict) -> list:
    """Ids of the boxes a cell can reach from the start."""
    nodes = {n["id"]: n for n in flow["nodes"]}
    seen: list = []
    todo = [flow.get("start")]
    while todo:
        node_id = todo.pop()
        if node_id is None or node_id in seen or node_id not in nodes:
            continue
        seen.append(node_id)
        todo.extend(reversed(_exits(nodes[node_id])))
    return seen


def steps_to_flow(macro: Macro) -> dict:
    """The exact flowchart of a step macro: each step's questions in a row,
    every "no" and every impossible action falling through to the next step."""
    nodes: list = []
    entry = None
    for index in range(len(macro["steps"]) - 1, -1, -1):
        step = macro["steps"][index]
        action = {"id": f"s{index + 1}", "do": step["do"]}
        if entry is not None and step["do"] not in DECISIONS:
            action["else"] = entry
        chain, head = [action], action["id"]
        for number in range(len(step["when"]), 0, -1):
            question = {"id": f"s{index + 1}c{number}", **step["when"][number - 1], "yes": head}
            if entry is not None:
                question["no"] = entry
            chain.insert(0, question)
            head = question["id"]
        nodes[:0] = chain
        entry = head
    return {"start": entry, "nodes": nodes}


def validate_macro(raw: Any) -> Macro:
    """A normalized copy of a macro, or ValueError with a Chinese message."""
    if not isinstance(raw, dict):
        raise ValueError("宏须为对象")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_NAME:
        raise ValueError(f"宏的名字须为 1–{MAX_NAME} 个字符")
    key = raw.get("key", "")
    if not isinstance(key, str) or (key and (len(key) != 1 or key.upper() not in MACRO_KEYS)):
        raise ValueError("快捷键须为一个字母或数字（S 留给“交还程序”）")
    if ("steps" in raw) == ("flow" in raw):
        raise ValueError("宏须有 steps（步骤）或 flow（流程图）其中之一")
    macro: Macro = {"name": name.strip(), "key": key.upper()}
    if "flow" in raw:
        macro["flow"] = validate_flow(raw["flow"])
    else:
        steps = raw.get("steps")
        if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
            raise ValueError(f"宏须有 1–{MAX_STEPS} 个步骤")
        macro["steps"] = [_step_of(s) for s in steps]
    if isinstance(raw.get("id"), str) and raw["id"][:32].isidentifier():
        macro["id"] = raw["id"][:32]
    macro["needs_target"] = needs_target(macro)
    return macro


def vocabulary() -> dict:
    """The words a macro may use, for editors."""
    def entry(name: str, spec: Spec) -> dict:
        out = {"id": name, "label": spec.label, "target": spec.target}
        if spec.value is not None:
            out["value"] = {"default": spec.value[0], "min": spec.value[1], "max": spec.value[2]}
        return out
    return {"conditions": [entry(n, s) for n, s in CONDITIONS.items()],
            "actions": [entry(n, s) for n, s in ACTIONS.items()]}


# ── evaluation ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Context:
    """What a macro may read besides the cell: the order's target and where
    each bonded group's centre is (bonded cells move and measure as a group)."""
    target: tuple | None
    centres: dict
    constraints: dict
    tick: int = 0


def _sign(v: float) -> int:
    return (v > 0) - (v < 0)


def _distance(a: tuple, b: tuple) -> tuple[float, float]:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1])), (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


class _Look:
    """Lazily computed facts about one cell's surroundings."""

    def __init__(self, cell: Any, ctx: Context) -> None:
        self.cell, self.ctx = cell, ctx
        self._around = None
        self._empties = None
        centre = ctx.centres.get(cell.entity_id) if cell.bonds and cell.entity_id else None
        self.position = centre if centre is not None else (cell.x, cell.y)

    @property
    def around(self) -> list:
        if self._around is None:
            self._around = self.cell.surrounding()
        return self._around

    @property
    def empties(self) -> list[tuple[int, int]]:
        if self._empties is None:
            sense = self.cell.sense
            self._empties = [d for d in self.cell.empty_neighbors()
                             if not ((p := sense(*d)) is not None and p.animal)]
        return self._empties

    def food_at(self, direction: tuple[int, int]) -> float:
        return next((n.food for n in self.around if (n.dx, n.dy) == direction), 0.0)

    def beatable(self) -> list:
        bonus = self.ctx.constraints.get("armor_defense_bonus", 3)
        return [n for n in self.around if n.is_enemy
                and self.cell.energy > n.energy + (bonus if n.cell_type == ARMOR_TYPE else 0)]

    def animals(self) -> list:
        out = []
        for n in self.around:
            p = self.cell.sense(n.dx, n.dy)
            if p is not None and p.animal and self.cell.energy > FAUNA_TOUGHNESS[p.animal]:
                out.append(p)
        return out

    def can_move(self) -> bool:
        return self.cell.energy > self.ctx.constraints.get("move_cost", 2)

    def can_grow(self) -> bool:
        k = self.ctx.constraints
        return bool(self.empties) and k.get("reproduce_enabled", True) is not False \
            and self.cell.energy >= k.get("reproduce_min_energy", 10)

    def target_distance(self) -> tuple[float, float]:
        return _distance(self.position, self.ctx.target)


def _holds(condition: dict, look: _Look) -> bool:
    name, value, cell = condition["if"], condition.get("value"), look.cell
    if CONDITIONS[name].target and look.ctx.target is None:
        result = False
    elif name == "food_here":
        result = cell.food_here > 0
    elif name == "food_near":
        result = any(look.food_at(d) > 0 for d in look.empties)
    elif name == "enemy_near":
        result = any(n.is_enemy for n in look.around)
    elif name == "weaker_enemy_near":
        result = bool(look.beatable())
    elif name == "animal_near":
        result = any((p := cell.sense(n.dx, n.dy)) is not None and p.animal for n in look.around)
    elif name == "energy_below":
        result = cell.energy < value
    elif name == "energy_at_least":
        result = cell.energy >= value
    elif name == "at_target":
        result = look.target_distance()[0] <= value
    elif name == "far_from_target":
        result = look.target_distance()[0] > value
    elif name == "bonded":
        result = bool(cell.bonds)
    elif name == "armored":
        result = cell.cell_type == ARMOR_TYPE
    else:  # can_grow
        result = look.can_grow()
    return result != condition.get("not", False)


def _step_towards(look: _Look, closer: bool) -> tuple[int, int] | None:
    """The empty neighbour that best moves this cell closer to (or away from)
    the target, if it improves on standing still."""
    here, target = (look.cell.x, look.cell.y), look.ctx.target
    def score(d: tuple[int, int]) -> tuple[float, float]:
        dist = _distance((here[0] + d[0], here[1] + d[1]), target)
        return dist if closer else (-dist[0], -dist[1])
    if not look.empties:
        return None
    best = min(look.empties, key=score)
    current = _distance(here, target) if closer else tuple(-v for v in _distance(here, target))
    return best if score(best) < current else None


def _move(look: _Look, closer: bool) -> list | None:
    cell, target = look.cell, look.ctx.target
    if target is None or not look.can_move():
        return None
    if cell.bonds:
        cx, cy = look.position
        d = (_sign(target[0] - round(cx)), _sign(target[1] - round(cy)))
        if not closer:
            d = (-d[0], -d[1]) if d != (0, 0) else (0, 0)
        return cell.move_group(d) if d != (0, 0) else None
    d = _step_towards(look, closer)
    return cell.move(d) if d else None


def _grow(look: _Look, towards_target: bool) -> list | None:
    if not look.can_grow():
        return None
    if towards_target:
        if look.ctx.target is None:
            return None
        here, target = (look.cell.x, look.cell.y), look.ctx.target
        d = min(look.empties, key=lambda e: _distance((here[0] + e[0], here[1] + e[1]), target))
    else:
        d = max(look.empties, key=look.food_at)
    return look.cell.reproduce(d, bond=bool(look.cell.bonds))


def _act(action: str, look: _Look) -> list | None:
    """The action row for this cell, None when not possible now."""
    cell = look.cell
    if action == "eat":
        return cell.eat() if cell.food_here > 0 else None
    if action == "attack":
        targets = look.beatable() if cell.energy > look.ctx.constraints.get("attack_cost", 3) else []
        return cell.attack(min(((n.dx, n.dy, n.energy) for n in targets), key=lambda t: t[2])[:2]) if targets else None
    if action == "hunt":
        prey = look.animals()
        return cell.attack(min(prey, key=lambda p: FAUNA_TOUGHNESS[p.animal]).direction) if prey else None
    if action == "defend":
        cost = look.ctx.constraints.get("change_cost", 1)
        return cell.change_type(ARMOR_TYPE) if cell.cell_type != ARMOR_TYPE and cell.energy > cost else None
    if action in ("move_to_target", "move_away"):
        return _move(look, action == "move_to_target")
    if action == "move_to_food":
        food = [d for d in look.empties if look.food_at(d) > 0]
        return cell.move(max(food, key=look.food_at)) if food and look.can_move() and not cell.bonds else None
    if action == "explore":
        if not look.empties or not look.can_move() or cell.bonds:
            return None
        return cell.move(look.empties[(look.ctx.tick * 3 + cell.x * 5 + cell.y * 11) % len(look.empties)])
    if action in ("grow_to_target", "grow"):
        return _grow(look, action == "grow_to_target")
    raise ValueError(f"未知动作：{action}")


DECISIONS = ("wait", "program", "release")


def _walk(flow: dict, look: _Look) -> Decision:
    nodes = {n["id"]: n for n in flow["nodes"]}
    node = nodes.get(flow["start"])
    for _ in range(len(nodes)):   # no loops: every box at most once
        if node is None:
            break
        if "if" in node:
            node = nodes.get(node.get("yes" if _holds(node, look) else "no"))
            continue
        if node["do"] in DECISIONS:
            return (node["do"],)
        row = _act(node["do"], look)
        if row is not None:
            return ("act", [int(v) for v in row])
        node = nodes.get(node.get("else"))
    return ("program",)


def evaluate(macro: Macro, cell: Any, ctx: Context) -> Decision:
    """("act", row) for a move, or ("wait",), ("program",) or ("release",)."""
    look = _Look(cell, ctx)
    if "flow" in macro:
        return _walk(macro["flow"], look)
    for step in macro["steps"]:
        if not all(_holds(c, look) for c in step["when"]):
            continue
        if step["do"] in DECISIONS:
            return (step["do"],)
        row = _act(step["do"], look)
        if row is not None:
            return ("act", [int(v) for v in row])
    return ("program",)


def builtin_macros() -> list[Macro]:
    return [validate_macro(m) for m in BUILTIN_MACROS]


__all__ = ["ACTIONS", "BUILTIN_MACROS", "CONDITIONS", "Context", "builtin_macros", "evaluate",
           "needs_target", "validate_macro", "vocabulary"]
