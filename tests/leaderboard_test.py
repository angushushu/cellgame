"""Scoreboard: standings, objectives, records, the client's checks, settings, world notices and the live server."""
import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cellgame.client.net import read_leaderboard
from cellgame.server.leaderboard import Leaderboard
from cellgame.server.settings import check_scoreboard_title, resolve_scoreboard

WS_PORT, SERVER_HTTP, CLIENT_HTTP = 19565, 19566, 19567


def test_standings_and_records():
    board = Leaderboard()
    board.join(1)
    board.join(2)
    names = {1: "grazer", 2: "hunter"}
    board.update(1, {1: 20, 2: 20}, {}, names)
    board.update(2, {1: 30, 2: 18}, {2: 3}, names)
    board.update(3, {1: 25}, {2: 2}, names)            # hunter dies out
    payload = board.payload({1: {"name": "grazer", "color": "#fff"}, 2: {"name": "hunter"}})
    first, second = payload["entries"]
    assert (first["name"], first["cells"], first["peak"], first["alive_ticks"]) == ("grazer", 25, 30, 3)
    assert (second["name"], second["extinct"], second["kills"], second["alive_ticks"]) == ("hunter", True, 5, 2)
    assert payload["records"]["peak"] == {"name": "grazer", "value": 30}
    assert payload["records"]["kills"] == {"name": "hunter", "value": 5}
    board.leave(2)
    board.join(3)                                      # hunter reseeds under a new id
    board.update(4, {1: 25, 3: 20}, {}, {1: "grazer", 3: "hunter"})
    payload = board.payload({1: {"name": "grazer"}, 3: {"name": "hunter"}})
    assert [e["player_id"] for e in payload["entries"]] == [1, 3]
    assert payload["records"]["kills"] == {"name": "hunter", "value": 5}, "records outlive a reseed"
    assert payload["entries"][1]["kills"] == 0


def test_objectives():
    """Other objectives rank by their total, which an extinct species keeps."""
    board = Leaderboard(objective="kills", title="猎手榜")
    for pid in (1, 2, 3):
        board.join(pid)
    names = {1: "grazer", 2: "hunter", 3: "late"}
    board.update(1, {1: 30, 2: 5, 3: 4}, {2: 4, 3: 1}, names)
    board.update(2, {1: 30, 3: 4}, {}, names)          # hunter dies out with the most kills
    payload = board.payload({pid: {"name": n} for pid, n in names.items()})
    assert (payload["objective"], payload["field"], payload["title"]) == ("kills", "kills", "猎手榜")
    assert [e["name"] for e in payload["entries"]] == ["hunter", "late", "grazer"]
    assert payload["entries"][0]["extinct"] is True
    assert Leaderboard(objective="alive").title == "存活刻数"
    try:
        Leaderboard(objective="speed")
        raise AssertionError("an unknown objective must be refused")
    except ValueError:
        pass


def test_settings():
    assert resolve_scoreboard({}, True) == "cells" and resolve_scoreboard({}, False) == "off"
    assert resolve_scoreboard({"leaderboard": "on"}, False) == "cells", "the old switch still works"
    assert resolve_scoreboard({"leaderboard": "off"}, True) == "off"
    assert resolve_scoreboard({"leaderboard": "on", "scoreboard": "peak"}, True) == "peak"
    assert check_scoreboard_title(None) is None and check_scoreboard_title("最强物种") is None
    assert "24" in check_scoreboard_title("x" * 25)
    assert check_scoreboard_title("a\nb") is not None


def test_client_rejects_malformed_messages():
    good = {"tick": 3, "entries": [{"rank": 1, "player_id": 1, "name": "x" * 60, "color": "#fff", "cells": 2,
                                    "peak": 2, "kills": 0, "alive_ticks": 3, "extinct": False}],
            "records": {"peak": {"name": "x", "value": 2}, "kills": None, "alive_ticks": "bad"}}
    board = read_leaderboard(good)
    assert len(board["entries"][0]["name"]) == 40
    assert board["records"] == {"peak": {"name": "x", "value": 2}, "kills": None, "alive_ticks": None}
    assert read_leaderboard({**good, "entries": [{"name": "x", "cells": "2"}]}) is None
    assert read_leaderboard({"tick": "3", "entries": [], "records": {}}) is None
    assert (board["objective"], board["field"], board["title"]) == ("cells", "cells", None), "older servers"
    board = read_leaderboard({**good, "objective": "alive", "title": "t" * 40})
    assert (board["objective"], board["field"], len(board["title"])) == ("alive", "alive_ticks", 24)
    assert read_leaderboard({**good, "objective": "speed"})["objective"] == "cells"


def get(url):
    with urllib.request.urlopen(url, timeout=3) as response:
        return json.loads(response.read())


def wait_for(probe, timeout=30):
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


def run_world(*flags):
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    server = subprocess.Popen(
        [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(WS_PORT),
         "--http-port", str(SERVER_HTTP), "--tick-ms", "300", *flags, "--world-size", "96"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    client = subprocess.Popen(
        [sys.executable, "-m", "client.main", "--server", f"ws://127.0.0.1:{WS_PORT}", "--name", "ranked",
         "--http-port", str(CLIENT_HTTP)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_for(lambda: get(f"http://127.0.0.1:{CLIENT_HTTP}/api/state")["tick"] > 3)
        status = get(f"http://127.0.0.1:{SERVER_HTTP}/api/players")
        state = get(f"http://127.0.0.1:{CLIENT_HTTP}/api/state")
        return status, state
    finally:
        for process in (client, server):
            process.terminate()
            process.wait(timeout=10)


def test_server_switch():
    status, state = run_world("--leaderboard", "on")
    assert status["settings"]["leaderboard"] is True and status["settings"]["world_size"] == 96
    assert status["settings"]["scoreboard"] == "cells" and status["leaderboard"]["title"] == "细胞数"
    notices = [m for m in state["chat_messages"] if m.get("system")]
    assert any(m["text"] == "ranked 加入了世界" and m["name"] == "世界" for m in notices), notices
    row = status["leaderboard"]["entries"][0]
    assert row["name"] == "ranked" and row["cells"] > 0 and row["alive_ticks"] > 0
    assert state["leaderboard"]["entries"][0]["player_id"] == state["player_id"]
    assert state["world_w"] == 96
    status, state = run_world("--leaderboard", "off")
    assert status["leaderboard"] is None and state["leaderboard"] is None
    status, state = run_world("--scoreboard", "alive", "--scoreboard-title", "长寿榜")
    assert (status["leaderboard"]["objective"], status["leaderboard"]["title"]) == ("alive", "长寿榜")
    assert (state["leaderboard"]["field"], state["leaderboard"]["title"]) == ("alive_ticks", "长寿榜")


def test_default_follows_map_visibility():
    """Standings reveal every species' size, so a hidden map keeps them off unless asked."""
    def board(*args):
        out = subprocess.run([sys.executable, "-m", "server.main", "--check-config", *args], cwd=ROOT,
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
        return next(line.split(None, 1)[1] for line in out.splitlines() if "计分板" in line)
    assert board().startswith("开：细胞数")
    assert board("--world-preset", "deep-dive") == "关"
    assert board("--world-preset", "deep-dive", "--leaderboard", "on").startswith("开")
    assert board("--scoreboard", "kills", "--scoreboard-title", "猎手榜") == "开：猎手榜（按 kills 排名）"


def main():
    test_default_follows_map_visibility()
    test_standings_and_records()
    test_objectives()
    test_settings()
    test_client_rejects_malformed_messages()
    test_server_switch()
    print("LEADERBOARD TEST PASSED")


if __name__ == "__main__":
    main()
