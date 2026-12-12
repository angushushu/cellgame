"""Flowcharts as data, shared by command macros and species designs.

A flowchart is ``{"start": id, "nodes": [...]}``. A question box
``{"id", "if", "value"?, "not"?, "yes"?, "no"?}`` follows "yes" or "no"; an
action box ``{"id", "do", "value"?, "else"?}`` is taken when possible and
otherwise follows "else" (terminal actions always happen and have no "else").
Arrows may meet but never loop. Boxes may carry "x" and "y" for the editor.
Which words exist, and which take a number, comes from a ``Words`` table, so
the same checks serve the macro vocabulary and the species vocabulary.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

NODE_ID = re.compile(r"[A-Za-z0-9_-]{1,16}")
LAYOUT_LIMIT = 100000   # editor coordinates
EXITS = {"if": ("yes", "no"), "do": ("else",)}


@dataclass(frozen=True)
class Spec:
    label: str
    value: tuple | None = None   # (default, minimum, maximum) when the word takes a number
    target: bool = False         # needs an order's target point (macros only)


@dataclass(frozen=True)
class Words:
    conditions: dict
    actions: dict
    terminal: frozenset = field(default_factory=frozenset)   # actions that always happen
    max_nodes: int = 96


def int_in(value: Any, low: int, high: int, what: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{what}须为 {low}–{high} 的整数")
    return value


def _number(raw: dict, spec: Spec, out: dict, kind: str) -> None:
    if spec.value is not None:
        default, low, high = spec.value
        out["value"] = int_in(raw.get("value", default), low, high, f"“{spec.label}”的数值")
    elif "value" in raw:
        raise ValueError(f"{kind}“{spec.label}”不带数值")


def condition_of(raw: Any, words: Words) -> dict:
    if not isinstance(raw, dict) or not set(raw) <= {"if", "value", "not"}:
        raise ValueError("条件须为 {\"if\": 名称, \"value\": 数值, \"not\": 布尔}")
    spec = words.conditions.get(raw.get("if"))
    if spec is None:
        raise ValueError(f"未知条件：{raw.get('if')}")
    negate = raw.get("not", False)
    if type(negate) is not bool:
        raise ValueError("条件的 not 须为 true 或 false")
    out = {"if": raw["if"]}
    _number(raw, spec, out, "条件")
    if negate:
        out["not"] = True
    return out


def action_of(raw: Any, words: Words) -> dict:
    spec = words.actions.get(raw.get("do"))
    if spec is None:
        raise ValueError(f"未知动作：{raw.get('do')}")
    out = {"do": raw["do"]}
    _number(raw, spec, out, "动作")
    return out


def _layout(raw: dict, out: dict) -> None:
    for axis in ("x", "y"):
        if axis not in raw:
            continue
        value = raw[axis]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("方块的位置须为数字")
        out[axis] = max(-LAYOUT_LIMIT, min(LAYOUT_LIMIT, int(round(value))))


def _node_of(raw: Any, words: Words) -> dict:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not NODE_ID.fullmatch(raw["id"]):
        raise ValueError("每个方块须有 1–16 个字母、数字、_ 或 - 组成的 id")
    if ("if" in raw) == ("do" in raw):
        raise ValueError("方块须是一个判断（if）或一个动作（do）")
    kind = "if" if "if" in raw else "do"
    exits = EXITS[kind]
    fields = ("if", "value", "not") if kind == "if" else ("do", "value")
    if not set(raw) <= {"id", "x", "y", *exits, *fields}:
        raise ValueError(f"方块 {raw['id']} 有多余的字段")
    body = {k: raw[k] for k in fields if k in raw}
    node = {"id": raw["id"], **(condition_of(body, words) if kind == "if" else action_of(body, words))}
    for name in exits:
        target = raw.get(name)
        if target is not None and not isinstance(target, str):
            raise ValueError(f"方块 {raw['id']} 的箭头须指向一个方块 id")
        if target is not None and not (kind == "do" and raw["do"] in words.terminal):
            node[name] = target
    _layout(raw, node)
    return node


def exits(node: dict) -> list:
    return [node[k] for k in ("yes", "no", "else") if node.get(k) is not None]


def _check_acyclic(nodes: dict) -> None:
    """ValueError when some arrows form a loop (depth-first, no recursion)."""
    done: set = set()
    for root in nodes:
        if root in done:
            continue
        path, stack = {root}, [(root, iter(exits(nodes[root])))]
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
                stack.append((child, iter(exits(nodes[child]))))


def validate_flow(raw: Any, words: Words) -> dict:
    """A normalized copy of a flowchart, or ValueError with a Chinese message."""
    if not isinstance(raw, dict) or not set(raw) <= {"start", "nodes", "x", "y"}:
        raise ValueError('流程图须为 {"start": 方块 id, "nodes": [方块…]}')
    items = raw.get("nodes", [])
    if not isinstance(items, list) or len(items) > words.max_nodes:
        raise ValueError(f"流程图最多 {words.max_nodes} 个方块")
    nodes: dict = {}
    for item in items:
        node = _node_of(item, words)
        if node["id"] in nodes:
            raise ValueError(f"方块 id 重复：{node['id']}")
        nodes[node["id"]] = node
    start = raw.get("start")
    if start is not None and not isinstance(start, str):
        raise ValueError("开始的箭头须指向一个方块 id")
    for source, target in [("开始", start), *((n["id"], t) for n in nodes.values() for t in exits(n))]:
        if target is not None and target not in nodes:
            raise ValueError(f"{source} 的箭头指向不存在的方块 {target}")
    _check_acyclic(nodes)
    flow = {"start": start, "nodes": list(nodes.values())}
    _layout(raw, flow)
    return flow


def reachable(flow: dict) -> list:
    """Ids of the boxes a cell can reach from the start, in visiting order."""
    nodes = {n["id"]: n for n in flow["nodes"]}
    seen: list = []
    todo = [flow.get("start")]
    while todo:
        node_id = todo.pop()
        if node_id is None or node_id in seen or node_id not in nodes:
            continue
        seen.append(node_id)
        todo.extend(reversed(exits(nodes[node_id])))
    return seen


def vocabulary(words: Words) -> dict:
    """The words a flowchart may use, for editors."""
    def entry(name: str, spec: Spec, terminal: bool = False) -> dict:
        out = {"id": name, "label": spec.label, "target": spec.target}
        if spec.value is not None:
            out["value"] = {"default": spec.value[0], "min": spec.value[1], "max": spec.value[2]}
        if terminal:
            out["terminal"] = True
        return out
    return {"conditions": [entry(n, s) for n, s in words.conditions.items()],
            "actions": [entry(n, s, n in words.terminal) for n, s in words.actions.items()]}
