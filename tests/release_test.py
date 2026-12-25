"""The downloadable zip: complete, licensed, with working launchers and fresh settings."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import make_release  # noqa: E402


def check_contents(path: Path, tag: str) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert all(name.startswith(f"{tag}/") for name in names), "one top folder"
        inner = {name[len(tag) + 1:]: archive.getinfo(name) for name in names}
        for needed in ("LICENSE", "README.md", "README_zh.md", "requirements.txt", "Start-Game.bat",
                       "start-game.sh", "start-server.sh", "server/server.sh", "shared/flow_editor.js", "server/spectator.html", "species/composer.py"):
            assert needed in inner, needed
        for absent in ("server.properties", "client.properties", ".gitignore", "tools/make_release.py"):
            assert absent not in inner, absent
        assert not any(name.startswith(("venv/", ".github/", "dist")) or "__pycache__" in name for name in inner)
        assert "GNU GENERAL PUBLIC LICENSE" in archive.read(f"{tag}/LICENSE").decode()
        for script in ("start-game.sh", "start-server.sh", "server/server.sh"):
            assert inner[script].external_attr >> 16 == 0o100755, f"{script} is executable"
            assert b"\r\n" not in archive.read(f"{tag}/{script}"), f"{script} needs LF"
        assert inner["README.md"].external_attr >> 16 == 0o100644
        bat = archive.read(f"{tag}/Start-Game.bat")
        assert bat.count(b"\n") == bat.count(b"\r\n") > 10, "bat needs CRLF"
    return list(inner)


def check_runs(path: Path, tag: str, scratch: Path) -> None:
    """The unpacked game starts from its own folder and writes default settings."""
    with zipfile.ZipFile(path) as archive:
        archive.extractall(scratch)
    game = scratch / tag
    env = {**os.environ, "PYTHONPATH": ""}
    report = subprocess.run([sys.executable, "-m", "server.main", "--config", str(game / "server.properties"),
                             "--check-config"], cwd=game, env=env, capture_output=True, text=True,
                            encoding="utf-8", timeout=120)
    assert report.returncode == 0, report.stderr
    assert "游戏模式" in report.stdout, report.stdout
    help_text = subprocess.run([sys.executable, "-m", "client.main", "--help"], cwd=game, env=env,
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert help_text.returncode == 0 and "--server" in help_text.stdout, help_text.stderr


def main() -> None:
    tag = f"CellTide-{make_release.version()}"
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        first = make_release.build(scratch / "a")
        second = make_release.build(scratch / "b")
        assert first.name == f"{tag}.zip"
        assert make_release.build(scratch / "a", "9.9.9-beta.1").name == "CellTide-9.9.9-beta.1.zip"
        assert first.read_bytes() == second.read_bytes(), "builds are reproducible"
        names = check_contents(first, tag)
        check_runs(first, tag, scratch / "unpacked")
        size = first.stat().st_size // 1024
    print(f"RELEASE TEST PASSED ({len(names)} files, {size} KiB)")


if __name__ == "__main__":
    main()
