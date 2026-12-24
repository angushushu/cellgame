"""start-game.sh stops its server when the client ends, whatever ended it.

A server left behind keeps the ports, and the next start fails. The launcher
runs here with a stand-in for Python that only records what it is asked to do.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAKE_PYTHON = """#!/bin/sh
case "$*" in
    *server.main*) echo $$ > "$(dirname "$0")/server.pid"; exec sleep 60 ;;
    *client.main*) echo "$*" > "$(dirname "$0")/client.args"; exit 3 ;;
esac
"""


def running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def main() -> None:
    if sys.platform == "win32":
        print("LAUNCHER TEST SKIPPED (start-game.sh is for macOS and Linux)")
        return
    listed = subprocess.run(["git", "ls-files", "-s", "start-game.sh"], cwd=ROOT, capture_output=True, text=True).stdout
    assert not listed or listed.startswith("100755"), "a clone must be able to run ./start-game.sh"
    with tempfile.TemporaryDirectory() as folder:
        python = Path(folder) / "venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text(FAKE_PYTHON, encoding="utf-8")
        python.chmod(0o755)
        shutil.copy(ROOT / "start-game.sh", folder)
        subprocess.run(["sh", str(Path(folder) / "start-game.sh")], timeout=30, stdout=subprocess.DEVNULL)
        assert "--open-browser" in (python.parent / "client.args").read_text(encoding="utf-8")
        server = int((python.parent / "server.pid").read_text(encoding="utf-8"))
        deadline = time.monotonic() + 5
        while running(server) and time.monotonic() < deadline:
            time.sleep(0.1)
        left_behind = running(server)
        if left_behind:
            os.kill(server, 15)
        assert not left_behind, "the server outlived the game"
    print("LAUNCHER TEST PASSED")


if __name__ == "__main__":
    main()
