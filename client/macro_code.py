"""Command macros written as Python.

A code macro is ``{"name", "key", "code": source}``. The source defines one
function that every ordered cell calls once a tick::

    def macro(cell, m):
        if m.weaker_enemy_near(cell):
            return m.attack(cell) or m.move_to_target(cell)
        return m.move_to_target(cell)

``m`` has one method per flowchart box, with the same names and meanings
(see macros.py): a question returns True or False, an action returns the
action row when it is possible now and None otherwise, so ``a or b`` reads
"do a, or else b". ``m.wait()``, ``m.program()`` and ``m.release()`` are the
three decisions. Returning None means: let the species program decide. A row
from ``cell`` itself (``cell.eat()``, ``cell.move((1, 0))``…) works too.

Every flowchart macro has an exact code form (``flow_source``). Code runs in
a separate process (macro_worker.py) with a time limit, like species code:
process isolation keeps the game running, but it is not a sandbox, so only
run code you trust.
"""
from __future__ import annotations

import ast
import hashlib
from typing import Any, Callable

from cellgame.species.simple import Cell
from .macros import (ACTIONS, CONDITIONS, DECISIONS, Context, Decision, _act, _holds, _Look,
                     reachable, steps_to_flow)

MAX_CODE = 20000
ENTRY = "macro"
TARGET_WORDS = frozenset(w for w, s in {**CONDITIONS, **ACTIONS}.items() if s.target)


class _Decided(tuple):
    """What m.wait(), m.program() and m.release() return."""


class Blocks:
    """The ``m`` a code macro receives: the flowchart boxes as methods."""

    def __init__(self, look: _Look) -> None:
        self._look = look

    @property
    def target(self) -> tuple | None:
        """The order's target point, or None."""
        return self._look.ctx.target

    @property
    def tick(self) -> int:
        return self._look.ctx.tick

    def wait(self, cell: Any = None) -> _Decided:
        return _Decided(("wait",))

    def program(self, cell: Any = None) -> _Decided:
        return _Decided(("program",))

    def release(self, cell: Any = None) -> _Decided:
        return _Decided(("release",))


def _question(word: str) -> Callable:
    default = CONDITIONS[word].value[0] if CONDITIONS[word].value else None

    def ask(self: Blocks, cell: Any, value: int | None = None) -> bool:
        condition = {"if": word} if default is None else {"if": word, "value": default if value is None else value}
        return _holds(condition, self._look)
    ask.__doc__ = CONDITIONS[word].label
    return ask


def _action(word: str) -> Callable:
    def act(self: Blocks, cell: Any) -> list | None:
        return _act(word, self._look)
    act.__doc__ = ACTIONS[word].label
    return act


for _word in CONDITIONS:
    setattr(Blocks, _word, _question(_word))
for _word in ACTIONS:
    if _word not in DECISIONS:
        setattr(Blocks, _word, _action(_word))


# ── checks ──────────────────────────────────────────────────────────────────

def _entry(tree: ast.Module) -> ast.FunctionDef | None:
    return next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == ENTRY), None)


def check_code(source: Any) -> str:
    """The source if it parses and defines macro(cell, m); ValueError otherwise.
    Nothing is run here."""
    if not isinstance(source, str) or not source.strip():
        raise ValueError("代码不能为空")
    if len(source) > MAX_CODE:
        raise ValueError(f"代码最多 {MAX_CODE} 个字符")
    try:
        tree = ast.parse(source, "<宏代码>")
    except SyntaxError as exc:
        raise ValueError(f"第 {exc.lineno} 行语法错误：{exc.msg}") from None
    entry = _entry(tree)
    if entry is None:
        raise ValueError(f"代码里须定义 def {ENTRY}(cell, m):")
    if len(entry.args.args) != 2:
        raise ValueError(f"{ENTRY} 须正好有两个参数：cell 和 m")
    return source


def uses_target(source: str) -> bool:
    """True when the code reads the target point (m.target or a target box)."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and (node.attr in TARGET_WORDS or node.attr == "target"):
            return True
    return False


def code_id(source: str) -> str:
    return hashlib.sha1(source.encode("utf-8")).hexdigest()[:16]


def load_code(source: str) -> Callable:
    """Run the source and return its macro function (in the worker process)."""
    namespace: dict = {"__name__": "cellgame_macro"}
    exec(compile(check_code(source), "<宏代码>", "exec"), namespace)   # noqa: S102 - player's own code
    entry = namespace.get(ENTRY)
    if not callable(entry):
        raise ValueError(f"代码里须定义 def {ENTRY}(cell, m):")
    return entry


def run_code(entry: Callable, cell: Any, ctx: Context) -> Decision:
    """One cell's decision from a code macro; ValueError for a bad return value."""
    result = entry(cell, Blocks(_Look(cell, ctx)))
    if result is None:
        return ("program",)
    if isinstance(result, _Decided):
        return tuple(result)
    if isinstance(result, (list, tuple)) and len(result) == 7 and all(isinstance(v, int) for v in result):
        return ("act", [int(v) for v in result])
    raise ValueError(f"{ENTRY} 须返回动作、m.wait()、m.program()、m.release() 或 None，实际是 {type(result).__name__}")


# ── flowchart → code ────────────────────────────────────────────────────────

def _call(node: dict, key: str) -> str:
    value = f", {node['value']}" if "value" in node else ""
    return f"m.{node[key]}(cell{value})"


def _label(spec: Any, node: dict) -> str:
    return spec.label + (f" {node['value']}" if "value" in node else "")


def flow_source(macro: dict) -> str:
    """Readable Python that decides exactly like a step or flowchart macro."""
    flow = macro["flow"] if "flow" in macro else steps_to_flow(macro)
    nodes = {n["id"]: n for n in flow["nodes"]}
    order = reachable(flow)
    names = {node_id: f"step_{i + 1}" for i, node_id in enumerate(order)}

    def go(node_id: str | None) -> str:
        return f"{names[node_id]}(cell, m)" if node_id in names else "m.program()"

    lines = [f"# 由宏“{macro['name']}”的流程图生成。每个接到命令的细胞每一刻调用一次 macro(cell, m)。",
             "# m 的方法和流程图方块一一对应：判断返回 True/False，动作做不到时返回 None。",
             "", "", f"def {ENTRY}(cell, m):", f"    return {go(flow.get('start'))}"]
    for node_id in order:
        node = nodes[node_id]
        lines += ["", "", f"def {names[node_id]}(cell, m):"]
        if "if" in node:
            negate = "not " if node.get("not") else ""
            lines += [f"    # 判断：{'不是 ' if negate else ''}{_label(CONDITIONS[node['if']], node)}",
                      f"    if {negate}{_call(node, 'if')}:", f"        return {go(node.get('yes'))}",
                      f"    return {go(node.get('no'))}"]
        elif node["do"] in DECISIONS:
            lines += [f"    # {ACTIONS[node['do']].label}", f"    return m.{node['do']}()"]
        else:
            lines += [f"    # 动作：{_label(ACTIONS[node['do']], node)}；做不到时走下一步",
                      f"    return {_call(node, 'do')} or {go(node.get('else'))}"]
    return "\n".join(lines) + "\n"


def make_cell(batch: dict, views: list, index: int) -> Cell:
    """The Cell a macro sees for row ``index`` of a batch."""
    return Cell(batch["cells"][index], batch["neighborhood"][index], batch["env"][index],
                batch.get("constraints") or {}, int(batch.get("tick", 0)), **views[index])
