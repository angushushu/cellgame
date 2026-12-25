"""A real server and client, with a species that a local model service controls:
the service stops for a while and comes back, and the species is still there."""
import json
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from celltide.examples.local_agent_service import Handler

PORT, HTTP_PORT, CONSOLE_PORT, SERVICE_PORT = 19481, 19482, 19483, 19484
CONSOLE = f"http://127.0.0.1:{CONSOLE_PORT}"
OUTAGE_SECONDS = 10


class QuietHandler(Handler):
    answered = 0

    def do_POST(self):
        super().do_POST()
        QuietHandler.answered += 1

    def log_message(self, *args):
        pass


class Service:
    """The example service on a port of its own; it can stop and start again."""

    def start(self):
        self.http = ThreadingHTTPServer(("127.0.0.1", SERVICE_PORT), QuietHandler)
        threading.Thread(target=self.http.serve_forever, args=(.05,), daemon=True).start()

    def stop(self):
        self.http.shutdown()
        self.http.server_close()


def call(path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(CONSOLE + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def until(condition, seconds=40):
    """The client's first state that meets a condition."""
    deadline, state = time.monotonic() + seconds, None
    while time.monotonic() < deadline:
        try:
            state = call("/api/state")
        except OSError:
            state = None            # the client is still starting
        if state is not None and condition(state):
            return state
        time.sleep(.1)
    raise AssertionError(f"it never happened: {state and {k: state[k] for k in ('connected', 'tick', 'last_exec_error', 'log')}}")


def outage(tick_ms):
    """Stop the service in the middle of a game, for longer than the server waits for a silent player."""
    service = Service()
    service.start()
    try:
        assert call("/api/service/apply", {"url": f"http://127.0.0.1:{SERVICE_PORT}/decide"})["ok"]
        answered = QuietHandler.answered
        before = until(lambda s: QuietHandler.answered > answered + 3 and not s["last_exec_error"])
    finally:
        service.stop()
    time.sleep(OUTAGE_SECONDS)
    during = call("/api/state")
    expected = OUTAGE_SECONDS * 1000 / tick_ms
    assert during["connected"] and during["last_sense_cells"] > 0, during["log"][-5:]
    assert during["last_sense_tick"] >= before["last_sense_tick"] + .6 * expected, "the page shows an old tick"
    assert "本地服务没有响应" in (during["last_exec_error"] or ""), during["last_exec_error"]
    assert any("本地服务没有响应" in text for _, text in during["log"]), during["log"][-5:]
    service.start()
    try:
        answered = QuietHandler.answered
        after = until(lambda s: QuietHandler.answered > answered + 3 and not s["last_exec_error"], 10)
    finally:
        service.stop()
    assert after["connected"] and after["last_sense_cells"] > 0 and after["player_id"] == before["player_id"]
    assert not any("细胞死亡" in text for _, text in after["log"]), after["log"]


def play(tick_ms, *options):
    quiet = {"cwd": ROOT, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    processes = [subprocess.Popen(
        [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(PORT), "--http-port", str(HTTP_PORT),
         "--tick-ms", str(tick_ms), "--natives", "off", *options], **quiet)]
    try:
        processes.append(subprocess.Popen(
            [sys.executable, "-m", "client.main", "--server", f"ws://127.0.0.1:{PORT}", "--name", "outage",
             "--http-port", str(CONSOLE_PORT)], **quiet))
        until(lambda s: s["connected"] and s["last_sense_cells"] > 0 and s["last_exec_ms"] is not None)
        outage(tick_ms)
    finally:
        for process in reversed(processes):
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    for speed in (1000, 500):
        play(speed)
        print(f"{speed} ms per tick: the species outlived {OUTAGE_SECONDS} seconds without its service")
    print("SERVICE OUTAGE TEST PASSED")
