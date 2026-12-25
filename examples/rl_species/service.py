"""The HTTP service the game client talks to.

    python -m celltide.examples.rl_species.service
    POST http://127.0.0.1:9000/decide     one observation in, this tick's actions out
    GET  http://127.0.0.1:9000/entities   what every living entity remembers right now

One service plays one species: start a second one on another --port for a
second client. The memories live in this process and end with it.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .network import WEIGHTS_FILE, Weights, load
from .options import Choice
from .scene import scene_from_message
from .species import RLSpecies

HOST, PORT = "127.0.0.1", 9000
MAX_REQUEST = 64 * 1024 * 1024
REPORT_EVERY = 20       # ticks between two lines in the log
log = logging.getLogger("rl_species")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this flag would let two services share a port and split the ticks between them.
    allow_reuse_address = os.name != "nt"

    def __init__(self, address: tuple[str, int], species: RLSpecies) -> None:
        super().__init__(address, Handler)
        self.species = species
        self.lock = threading.Lock()     # the memories belong to one tick at a time

    def answer(self, message: Any) -> dict[str, Any]:
        started = time.perf_counter()
        scene = scene_from_message(message)
        with self.lock:
            if scene.world_run != self.species.memory.world_run:
                log.info("new world %s: all memories start blank", scene.world_run or "(unnamed)")
            decision = self.species.decide(scene)
        if scene.tick % REPORT_EVERY == 0:
            chosen = Counter(Choice(choice).name.lower() for choice in decision.chosen.tolist())
            log.info("tick %d: %d entities, %d cells, %.0f ms, %s", scene.tick, len(scene.entity_ids), len(scene.x),
                     1000 * (time.perf_counter() - started), " ".join(f"{name}={n}" for name, n in chosen.most_common()))
        return {"tick": scene.tick, "actions": decision.rows}


class Handler(BaseHTTPRequestHandler):
    server: Server

    def log_message(self, *args: Any) -> None:
        """One line per tick would drown the reports."""

    def _reply(self, content: dict[str, Any]) -> None:
        body = json.dumps(content).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path != "/entities":
            self.send_error(404)
            return
        with self.server.lock:
            content = self.server.species.describe()
        self._reply(content)

    def do_POST(self) -> None:
        if self.path != "/decide":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_REQUEST:
                raise ValueError("invalid request size")
            content = self.server.answer(json.loads(self.rfile.read(length)))
        except ValueError as exc:            # includes malformed JSON
            log.warning("refused a request: %s", exc)
            self.send_error(400, str(exc).encode("ascii", "replace").decode())
        except Exception:                    # a bug must reach the player as an error, not as silence
            log.exception("could not decide")
            self.send_error(500, "the species failed; see the service window")
        else:
            self._reply(content)


def make_server(weights: Weights, port: int = PORT) -> Server:
    return Server((HOST, port), RLSpecies(weights))


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--weights", type=Path, default=WEIGHTS_FILE)
    args = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    try:
        server = make_server(load(args.weights), args.port)
    except OSError as exc:
        parser.error(f"port {args.port} is not available ({exc}); is another service still running?")
    log.info("RL species listening on http://%s:%d/decide  (memories: /entities)", HOST, server.server_address[1])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("stopped")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
