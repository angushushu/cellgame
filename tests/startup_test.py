"""Start-up order: a client started before its server connects by itself.

Start-Game.bat launches the server and the client at the same moment, and
players may double-click Start-Client.bat first. The client must keep trying
the configured server and join once it is up, without anyone clicking
"connect" in the species lab.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS_PORT, SERVER_HTTP, CLIENT_HTTP = 19465, 19466, 19467
SERVER_DELAY = 5      # seconds the server starts after the client
CONNECT_TIMEOUT = 40  # seconds the client gets to join after that


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=3) as response:
        return json.loads(response.read())


def wait_for(probe, timeout: float, what: str):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = probe()
            if value:
                return value
        except OSError:
            pass
        time.sleep(0.5)
    raise AssertionError(f"timed out waiting for {what}")


def main() -> None:
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    client = subprocess.Popen(
        [sys.executable, "-m", "client.main", "--server", f"ws://127.0.0.1:{WS_PORT}",
         "--name", "early", "--http-port", str(CLIENT_HTTP)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server = None
    try:
        state = wait_for(lambda: get_json(f"http://127.0.0.1:{CLIENT_HTTP}/api/state"), 30, "the species lab")
        assert not state["connected"], "no server yet, so the client cannot be connected"
        time.sleep(SERVER_DELAY)
        server = subprocess.Popen(
            [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(WS_PORT),
             "--http-port", str(SERVER_HTTP), "--tick-ms", "300"],
            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for(lambda: get_json(f"http://127.0.0.1:{CLIENT_HTTP}/api/state")["connected"],
                 CONNECT_TIMEOUT, "the client to join the late server")
        players = wait_for(lambda: get_json(f"http://127.0.0.1:{SERVER_HTTP}/api/players")["players"],
                           20, "the player to appear on the server")
        assert any(p["name"] == "early" for p in players), players
    finally:
        for process in (client, server):
            if process is not None:
                process.terminate()
                process.wait(timeout=10)
    print("STARTUP ORDER TEST PASSED")


if __name__ == "__main__":
    main()
