"""The game prints Chinese also where the system's encoding has none (English Windows)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(encoding: str, *args: str) -> bytes:
    env = {**os.environ, "PYTHONIOENCODING": encoding, "PYTHONUTF8": "0"}
    done = subprocess.run([sys.executable, *args], cwd=ROOT, env=env, capture_output=True, timeout=120)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return done.stdout


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        for encoding in ("cp1252", "ascii", "utf-8"):
            text = run(encoding, "-m", "server.main", "--config", str(Path(folder) / encoding), "--check-config").decode("utf-8")
            assert "已创建默认设置文件" in text and "游戏模式" in text, text
    # A Chinese Windows keeps its own encoding, which its other programs expect.
    say = "from shared.output import print_any_text; print_any_text(); print('细胞')"
    assert run("gbk", "-c", say).strip() == "细胞".encode("gbk")
    assert run("cp1252", "-c", say).strip() == "细胞".encode("utf-8")
    # A player's name may hold what even that encoding lacks.
    emoji = say.replace("细胞", "细胞\\U0001f9a0")
    assert run("gbk", "-c", emoji).strip() == "细胞\\U0001f9a0".encode("gbk")
    assert run("cp1252", "-c", emoji).strip() == "细胞\U0001f9a0".encode("utf-8")
    # Without a console (pythonw) there is no stream to change.
    run("cp1252", "-c", "import sys; sys.stdout = sys.stderr = None\n"
                        "from shared.output import print_any_text; print_any_text()")
    print("OUTPUT TEST PASSED")


if __name__ == "__main__":
    main()
