"""Server entry: start the sim process + asyncio network layer + HTTP
spectator page. Usage:
    python -m server.main [--config server.properties] [--port 8765] [--http-port 8080]
                          [--game-speed normal | --tick-ms 1000] [--world-size 256]
                          [--world-preset NAME | --world-rules FILE] ...

Settings come from the command line, then the --config file (Minecraft-style
server.properties, created with commented defaults if missing), then defaults.
Without --config only the command line and defaults are used.
"""
import argparse
import asyncio
import multiprocessing as mp
import os
import secrets
import signal
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cellgame.server.net import GameServer
from cellgame.server.settings import (GAME_MODES, NATIVE_CHOICES, NATIVE_WORLDS, PRESETS, SCOREBOARD_CHOICES,
                                      SERVER_OPTIONS, SPAWN_MODES, SPEEDS, TITLE, check_scoreboard_title, resolve_scoreboard,
                                      resolve_server_settings)
from cellgame.server.leaderboard import objective_title
from cellgame.server.sim_process import sim_loop
from cellgame.server.world_rules import WorldRuleEngine
from cellgame.shared.manifest import ManifestError, PERCEPTION_MODELS, METRICS, build_manifest
from cellgame.shared.output import print_any_text
from cellgame.shared.properties import PropertiesError, load_properties
from cellgame.shared.world_parameters import DEFAULTS, BOUNDS

HERE = os.path.dirname(os.path.abspath(__file__))
PRESET_FILES = {
    "balanced": os.path.join(HERE, "default_world_rules.py"),
    "lush": os.path.join(HERE, "worlds", "lush.py"),
    "challenging": os.path.join(HERE, "worlds", "challenging.py"),
    "deep-dive": os.path.join(HERE, "worlds", "deep_dive.py"),
    "go": os.path.join(HERE, "worlds", "go.py"),
}


def resolve_manifest(world_rules_path, perception=None, radius=None, metric=None,
                     spectator=None, support=None, size=None):
    """The world rule file's MANIFEST, then the host's overrides."""
    declared = WorldRuleEngine(world_rules_path).ns.get("MANIFEST", {})
    if not isinstance(declared, dict):
        raise ManifestError("世界规则文件中的 MANIFEST 必须是字典")
    overrides = {key: (dict(value) if isinstance(value, dict) else value)
                 for key, value in declared.items()}
    section = overrides.get("perception", {})
    if not isinstance(section, dict):
        raise ManifestError("MANIFEST 中的 perception 必须是字典")
    if (radius is not None or metric is not None) and perception is None:
        perception = section.get("model")
        if perception in (None, "legacy"):
            raise ManifestError("sense-radius / perception-metric 需要 radius 或 blanket 感知")
    if perception is not None:
        new = dict(section) if section.get("model") == perception else {}
        new["model"] = perception
        if radius is not None:
            new["external_radius" if perception == "blanket" else "radius"] = radius
        if metric is not None:
            new["metric"] = metric
        overrides["perception"] = {"model": "legacy"} if perception == "legacy" else new
    if spectator is not None:
        overrides["visibility"] = {**overrides.get("visibility", {}), "spectator": spectator}
    if support is not None:
        overrides["combat"] = {**overrides.get("combat", {}), "bonded_support_percent": support}
    if size is not None:
        overrides["world"] = {**overrides.get("world", {}), "width": size, "height": size}
    return build_manifest(overrides)


def world_parameters_for(settings):
    """Host's settings > the world rule file's WORLD_PARAMETERS > the engine's defaults."""
    given = {key: settings[key] for key in DEFAULTS if settings.get(key) is not None}
    return {**WorldRuleEngine(world_rules_path(settings)).parameters, **given}


def preset_defaults():
    """What each bundled world uses for settings left empty; the observatory's world builder shows it."""
    return {name: {"world_size": resolve_manifest(path)["world"]["width"],
                   "world_parameters": WorldRuleEngine(path).parameters}
            for name, path in PRESET_FILES.items()}


def world_rules_path(settings):
    return settings["world_rules"] or PRESET_FILES[settings["world_preset"]]


def manifest_for(settings):
    return resolve_manifest(world_rules_path(settings), settings["perception"], settings["sense_radius"],
                            settings["perception_metric"], settings["spectator_map"],
                            settings["bonded_support_percent"], settings["world_size"])


def build_parser():
    """Every option defaults to None so that unset options can come from --config."""
    ap = argparse.ArgumentParser(description="CellGame server")
    ap.add_argument("--config", help="server.properties file (created with defaults if missing)")
    ap.add_argument("--check-config", action="store_true",
                    help="validate the settings, print the resulting world and exit")
    ap.add_argument("--port", type=int)
    ap.add_argument("--http-port", type=int)
    ap.add_argument("--host")
    ap.add_argument("--tick-ms", type=int, help="milliseconds per tick; overrides --game-speed")
    ap.add_argument("--game-speed", choices=SPEEDS, help="slow 3000 ms / normal 1000 ms / fast 500 ms per tick")
    ap.add_argument("--world-size", type=int, help="map side length in tiles (16-512)")
    ap.add_argument("--spawn-mode", choices=SPAWN_MODES, help="where new species land")
    ap.add_argument("--spawn-distance", type=int, help="near mode: tiles to the nearest species")
    ap.add_argument("--spawn-x", type=int)
    ap.add_argument("--spawn-y", type=int)
    ap.add_argument("--spawn-radius", type=int, help="point mode: how far from the spawn point")
    ap.add_argument("--scoreboard", choices=SCOREBOARD_CHOICES,
                    help="what the map's scoreboard ranks by: cells / peak / kills / alive, or off")
    ap.add_argument("--scoreboard-title", help="scoreboard heading; empty names it after the objective")
    ap.add_argument("--leaderboard", choices=("on", "off"), help="old switch: on = --scoreboard cells")
    ap.add_argument("--game-mode", choices=GAME_MODES,
                    help="mixed: species programs and live commands / auto: programs only / manual: commands only")
    ap.add_argument("--natives", choices=NATIVE_CHOICES, help="solo: a hunting species joins while one person plays alone; default: solo in balanced and lush worlds")
    ap.add_argument("--go-rules", choices=("on", "off"), help="围棋式四邻域与无气消亡")
    world_options = ap.add_mutually_exclusive_group()
    world_options.add_argument("--world-rules", help="path to a custom world rules file")
    world_options.add_argument("--world-preset", choices=PRESETS, help="choose a bundled world preset")
    ap.add_argument("--seed", type=int,
                    help="world seed; a new random world every start by default")
    ap.add_argument("--record", help="save world playback as a new JSONL file")
    ap.add_argument("--perception", choices=PERCEPTION_MODELS, help="perception model; legacy keeps 0.1.x behavior")
    ap.add_argument("--sense-radius", type=int, help="radius (radius model) or external radius (blanket model)")
    ap.add_argument("--perception-metric", choices=METRICS)
    ap.add_argument("--spectator-map", choices=("full", "none"), help="show the map on the spectator page")
    ap.add_argument("--bonded-support-percent", type=int, help="bonded neighbours' energy added to defence (0-100)")
    for key in DEFAULTS:
        low, high = BOUNDS[key]

        def bounded(value, low=low, high=high):
            try:
                number = int(value)
            except ValueError:
                raise argparse.ArgumentTypeError("需要整数")
            if not low <= number <= high:
                raise argparse.ArgumentTypeError(f"需要 {low}–{high} 的整数")
            return number
        ap.add_argument("--" + key.replace("_", "-"), type=bounded)
    return ap


def load_settings(ap, args):
    props, base = {}, Path.cwd()
    if args.config:
        path = Path(args.config).resolve()
        try:
            props, created = load_properties(path, SERVER_OPTIONS, TITLE)
        except (PropertiesError, OSError) as exc:
            ap.error(f"设置文件 {path} 无效：{exc}")
        if created:
            print(f"[server] 已创建默认设置文件 {path}", flush=True)
        else:
            print(f"[server] 使用设置文件 {path}", flush=True)
        base = path.parent
    settings = resolve_server_settings(args, props, base)
    if settings["game_speed"] != "custom" and "tick-ms" in props and getattr(args, "tick_ms", None) is None:
        print(f"[server] 设置文件里的 tick-ms 只在 game-speed=custom 时生效；当前速度 {settings['game_speed']}", flush=True)
    if settings["go_rules"] == "on":
        if settings["world_rules"] or settings["world_preset"] not in ("balanced", "go"):
            ap.error("旧设置 go-rules=on 只能与均衡预设一起使用；请改为 world-preset=go 或自定义规则文件")
        settings["world_preset"] = "go"
        print("[server] go-rules 已迁移到 world-preset=go；请更新设置文件。", flush=True)
    if settings["world_rules"] and not os.path.exists(settings["world_rules"]):
        ap.error(f"找不到世界规则文件 {settings['world_rules']}")
    return settings


PLAY_LIMITS = {"tick_ms": (100, 600000), "spawn_distance": (12, 512), "spawn_radius": (0, 256)}
GAME_MODE_LABELS = {"mixed": "混合：物种程序 + 实时指挥", "auto": "自动：只有物种程序", "manual": "手动：只有实时指挥"}


def check_play_settings(settings, manifest):
    """Errors in speed and spawn settings that only the world size can reveal; None if valid."""
    for key, (low, high) in PLAY_LIMITS.items():
        if not low <= settings[key] <= high:
            return f"{key.replace('_', '-')} 需要 {low}–{high}"
    for key, side in (("spawn_x", manifest["world"]["width"]), ("spawn_y", manifest["world"]["height"])):
        if settings[key] is not None and not 0 <= settings[key] < side:
            return f"{key.replace('_', '-')} 需要在地图内：0–{side - 1}"
    return None


def spawn_point(settings, manifest):
    """The point-mode spawn point; the map centre for an empty coordinate."""
    width, height = manifest["world"]["width"], manifest["world"]["height"]
    x = settings["spawn_x"] if settings["spawn_x"] is not None else width // 2
    y = settings["spawn_y"] if settings["spawn_y"] is not None else height // 2
    return x, y


def resolve_natives(settings):
    if settings["game_mode"] == "manual":
        return "off"                     # species programs do not run in a manual world
    tuned = not settings["world_rules"] and settings["world_preset"] in NATIVE_WORLDS
    return settings["natives"] or ("solo" if tuned else "off")


def describe_scoreboard(settings):
    if settings["scoreboard"] == "off":
        return "关"
    title = settings["scoreboard_title"] or objective_title(settings["scoreboard"])
    return f"开：{title}（按 {settings['scoreboard']} 排名）"


def describe_spawn(settings, manifest):
    mode = settings["spawn_mode"]
    if mode == "near":
        return f"离最近的物种约 {settings['spawn_distance']} 格"
    if mode == "point":
        x, y = spawn_point(settings, manifest)
        return f"出生点 ({x}, {y}) 附近 {settings['spawn_radius']} 格内"
    return {"spread": "尽量远离其他物种", "random": "随机位置"}[mode]


def describe_economy(world_parameters):
    p = world_parameters
    return f"移动 {p['move_cost']} · 攻击 {p['attack_cost']} · 繁殖 {p['reproduce_cost']} · 进食最多 +{p['eat_gain']}"


def describe(settings, manifest, world_parameters):
    rules = settings["world_rules"] or f"预设 {settings['world_preset']}"
    perception = manifest["perception"]
    return "\n".join([
        f"  世界      {manifest['name']} ({rules})",
        f"  感知      {perception}",
        f"  观察页地图 {manifest['visibility']['spectator']}",
        f"  相连支援   {manifest['combat']['bonded_support_percent']}%",
        f"  地图      {manifest['world']['width']}×{manifest['world']['height']}",
        f"  经济      {describe_economy(world_parameters)}",
        f"  速度      {settings['game_speed']}：每 {settings['tick_ms']} 毫秒一个时刻",
        f"  出生      {describe_spawn(settings, manifest)}",
        f"  计分板    {describe_scoreboard(settings)}",
        f"  游戏模式   {GAME_MODE_LABELS[settings['game_mode']]}",
        f"  原住民    {'一个人玩时来一个' if settings['natives'] == 'solo' else '没有'}",
        f"  地址      ws://{settings['host']}:{settings['port']}   观察页 http://localhost:{settings['http_port']}/",
    ])


def main():
    print_any_text()
    ap = build_parser()
    args = ap.parse_args()
    settings = load_settings(ap, args)
    for key in ("port", "http_port"):
        if not 1 <= settings[key] <= 65535:
            ap.error(f"{key} 需要 1–65535")
    if settings["port"] == settings["http_port"]:
        ap.error("游戏端口和观察页端口不能相同")
    if settings["record"] and os.path.exists(settings["record"]):
        ap.error("--record must name a new file; existing recordings are not overwritten")
    try:
        manifest = manifest_for(settings)
    except ManifestError as exc:
        ap.error(f"世界清单无效: {exc}")
    try:
        world_parameters = world_parameters_for(settings)
    except ValueError as exc:
        ap.error(f"世界规则文件 {world_rules_path(settings)}：{exc}")
    if args.leaderboard is not None and args.scoreboard is None:
        settings["scoreboard"] = None   # the old switch on the command line beats the file
    settings["scoreboard"] = resolve_scoreboard(settings, manifest["visibility"]["spectator"] == "full")
    settings["leaderboard"] = "off" if settings["scoreboard"] == "off" else "on"
    problem = check_scoreboard_title(settings["scoreboard_title"]) or check_play_settings(settings, manifest)
    if problem:
        ap.error(problem)
    settings["natives"] = resolve_natives(settings)
    fixed_seed = settings["seed"] is not None
    if not fixed_seed:
        settings["seed"] = secrets.randbelow(2 ** 31)
    if args.check_config:
        print("[server] 设置有效：\n" + describe(settings, manifest, world_parameters), flush=True)
        return
    # A known seed would let players rebuild a private world's food map.
    if not fixed_seed and manifest["visibility"]["spectator"] == "full":
        print(f"[server] 这个世界的种子是 {settings['seed']}；想再来一次，在 server.properties 里写 seed={settings['seed']}", flush=True)
    run_server(settings, manifest, world_parameters)


async def run_until_signal(server):
    """Run the game until Ctrl+C or a stop request, then close it in order.

    The handler only leaves the loop a message. Raising SystemExit in it, at
    whatever point the loop is, can drop a callback that a task waits for, and
    then the server never ends and keeps its ports.
    """
    loop, game = asyncio.get_running_loop(), asyncio.ensure_future(server.run())
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: loop.call_soon_threadsafe(game.cancel))
    await asyncio.wait([game])
    if not game.cancelled():
        game.result()      # it failed by itself, e.g. the port is taken


def run_server(settings, manifest, world_parameters):
    rules_path = world_rules_path(settings)
    # "fork" does not exist on Windows; "spawn" works on both.
    ctx = mp.get_context("spawn" if sys.platform == "win32" else "fork")
    cmd_queue = ctx.Queue()
    event_queue = ctx.Queue()
    config = {
        "world_w": manifest["world"]["width"], "world_h": manifest["world"]["height"],
        "manifest": manifest,
        "tick_ms": settings["tick_ms"],
        # deadline is 2500/3000 of the tick, whatever the tick length is
        "deadline_ms": int(settings["tick_ms"] * 2500 / 3000),
        "epoch_interval": 10,
        "world_rules_path": rules_path,
        "seed": settings["seed"],
        "record_path": settings["record"],
        "world_parameters": world_parameters,
        "spawn": {"mode": settings["spawn_mode"], "distance": settings["spawn_distance"],
                  "point": spawn_point(settings, manifest), "radius": settings["spawn_radius"]},
    }
    sim = ctx.Process(target=sim_loop, args=(cmd_queue, event_queue, config), daemon=True)
    sim.start()

    selected = os.path.normcase(os.path.abspath(rules_path))
    preset = next((name for name, path in PRESET_FILES.items()
                   if os.path.normcase(os.path.abspath(path)) == selected), "custom")
    server = GameServer(cmd_queue, event_queue, host=settings["host"],
                        port=settings["port"], http_port=settings["http_port"],
                        sim_proc=sim, world_config={
                            "tick_ms": settings["tick_ms"], "seed": settings["seed"],
                            "world_rule": os.path.basename(rules_path),
                            "world_preset": preset, "world_parameters": world_parameters,
                            "perception": manifest["perception"],
                            "game_speed": settings["game_speed"],
                            "world_size": manifest["world"]["width"],
                            "presets": preset_defaults(),
                            "spawn": describe_spawn(settings, manifest),
                            "spawn_settings": {"mode": settings["spawn_mode"], "distance": settings["spawn_distance"],
                                               "radius": settings["spawn_radius"], "x": settings["spawn_x"],
                                               "y": settings["spawn_y"]},
                            "leaderboard": settings["leaderboard"] == "on",
                            "scoreboard": settings["scoreboard"],
                            "scoreboard_title": (None if settings["scoreboard"] == "off" else
                                                 settings["scoreboard_title"] or objective_title(settings["scoreboard"])),
                            "game_mode": settings["game_mode"], "natives": settings["natives"],
                        }, manifest=manifest)

    try:
        asyncio.run(run_until_signal(server))
    finally:
        cmd_queue.put(("shutdown",))
        sim.join(timeout=2)
        if sim.is_alive():
            sim.terminate()
            sim.join(timeout=2)


if __name__ == "__main__":
    main()
