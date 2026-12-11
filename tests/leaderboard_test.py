"""Leaderboard: standings, records, the client's checks, and the live server switch."""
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


def test_client_rejects_malformed_messages():
    good = {"tick": 3, "entries": [{"rank": 1, "player_id": 1, "name": "x" * 60, "color": "#fff", "cells": 2,
                                    "peak": 2, "kills": 0, "alive_ticks": 3, "extinct": False}],
            "records": {"peak": {"name": "x", "value": 2}, "kills": None, "alive_ticks": "bad"}}
    board = read_leaderboard(good)
    assert len(board["entries"][0]["name"]) == 40
    assert board["records"] == {"peak": {"name": "x", "value": 2}, "kills": None, "alive_ticks": None}
    assert read_leaderboard({**good, "entries": [{"name": "x", "cells": "2"}]}) is None
    assert read_leaderboard({"tick": "3", "entries": [], "records": {}}) is None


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


def run_world(leaderboard):
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    server = subprocess.Popen(
        [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(WS_PORT),
         "--http-port", str(SERVER_HTTP), "--tick-ms", "300", "--leaderboard", leaderboard, "--world-size", "96"],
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
    status, state = run_world("on")
    assert status["settings"]["leaderboard"] is True and status["settings"]["world_size"] == 96
    row = status["leaderboard"]["entries"][0]
    assert row["name"] == "ranked" and row["cells"] > 0 and row["alive_ticks"] > 0
    assert state["leaderboard"]["entries"][0]["player_id"] == state["player_id"]
    assert state["world_w"] == 96
    status, state = run_world("off")
    assert status["leaderboard"] is None and state["leaderboard"] is None


def test_default_follows_map_visibility():
    """Standings reveal every species' size, so a hidden map keeps them off unless asked."""
    def board(*args):
        out = subprocess.run([sys.executable, "-m", "server.main", "--check-config", *args], cwd=ROOT,
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
        return next(line.split()[-1] for line in out.splitlines() if "排行榜" in line)
    assert board() == "开"
    assert board("--world-preset", "deep-dive") == "关"
    assert board("--world-preset", "deep-dive", "--leaderboard", "on") == "开"


def main():
    test_default_follows_map_visibility()
    test_standings_and_records()
    test_client_rejects_malformed_messages()
    test_server_switch()
    print("LEADERBOARD TEST PASSED")


if __name__ == "__main__":
    main()
