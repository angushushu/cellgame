"""Stopping the server: a signal ends the game in order, whenever it arrives.

The handler used to raise SystemExit wherever the event loop was. Now and then
that dropped a callback another task waited for, and the server then stayed
around for ever, keeping its ports.
"""
import asyncio
import os
import signal
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from cellgame.server.main import run_until_signal  # noqa: E402

WS_PORT, HTTP_PORT = 19475, 19476


class Game:
    """A server whose signal arrives in the middle of a callback a task waits for."""

    def __init__(self):
        self.steps = []

    async def run(self):
        loop, woken = asyncio.get_running_loop(), asyncio.Event()

        def interrupted():
            signal.raise_signal(signal.SIGTERM)
            self.steps.append("callback")
            woken.set()

        loop.call_soon(interrupted)
        try:
            await asyncio.Future()
        finally:
            await woken.wait()
            self.steps.append("closed")


class Broken:
    async def run(self):
        raise OSError("the port is taken")


def test_signal_in_a_callback():
    game = Game()
    asyncio.run(asyncio.wait_for(run_until_signal(game), 5))
    assert game.steps == ["callback", "closed"], game.steps


def test_failure_is_still_reported():
    try:
        asyncio.run(run_until_signal(Broken()))
    except OSError:
        return
    raise AssertionError("a server that cannot start has to say so")


def test_real_server():
    if sys.platform == "win32":
        return      # there terminate() ends a process without asking it
    server = subprocess.Popen(
        [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(WS_PORT),
         "--http-port", str(HTTP_PORT), "--tick-ms", "300", "--world-size", "64"],
        cwd=ROOT, env={**os.environ, "PYTHONUNBUFFERED": "1"}, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        assert any("listening" in line for line in server.stdout), "the server did not start"
        time.sleep(1)
        server.terminate()
        assert server.wait(timeout=15) == 0
    finally:
        if server.poll() is None:
            server.kill()
        server.wait()
        server.stdout.close()


if __name__ == "__main__":
    test_signal_in_a_callback()
    test_failure_is_still_reported()
    test_real_server()
    print("SHUTDOWN TEST PASSED")
