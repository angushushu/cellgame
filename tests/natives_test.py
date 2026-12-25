"""The native species that keeps a lone player company (server.properties natives=solo|off)."""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from celltide.server.natives import ARRIVE_TICKS, NATIVE_NAME, NATIVE_PRESET, RETURN_TICKS, Visits, local_url
from celltide.shared.profiles import validate_profile
from celltide.species.flow_design import design_source, presets

WS_PORT, SERVER_HTTP, CLIENT_HTTP = 18997, 18998, 18999


def test_visits():
    visits = Visits()
    assert visits.decide(5, set(), False, 0) is None, "an empty world stays empty"
    assert visits.decide(10, {1}, False, 0) is None, "a newcomer gets a head start"
    assert visits.decide(10 + ARRIVE_TICKS - 1, {1}, False, 0) is None
    assert visits.decide(10 + ARRIVE_TICKS, {1}, False, 0) == "come"
    assert visits.decide(40, {1}, True, 0) is None, "connected, but its cells are not on the map yet"
    assert visits.decide(41, {1}, True, 20) is None
    assert visits.decide(50, {1, 3}, True, 30) is None, "a second person does not chase it away"
    assert visits.decide(90, {1}, True, 0) == "leave", "it died out"
    assert visits.decide(91, {1}, False, 0) is None
    assert visits.decide(90 + RETURN_TICKS, {1}, False, 0) == "come"
    assert visits.decide(200, {1}, True, 25) is None
    assert visits.decide(201, {4}, True, 400) == "leave", "a reseeded player gets a new game, not a giant next door"
    assert visits.decide(202, {4}, False, 0) is None
    assert visits.decide(202 + ARRIVE_TICKS, {4, 5}, False, 0) is None, "two people have each other"
    assert visits.decide(300, {5}, False, 0) is None
    assert visits.decide(300 + ARRIVE_TICKS, {5}, False, 0) == "come"


def test_addresses_and_design():
    assert local_url("0.0.0.0", 8765) == local_url("", 8765) == "ws://127.0.0.1:8765"
    assert local_url("192.168.1.5", 9000) == "ws://192.168.1.5:9000"
    assert local_url("::", 8765) == "ws://[::1]:8765"
    assert validate_profile(NATIVE_NAME, "#67C9EA")[0] == NATIVE_NAME
    assert presets()[NATIVE_PRESET]["label"] in NATIVE_NAME, "the name says which flowchart it runs"
    compile(design_source(presets()[NATIVE_PRESET]["design"]), "native", "exec")


def get(port, path, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


def wait_for(probe, what, seconds=40):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            result = probe()
            if result:
                return result
        except OSError:
            pass
        time.sleep(0.15)
    raise AssertionError(f"timed out: {what}")


def players():
    return {p["name"]: p for p in get(SERVER_HTTP, "/api/players")["players"] if p["cells"]}


def test_live_world():
    """Alone: it comes, and leaves with the player, quietly. Manual worlds and natives=off have none."""
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    server = subprocess.Popen(
        [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(WS_PORT), "--http-port", str(SERVER_HTTP),
         "--tick-ms", "200", "--world-size", "96"], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    client = subprocess.Popen(
        [sys.executable, "-m", "client.main", "--server", f"ws://127.0.0.1:{WS_PORT}", "--name", "alone",
         "--http-port", str(CLIENT_HTTP)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_for(lambda: "alone" in players(), "the player joins")
        both = wait_for(lambda: (p := players()) and NATIVE_NAME in p and p, "the native joins")
        assert both["alone"]["player_id"] == 1, "the person comes first"
        # It plays: only its rules make it grow past the 20 cells it starts with.
        wait_for(lambda: players()[NATIVE_NAME]["cells"] > 24, "the native acts")
        assert get(CLIENT_HTTP, "/api/disconnect", {})["ok"]
        wait_for(lambda: not get(SERVER_HTTP, "/api/players")["players"], "the native leaves with the player")
        assert server.poll() is None
    finally:
        client.terminate()
        client.wait(timeout=10)
        server.terminate()
        log = server.communicate(timeout=15)[0].decode("utf-8", "replace")
    before_exit = log.split("SystemExit")[0].split("KeyboardInterrupt")[0]
    assert "connection handler failed" not in before_exit and "原住民出错" not in log, log


def test_settings():
    def line(*args):
        out = subprocess.run([sys.executable, "-m", "server.main", "--check-config", *args], cwd=ROOT, check=True,
                             capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"}).stdout
        return next(row.split(None, 1)[1] for row in out.splitlines() if "原住民" in row)
    assert line() == line("--world-preset", "lush") == "一个人玩时来一个"
    assert line("--natives", "off") == line("--game-mode", "manual") == "没有"
    # Worlds that are hard enough alone have none unless the host asks for it.
    assert line("--world-preset", "deep-dive") == line("--world-rules", "server/default_world_rules.py") == "没有"
    assert line("--world-preset", "deep-dive", "--natives", "solo") == "一个人玩时来一个"


def main():
    test_visits()
    test_addresses_and_design()
    test_settings()
    test_live_world()
    print("NATIVES TEST PASSED")


if __name__ == "__main__":
    main()
