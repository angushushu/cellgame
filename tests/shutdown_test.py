"""The server and its sim process exit promptly, whatever they are doing when the stop signal comes.

Each case runs the real server in a subprocess that signals itself with
signal.raise_signal, which reaches the Python handler on Windows as well.
"""
import base64
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS_PORT, HTTP_PORT = 19585, 19586
EXIT_SECONDS = 9    # the server's own limits add up to less than this

PRELUDE = """
import multiprocessing, signal, sys, threading
import server.main as entry
from celltide.server.net import GameServer

def stop():
    print("STOPPING", flush=True)
    signal.raise_signal(signal.SIGTERM)

def main():
    prepare()
    entry.main()
    print("SIMS LEFT", len(multiprocessing.active_children()), flush=True)
"""

# The signal arrives while the loop is part way through closing a connection.
DURING_CLOSE = """
def prepare():
    from websockets.asyncio.connection import Connection
    original = Connection.connection_lost
    def connection_lost(self, exc):
        stop()
        original(self, exc)
    Connection.connection_lost = connection_lost
"""

# The sim is gone, as after a signal to the whole process group: no more events.
DEAD_SIM = """
def prepare():
    original = GameServer.apply_snapshot
    def apply_snapshot(self, arrays):
        original(self, arrays)
        self.sim_proc.kill()
        threading.Timer(1.5, stop).start()
    GameServer.apply_snapshot = apply_snapshot
"""

# The signal arrives before the event loop exists.
BEFORE_LOOP = """
def prepare():
    original = entry.asyncio.run
    def run(coroutine):
        stop()
        return original(coroutine)
    entry.asyncio.run = run
"""

# The signal arrives while a client is connected, twice as from an impatient Ctrl+C.
WITH_CLIENT = """
def prepare():
    original = GameServer.handle_spectator
    async def handle_spectator(self, ws, **options):
        for delay in (1, 1.2):
            threading.Timer(delay, stop).start()
        await original(self, ws, **options)
    GameServer.handle_spectator = handle_spectator
"""

# The signal arrives while the native species, a client in the server itself, plays.
WITH_NATIVE = """
def prepare():
    from celltide.server.natives import Natives, Visits
    Visits.decide = lambda self, tick, others, here, cells: None if here else "come"
    original = Natives.step
    async def step(self):
        await original(self)
        if self.session is not None and self.server.cells_of(self.state.player_id):
            stop()
    Natives.step = step
"""


def start(prepare, *flags):
    # -c code is not re-imported by the spawned sim process on Windows.
    code = PRELUDE + prepare + "\nmain()\n"
    return subprocess.Popen(
        [sys.executable, "-c", code, "--host", "127.0.0.1", "--port", str(WS_PORT),
         "--http-port", str(HTTP_PORT), "--world-size", "64", *flags],
        cwd=ROOT, env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")


def wait_ready(process, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline and process.poll() is None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{HTTP_PORT}/api/players", timeout=3) as response:
                if json.loads(response.read())["world_ready"]:
                    return
        except OSError:
            pass
        time.sleep(0.1)
    raise AssertionError("the server did not start")


def open_websocket(path):
    """A client that joins and then never answers, not even the closing handshake."""
    sock = socket.create_connection(("127.0.0.1", WS_PORT), timeout=10)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{WS_PORT}\r\nUpgrade: websocket\r\n"
                  f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    assert b" 101 " in sock.recv(1024)
    return sock


def assert_stops(process):
    """Wait for "STOPPING", then for a clean exit of both processes within the limit."""
    lines = []
    for line in process.stdout:
        lines.append(line)
        if line.startswith("STOPPING"):
            break
    started = time.time()
    try:
        output, _ = process.communicate(timeout=EXIT_SECONDS)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"still running {EXIT_SECONDS} s after the signal:\n{''.join(lines)}") from None
    output = "".join(lines) + output
    assert process.returncode == 0, output
    assert "STOPPING" in output and "SIMS LEFT 0" in output, output
    return time.time() - started


def run_case(prepare, *flags, path=None, hang_up=False):
    process = start(prepare, *flags)
    sock = None
    try:
        if path is not None:
            wait_ready(process)
            sock = open_websocket(path)
            if hang_up:
                sock.close()
        return assert_stops(process)
    finally:
        if sock is not None:
            sock.close()
        if process.poll() is None:
            process.kill()     # the sim notices and exits by itself
            process.wait(timeout=10)
        process.stdout.close()


def test_signal_while_closing_a_connection():
    run_case(DURING_CLOSE, "--tick-ms", "300", path="/", hang_up=True)


def test_signal_after_the_sim_died():
    run_case(DEAD_SIM, "--tick-ms", "300")


def test_signal_before_the_loop_starts():
    run_case(BEFORE_LOOP, "--tick-ms", "300")


def test_unresponsive_client_and_slow_ticks():
    """Neither a silent client nor the rest of a long tick holds up the exit."""
    run_case(WITH_CLIENT, "--tick-ms", "60000", path="/spectate")


def test_signal_while_a_native_plays():
    run_case(WITH_NATIVE, "--tick-ms", "300")


def test_failure_is_still_reported():
    """A server that cannot start says so instead of ending as if it had been asked to."""
    with socket.create_server(("127.0.0.1", WS_PORT)):
        process = start("def prepare(): pass", "--tick-ms", "300")
        try:
            output, _ = process.communicate(timeout=30)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
    assert process.returncode != 0 and "OSError" in output, output


def main():
    test_signal_while_closing_a_connection()
    test_signal_after_the_sim_died()
    test_signal_before_the_loop_starts()
    test_unresponsive_client_and_slow_ticks()
    test_signal_while_a_native_plays()
    test_failure_is_still_reported()
    print("SHUTDOWN TEST PASSED")


if __name__ == "__main__":
    main()
