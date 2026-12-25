"""start-server.sh: a fresh clone on a Linux server starts with this one command.

It runs here with a stand-in for Python that only records what it is asked to do,
and with few programs in PATH, so it finds neither systemd nor sudo and cannot
register a service on the computer that runs the test.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ("sh", "bash", "dirname", "sed", "id", "grep", "tail", "tr", "head", "cat")
FAKE_PYTHON = """#!/bin/sh
case "$*" in *server.main*) echo "$(pwd) $*" >> "$(dirname "$0")/server.args" ;; esac
"""


def clone(folder: Path) -> Path:
    """The scripts as a clone has them, with Python already prepared."""
    python = folder / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(FAKE_PYTHON, encoding="utf-8")
    python.chmod(0o755)
    (folder / "server").mkdir()
    shutil.copy(ROOT / "server" / "server.sh", folder / "server")
    shutil.copy(ROOT / "start-server.sh", folder)
    tools = folder / "tools"
    tools.mkdir()
    for tool in TOOLS:
        (tools / tool).symlink_to(shutil.which(tool))
    return python.parent / "server.args"


def run(folder: Path, *arguments: str, shell: str = "sh") -> subprocess.CompletedProcess:
    return subprocess.run([shutil.which(shell), str(folder / "start-server.sh"), *arguments], cwd="/", timeout=30,
                          env={"PATH": str(folder / "tools"), "LANG": "C.UTF-8"}, capture_output=True, encoding="utf-8")


def main() -> None:
    if sys.platform == "win32":
        print("SERVER SCRIPT TEST SKIPPED (start-server.sh is for Linux)")
        return
    for script in ("start-server.sh", "server/server.sh"):
        listed = subprocess.run(["git", "ls-files", "-s", script], cwd=ROOT, capture_output=True, text=True).stdout
        assert not listed or listed.startswith("100755"), f"a clone must be able to run ./{script}"
        assert b"\r" not in (ROOT / script).read_bytes(), script
    with tempfile.TemporaryDirectory(prefix="cell tide ") as scratch:
        folder = Path(scratch).resolve()
        started = clone(folder)
        for shell in ("sh", "bash"):
            result = run(folder, shell=shell)
            assert result.returncode == 0, result.stderr
            assert "前台运行" in result.stdout, result.stdout
        config = f"--config {folder / 'server.properties'}"
        assert started.read_text(encoding="utf-8").splitlines() == [f"{folder} -m server.main {config}"] * 2
        run(folder, "run", "--port", "9000")
        assert started.read_text(encoding="utf-8").splitlines()[-1].endswith(f"{config} --port 9000")
        usage = run(folder, "help")
        assert usage.returncode == 0 and "./start-server.sh port 25565" in usage.stdout, usage.stdout
        assert "server/server.sh" not in usage.stdout
        unknown = run(folder, "fly")
        assert unknown.returncode == 1 and "./start-server.sh help" in unknown.stderr, unknown.stderr
        assert run(folder, "status").returncode == 1, "there is no service yet"
    print("SERVER SCRIPT TEST PASSED")


if __name__ == "__main__":
    main()
