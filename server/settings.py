"""server.properties: the options a host can set without touching code.

Simple worlds are configured here; anything beyond these options goes in a
Python world-rules file (``world-rules=``) that defines MANIFEST,
WORLD_PARAMETERS, on_epoch and on_event (docs/world_rules_zh.md, docs/WORLD_MANIFEST_zh.md).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from celltide.shared.manifest import METRICS, PERCEPTION_MODELS
from celltide.shared.properties import Option, resolve
from celltide.shared.world_parameters import BOUNDS, DEFAULTS

PRESETS = ("balanced", "lush", "challenging", "deep-dive", "go")
SPEED_TICK_MS = {"slow": 3000, "normal": 1000, "fast": 500}   # game-speed -> milliseconds per tick
SPEEDS = (*SPEED_TICK_MS, "custom")
CUSTOM_TICK_MS = 1000         # game-speed=custom without a tick-ms
SPAWN_MODES = ("near", "spread", "random", "point")
GAME_MODES = ("mixed", "auto", "manual")   # who steers the cells; see docs/COMMAND_zh.md
NATIVE_CHOICES = ("solo", "off")           # server/natives.py
NATIVE_WORLDS = ("balanced", "lush")       # solo unless set; the other worlds are hard enough alone
# What the scoreboard in the map's corner ranks by (like Minecraft's sidebar objective).
SCOREBOARD_OBJECTIVES = ("cells", "peak", "kills", "alive")
SCOREBOARD_CHOICES = (*SCOREBOARD_OBJECTIVES, "off")
SCOREBOARD_TITLE_MAX = 24
TITLE = "Cell Tide 服务器设置（server.properties）"

_ECONOMY_HELP = {
    "move_cost": "移动一格消耗的能量", "attack_cost": "攻击细胞消耗的能量",
    "push_cost": "推动方块时每个接触方块的移动细胞额外消耗的能量",
    "block_attack_cost": "破坏方块消耗的能量",
    "reproduce_cost": "繁殖时父细胞消耗的能量", "change_cost": "改变细胞类型（如变装甲）消耗的能量",
    "reproduce_min_energy": "繁殖所需的最低能量（物种设置无法低于它）", "child_energy": "新生细胞的初始能量",
    "eat_gain": "每次进食最多获得的能量", "attack_reward_percent": "击败敌方细胞后获得其能量的百分比",
    "armor_defense_bonus": "装甲细胞的额外防御", "armor_move_surcharge": "装甲细胞移动的额外消耗",
    "bonded_eat_bonus": "相连细胞（至少有一个连接）每次进食额外获得的能量，不消耗食物；0 关闭",
}

SERVER_OPTIONS = (
    Option("server-ip", "host", "str", "0.0.0.0", "监听地址；0.0.0.0 允许局域网玩家加入，127.0.0.1 只允许本机", "网络"),
    Option("server-port", "port", "int", 8765, "游戏端口，玩家连接 ws://服务器IP:这个端口", "网络", low=1, high=65535),
    Option("web-port", "http_port", "int", 8080, "服务器观察页面的端口：http://localhost:这个端口/", "网络", low=1, high=65535),
    Option("world-preset", "world_preset", "choice", "balanced",
           "内置世界：balanced 均衡 / lush 丰饶 / challenging 挑战 / deep-dive 深潜 / go 围棋生态",
           "世界", choices=PRESETS),
    Option("go-rules", "go_rules", "choice", "off", "旧版兼容：on 将均衡世界迁移到 go 预设；推荐使用 world-preset=go", "世界", choices=("on", "off")),
    Option("world-rules", "world_rules", "path", None,
           "可选：Python 世界规则文件（相对于本文件的路径）；填写后取代 world-preset。"
           "文件可定义 MANIFEST、WORLD_PARAMETERS、on_epoch、on_event", "世界"),
    Option("world-size", "world_size", "int", None,
           "地图边长（格），留空使用世界预设的大小（均衡和深潜为 128，其他为 256）；越大越适合多人，也越耗电脑性能",
           "世界", low=16, high=512),
    Option("game-speed", "game_speed", "choice", "normal",
           "世界速度：slow 慢（3 秒一刻）/ normal 正常（1 秒）/ fast 快（0.5 秒）/ custom 使用下面的 tick-ms",
           "世界", choices=SPEEDS),
    Option("tick-ms", "tick_ms", "int", None,
           "game-speed=custom 时每个时刻的毫秒数（旧设置文件只写了 tick-ms 时也使用它）", "世界", low=100, high=600000),
    Option("seed", "seed", "int", None, "世界种子；留空时每次启动都是新的世界（种子写在启动日志里）", "世界",
           low=0, high=4294967295),
    Option("record", "record", "path", None, "可选：把世界回放保存到这个新文件（不会覆盖已有文件）", "世界"),
    Option("spawn-mode", "spawn_mode", "choice", "near",
           "新物种落在哪里：near 离最近的物种约 spawn-distance 格 / spread 尽量远离其他物种 / "
           "random 随机 / point 出生点 spawn-x,spawn-y 附近", "出生", choices=SPAWN_MODES),
    Option("spawn-distance", "spawn_distance", "int", 20,
           "near 模式下离最近物种的距离（格）；20 时通常一两百步内相遇，越小越早", "出生", low=12, high=512),
    Option("spawn-x", "spawn_x", "int", None, "point 模式的出生点 x，留空为地图中心", "出生", low=0, high=511),
    Option("spawn-y", "spawn_y", "int", None, "point 模式的出生点 y，留空为地图中心", "出生", low=0, high=511),
    Option("spawn-radius", "spawn_radius", "int", 24,
           "point 模式下新物种离出生点最远多少格", "出生", low=0, high=256),
    Option("game-mode", "game_mode", "choice", "mixed",
           "游戏模式：mixed 混合（物种程序照常运行，玩家也能实时圈选下令）/ auto 自动（只有物种程序，"
           "适合编程对战）/ manual 手动（物种程序不运行，细胞全听玩家指挥，适合慢速世界）", "玩法",
           choices=GAME_MODES),
    Option("natives", "natives", "choice", None,
           "原住民：solo 只有一名玩家时，来一个捕食者物种作对手 / off 没有；留空时均衡和丰饶世界为 solo，"
           "其他世界为 off；手动模式下始终没有", "玩法",
           choices=NATIVE_CHOICES),
    Option("scoreboard", "scoreboard", "choice", None,
           "地图右上角的计分板按什么排名：cells 细胞数 / peak 峰值 / kills 击败的敌方细胞 / alive 存活刻数 / "
           "off 关闭；留空时地图公开的世界按细胞数，地图不公开的世界（如深潜）关闭，以免泄露各物种的规模", "玩法",
           choices=SCOREBOARD_CHOICES),
    Option("scoreboard-title", "scoreboard_title", "str", None,
           f"计分板标题（最多 {SCOREBOARD_TITLE_MAX} 个字），留空按排名项自动命名", "玩法"),
    Option("leaderboard", "leaderboard", "choice", None,
           "旧设置，保留兼容：on 等于 scoreboard=cells，off 等于 scoreboard=off；同时写了 scoreboard 时以它为准",
           "玩法", choices=("on", "off")),
    Option("perception", "perception", "choice", None,
           "感知方式，留空则用世界本身的设置：legacy 全图 / radius 半径 / blanket 毯感知", "感知与可见性",
           choices=PERCEPTION_MODELS),
    Option("sense-radius", "sense_radius", "int", None, "radius 的感知半径，或 blanket 边界细胞的外部感知半径",
           "感知与可见性", low=1, high=8),
    Option("perception-metric", "perception_metric", "choice", None, "感知范围形状：chebyshev 方形 / euclidean 圆形",
           "感知与可见性", choices=METRICS),
    Option("spectator-map", "spectator_map", "choice", None, "观察页面是否显示地图：full 显示 / none 不显示（防止看全图作弊）",
           "感知与可见性", choices=("full", "none")),
    Option("bonded-support-percent", "bonded_support_percent", "int", None,
           "相连细胞的整体防御：防御额外加上相连邻居能量的百分比（0 关闭）", "战斗", low=0, high=100),
    # Empty means "whatever the chosen world declares" (WORLD_PARAMETERS in its rule file).
    *(Option(key.replace("_", "-"), key, "int", None, _ECONOMY_HELP[key], "经济参数（留空使用世界预设的值）",
             low=BOUNDS[key][0], high=BOUNDS[key][1]) for key in DEFAULTS),
)


def resolve_server_settings(args: Any, props: dict[str, Any], base_dir: Path) -> dict[str, Any]:
    """Command line > server.properties > defaults.

    A world chosen on the command line (--world-preset or --world-rules) wins
    over the file's choice; in the file, world-rules wins over world-preset.
    """
    settings = resolve(args, props, SERVER_OPTIONS, base_dir, skip=("world_rules", "world_preset"))
    cli_rules, cli_preset = getattr(args, "world_rules", None), getattr(args, "world_preset", None)
    if cli_rules is not None or cli_preset is not None:
        settings["world_rules"], settings["world_preset"] = cli_rules, cli_preset or "balanced"
    else:
        file_rules = props.get("world-rules")
        settings["world_rules"] = str((Path(base_dir) / file_rules).resolve()) if file_rules else None
        settings["world_preset"] = props.get("world-preset", "balanced")
    settings["tick_ms"] = resolve_tick_ms(args, props)
    if getattr(args, "tick_ms", None) is not None or (
            "game-speed" not in props and getattr(args, "game_speed", None) is None and "tick-ms" in props):
        settings["game_speed"] = "custom"
    return settings


def resolve_tick_ms(args: Any, props: dict[str, Any]) -> int:
    """Milliseconds per tick.

    --tick-ms wins; then the chosen game-speed; a file that sets tick-ms but no
    game-speed (written before game-speed existed) keeps its tick-ms.
    """
    cli_tick, cli_speed = getattr(args, "tick_ms", None), getattr(args, "game_speed", None)
    if cli_tick is not None:
        return cli_tick
    speed = cli_speed or props.get("game-speed")
    if speed is None:
        return props.get("tick-ms", SPEED_TICK_MS["normal"])
    if speed == "custom":
        return props.get("tick-ms", CUSTOM_TICK_MS)
    return SPEED_TICK_MS[speed]


def resolve_scoreboard(settings: dict[str, Any], map_public: bool) -> str:
    """The scoreboard objective: scoreboard wins, then the old leaderboard switch,
    then the map's visibility (standings reveal every species' size)."""
    if settings.get("scoreboard") is not None:
        return settings["scoreboard"]
    if settings.get("leaderboard") is not None:
        return "cells" if settings["leaderboard"] == "on" else "off"
    return "cells" if map_public else "off"


def check_scoreboard_title(title: str | None) -> str | None:
    """A problem with the scoreboard title, or None when it is fine."""
    if title is None:
        return None
    if len(title) > SCOREBOARD_TITLE_MAX:
        return f"scoreboard-title 最多 {SCOREBOARD_TITLE_MAX} 个字"
    if any(not ch.isprintable() for ch in title):
        return "scoreboard-title 不能含控制字符"
    return None
