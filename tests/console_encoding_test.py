"""Chinese output reaches a pipe or log file under a legacy Windows code page (cp1252)."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cellgame.shared.console import use_utf8_output

LEGACY_ENV = {**{key: value for key, value in os.environ.items() if key != "PYTHONUTF8"},
              "PYTHONIOENCODING": "cp1252"}


def run(*args: str) -> tuple[int, str, str]:
    """Run ``python -m ...`` with cp1252 output; the bytes it writes must be UTF-8."""
    done = subprocess.run([sys.executable, "-m", *args], cwd=ROOT, env=LEGACY_ENV,
                          capture_output=True, timeout=120)
    return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")


def test_server_check_config() -> None:
    code, out, err = run("server.main", "--check-config")
    assert code == 0, err
    assert "设置有效" in out and "游戏模式" in out, out
    with tempfile.TemporaryDirectory() as tmp:
        config = str(Path(tmp) / "server.properties")
        for message in ("已创建默认设置文件", "使用设置文件"):      # first run, then the existing file
            code, out, err = run("server.main", "--config", config, "--check-config")
            assert code == 0 and message in out, (out, err)


def test_server_errors_are_readable() -> None:
    code, _, err = run("server.main", "--check-config", "--port", "9000", "--http-port", "9000")
    assert code == 2 and "游戏端口和观察页端口不能相同" in err, err


def test_client() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        missing = str(Path(tmp) / "missing.py")
        code, out, err = run("client.main", "--config", str(Path(tmp) / "client.properties"), "--rules", missing)
    assert code == 2 and "已创建默认设置文件" in out and "找不到规则文件" in err, (out, err)


def test_package_command() -> None:
    code, out, err = run("cellgame", "server", "--help")
    assert code == 0 and "围棋" in out, err
    code, out, err = run("cellgame", "contract")
    assert code == 0 and json.loads(out)["contract_version"], err
    code, _, err = run("cellgame", "服务器")                      # the command's own message
    assert code == 1 and "Unknown command: 服务器" in err, err


def test_helper_accepts_missing_and_replaced_streams() -> None:
    legacy = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    with patch.object(sys, "stdout", legacy), patch.object(sys, "stderr", None):
        use_utf8_output()
        print("细胞", end="", flush=True)
    assert legacy.buffer.getvalue() == "细胞".encode("utf-8")
    with patch.object(sys, "stdout", io.StringIO()):
        use_utf8_output()


def main() -> None:
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("CONSOLE ENCODING TEST PASSED")


if __name__ == "__main__":
    main()
