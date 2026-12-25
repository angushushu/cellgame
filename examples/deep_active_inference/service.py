"""The same HTTP service as the RL species, on port 9002, so that all can run.

    python -m celltide.examples.deep_active_inference.service
    POST http://127.0.0.1:9002/decide     one observation in, this tick's actions out
    GET  http://127.0.0.1:9002/entities   what every living entity believes right now
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

from celltide.examples.rl_species.service import HOST, Server

from .networks import NETWORKS_FILE, Networks, load
from .species import DeepSpecies

PORT = 9002
log = logging.getLogger("deep_active_inference")


def make_server(networks: Networks, port: int = PORT) -> Server:
    return Server((HOST, port), DeepSpecies(networks))


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--networks", type=Path, default=NETWORKS_FILE)
    args = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    try:
        server = make_server(load(args.networks), args.port)
    except OSError as exc:
        parser.error(f"could not start on port {args.port}: {exc}")
    log.info("deep active-inference species listening on http://%s:%d/decide  (beliefs: /entities)", HOST, server.server_address[1])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("stopped")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
