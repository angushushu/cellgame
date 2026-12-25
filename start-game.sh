#!/usr/bin/env sh
# Cell Tide launcher for macOS and Linux (the Windows twin is Start-Game.bat).
#
#   ./start-game.sh           play alone: a local world plus your species lab
#   ./start-game.sh server    host a world (observatory on http://localhost:8080/)
#   ./start-game.sh client    join a world (species lab on http://localhost:8081/)
#
# Extra arguments go to the server or client, e.g.
#   ./start-game.sh client --server ws://192.168.1.5:8765
# The first run creates ./venv and installs numpy and websockets.
# Settings live in server.properties and client.properties next to this file.
set -eu

ROOT=$(cd "$(dirname "$0")" && pwd)
VENV="$ROOT/venv"
if [ -x "$VENV/bin/python" ]; then PY="$VENV/bin/python"; else PY="$VENV/Scripts/python.exe"; fi

say() { printf '[start] %s\n' "$*"; }

find_python() {
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 &&
            "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}

prepare() {
    if [ ! -x "$PY" ]; then
        BASE=$(find_python) || { say "Python 3.10+ not found. Install it from https://www.python.org/ and run again."; exit 1; }
        say "first run: creating venv at $VENV ..."
        "$BASE" -m venv "$VENV" || { say "venv creation failed (on Debian/Ubuntu: sudo apt install python3-venv)."; exit 1; }
        if [ -x "$VENV/bin/python" ]; then PY="$VENV/bin/python"; else PY="$VENV/Scripts/python.exe"; fi
    fi
    if ! "$PY" -c 'import numpy, websockets' >/dev/null 2>&1; then
        say "first run: installing dependencies, this can take a few minutes ..."
        "$PY" -m pip install -r "$ROOT/requirements.txt" || { say "pip install failed."; exit 1; }
    fi
}

run_server() { "$PY" -m server.main --config "$ROOT/server.properties" "$@"; }
run_client() { "$PY" -m client.main --config "$ROOT/client.properties" --open-browser "$@"; }

ROLE=game
case "${1:-}" in
    server|client|game) ROLE=$1; shift ;;
    -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
esac

prepare
cd "$ROOT"
case "$ROLE" in
    server) say "starting server; settings file: $ROOT/server.properties"; run_server "$@" ;;
    client) say "starting client; settings file: $ROOT/client.properties"; run_client "$@" ;;
    game)
        say "starting the world in the background ..."
        # Not run_server: $! would be the shell around it, and stopping that leaves the server running.
        "$PY" -m server.main --config "$ROOT/server.properties" &
        SERVER=$!
        trap 'kill "$SERVER" 2>/dev/null || true' EXIT INT TERM
        sleep 2
        say "starting the client; the species lab will open in your browser. Press Ctrl+C to stop both."
        run_client "$@"
        ;;
esac
