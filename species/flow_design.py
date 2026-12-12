"""Species designs drawn as flowcharts: words, presets and code generation.

A design is ``{"flow": flowchart, "settings": {...}}``. Every tick each cell
of the species walks the flowchart from 开始 (shared/flowgraph.py has the
format); an exit with no arrow means 原地等待. The settings are what is not a
per-cell decision: the shape a connected body grows into, budding, bonding
newborns, moving as one body, and a shared food cue.

``design_source`` writes readable Python that runs the design with the
blocks of species/flow.py; that is what the species lab runs and what its
code tab shows. ``config_to_design`` turns a configuration of the old behaviour
composer into a design that decides exactly the same.
"""
from __future__ import annotations

import copy
from typing import Any

from cellgame.shared import flowgraph
from cellgame.shared.flowgraph import Spec, Words
from cellgame.species.composer import FORMATIONS, PRESETS as COMPOSER_PRESETS, validate_config, validate_shape
from cellgame.species.flow import SETTINGS_DEFAULT

CONDITIONS = {
    "food_here": Spec("脚下有食物"),
    "food_near": Spec("旁边有食物"),
    "energy_below": Spec("能量低于", (20, 0, 1000)),
    "energy_at_least": Spec("能量至少", (13, 0, 1000)),
    "enemy_near": Spec("旁边有敌方细胞"),
    "weaker_enemy_near": Spec("旁边有打得过的敌人"),
    "can_reproduce": Spec("能繁殖，能量至少", (13, 0, 1000)),
    "bonded": Spec("与同伴相连"),
    "armored": Spec("已装甲"),
    "partner_hungry": Spec("相连同伴能量低于", (6, 0, 1000)),
}
ACTIONS = {
    "eat": Spec("进食"),
    "reproduce": Spec("繁殖，能量至少", (13, 0, 1000)),
    "attack": Spec("攻击打得过的敌人"),
    "defend": Spec("遇敌变装甲"),
    "move_to_food": Spec("向食物移动，能量高于", (4, 0, 1000)),
    "wander": Spec("随意走动，能量高于", (4, 0, 1000)),
    "break_block": Spec("打碎挡路的方块"),
    "share": Spec("分能量给相连同伴，最多", (3, 1, 1000)),
    "bond_neighbors": Spec("连接相邻的自己人"),
    "release_bonds": Spec("断开一条连接"),
    "wait": Spec("原地等待"),
}
WORDS = Words(CONDITIONS, ACTIONS, frozenset({"wait"}))
SETTING_SWITCHES = ("budding", "bond_newborn", "group_move", "collective")
SETTING_LABELS = {
    "formation": "生长形态：free 自由、spider 蜘蛛、cross 十字或 custom 自定义",
    "formation_shape": "custom 形态的格子（相对中心的 [dx, dy]）",
    "budding": "形态长不下去时，在旁边分出一个新个体",
    "bond_newborn": "自由生长时，新生细胞与父细胞相连",
    "group_move": "相连的细胞整体移动",
    "collective": "所有细胞共享最强的食物方向线索",
}
# The species lab's presets, in its order: (label, title).
PRESET_INFO = {
    "balanced": ("均衡型", "觅食、生长与探索"),
    "forager": ("觅食者", "更谨慎地积累能量"),
    "hunter": ("捕食者", "优先攻击较弱对手"),
    "guardian": ("守护者", "原地生长，遇敌防御"),
    "spider": ("蜘蛛", "连接生长，整体移动"),
    "cross": ("十字", "向四个方向伸展"),
    "swarm": ("群体", "共享食物方向线索"),
}


def validate_settings(raw: Any) -> dict:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict) or not set(raw) <= set(SETTINGS_DEFAULT):
        raise ValueError("物种设定字段不正确")
    settings = {**copy.deepcopy(SETTINGS_DEFAULT), **raw}
    if any(type(settings[k]) is not bool for k in SETTING_SWITCHES):
        raise ValueError("物种设定的开关须为 true 或 false")
    if settings["formation"] not in ("free", "custom", *FORMATIONS):
        raise ValueError("未知的生长形态")
    settings["formation_shape"] = validate_shape(settings["formation_shape"], settings["formation"] == "custom")
    return settings


def validate_design(raw: Any) -> dict:
    """A normalized copy of a design, or ValueError with a Chinese message."""
    if not isinstance(raw, dict) or not set(raw) <= {"flow", "settings"} or "flow" not in raw:
        raise ValueError('物种流程图须为 {"flow": 流程图, "settings": 设定}')
    return {"flow": flowgraph.validate_flow(raw["flow"], WORDS), "settings": validate_settings(raw.get("settings"))}


def as_design(raw: Any) -> dict:
    """A design from either a design or an old composer configuration."""
    if isinstance(raw, dict) and "flow" in raw:
        return validate_design(raw)
    return config_to_design(raw)


# ── old composer configurations ──────────────────────────────────────────────

def _units(config: dict) -> list:
    """The composer's decision, in the order it was tried: each unit is a list
    of boxes whose missing exits fall through to the next unit."""
    units = []
    if config["release_bonds"]:
        units.append([{"id": "release", "do": "release_bonds"}])
    if config["share_energy"]:
        units.append([{"id": "share_q", "if": "partner_hungry", "value": config["share_below"], "yes": "share"},
                      {"id": "share", "do": "share", "value": config["share_amount"]}])
    if config["bond_neighbors"]:
        units.append([{"id": "bond", "do": "bond_neighbors"}])
    for behavior in config["order"]:
        if not config["enabled"][behavior]:
            continue
        if behavior == "eat":
            units.append([{"id": "eat_q", "if": "energy_below", "value": config["eat_below"], "yes": "eat"},
                          {"id": "eat", "do": "eat"}])
        elif behavior == "reproduce":
            units.append([{"id": "grow", "do": "reproduce", "value": config["reproduce_at"]}])
        elif behavior in ("attack", "defend"):
            units.append([{"id": behavior, "do": behavior}])
        else:
            style = "move_to_food" if config["move_style"] == "food" else "wander"
            units.append([{"id": "break", "do": "break_block", "else": "move"},
                          {"id": "move", "do": style, "value": config["move_above"]}])
    units.append([{"id": "wait", "do": "wait"}])
    return units


def config_to_design(config: Any) -> dict:
    """The design that decides exactly like an old composer configuration."""
    config = validate_config(config)
    nodes, entry = [], None
    for unit in reversed(_units(config)):
        for node in unit:
            for port in ("no",) if "if" in node else ("else",):
                if node.get(port) is None and entry is not None and node.get("do") != "wait":
                    node[port] = entry
        nodes[:0] = unit
        entry = unit[0]["id"]
    settings = {key: copy.deepcopy(config[key]) for key in SETTINGS_DEFAULT}
    return validate_design({"flow": {"start": entry, "nodes": nodes}, "settings": settings})


def presets() -> dict:
    """The lab's presets as designs: {name: {label, title, design}}."""
    return {name: {"label": label, "title": title, "design": config_to_design(COMPOSER_PRESETS[name])}
            for name, (label, title) in PRESET_INFO.items()}


DEFAULT_DESIGN = config_to_design(COMPOSER_PRESETS["balanced"])


# ── code generation ──────────────────────────────────────────────────────────

def _call(word: str, node: dict) -> str:
    value = f", {node['value']}" if "value" in node else ""
    return f"b.{word}(cell{value})"


def _describe(spec: Spec, node: dict) -> str:
    return spec.label + (f" {node['value']}" if "value" in node else "")


def design_source(raw: Any) -> str:
    """Readable Python that runs a design (or an old composer configuration)."""
    design = as_design(raw)
    flow, settings = design["flow"], design["settings"]
    nodes = {n["id"]: n for n in flow["nodes"]}
    order = flowgraph.reachable(flow)
    names = {node_id: f"step_{i + 1}" for i, node_id in enumerate(order)}

    def go(node_id: str | None) -> str:
        return f"{names[node_id]}(cell, b)" if node_id in names else "b.wait(cell)"

    lines = ["# 由物种流程图生成。可以直接修改下面的代码，再点“启用代码”；",
             "# 流程图本身不会随代码改变。所有动作的结果和代价仍由服务器裁决。",
             "from cellgame.species.flow import species_program", "", "SETTINGS = {"]
    for key, label in SETTING_LABELS.items():
        lines.append(f"    {key!r}: {settings[key]!r},  # {label}")
    lines += ["}", "", "", "def species_flow(cell, b):",
              '    """开始：每个细胞每一刻都从这里走一遍流程图。"""', f"    return {go(flow['start'])}"]
    for node_id in order:
        node = nodes[node_id]
        lines += ["", "", f"def {names[node_id]}(cell, b):"]
        if "if" in node:
            test = _call(node["if"], node)
            lines += [f"    # 判断：{'不是 ' if node.get('not') else ''}{_describe(CONDITIONS[node['if']], node)}",
                      f"    if {'not ' if node.get('not') else ''}{test}:",
                      f"        return {go(node.get('yes'))}", f"    return {go(node.get('no'))}"]
        elif node["do"] in WORDS.terminal:
            lines += [f"    # 动作：{_describe(ACTIONS[node['do']], node)}", f"    return {_call(node['do'], node)}"]
        else:
            lines += [f"    # 动作：{_describe(ACTIONS[node['do']], node)}；做不到时走下一步",
                      f"    return {_call(node['do'], node)} or {go(node.get('else'))}"]
    lines += ["", "", "decide = species_program(species_flow, SETTINGS)", ""]
    return "\n".join(lines)


def vocabulary() -> dict:
    return flowgraph.vocabulary(WORDS)
