"""Build the downloadable CellTide-<version>.zip that players unpack and run.

The zip holds the game's source tree as git knows it (tracked files plus new,
not-ignored ones), under one top folder, with launchers that work on a fresh
machine: Start-Game.bat on Windows, start-game.sh on macOS and Linux,
start-server.sh on a Linux server.

    python tools/make_release.py [--out DIR] [--version 0.3.0-beta.1]

Prints the path of the zip it wrote.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Development and per-machine files a player does not need. The two
# .properties files are left out so the first run writes current defaults.
EXCLUDED_PREFIXES = (".github/", "tools/", "build/", "dist")
EXCLUDED_FILES = {".gitignore", ".gitattributes", "server.properties", "client.properties"}
REQUIRED = ("LICENSE", "README.md", "requirements.txt", "Start-Game.bat", "start-game.sh", "start-server.sh",
            "server/main.py", "client/main.py", "client/console.html")
EXECUTABLE = 0o100755 << 16
REGULAR = 0o100644 << 16


def version() -> str:
    text = (ROOT / "celltide" / "__init__.py").read_text(encoding="utf-8")
    found = re.search(r'__version__ = "([^"]+)"', text)
    if not found:
        raise SystemExit("celltide/__init__.py has no __version__")
    return found.group(1)


def game_files() -> list[str]:
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                            cwd=ROOT, check=True, capture_output=True).stdout.decode("utf-8")
    files = []
    for name in sorted(set(filter(None, listed.split("\0")))):
        if name in EXCLUDED_FILES or name.startswith(EXCLUDED_PREFIXES):
            continue
        if not (ROOT / name).is_file():   # deleted in the working tree
            continue
        files.append(name)
    missing = [name for name in REQUIRED if name not in files]
    if missing:
        raise SystemExit(f"release is missing {', '.join(missing)}")
    return files


def content(name: str) -> bytes:
    """Launchers get the line endings their shell needs, whatever git checked out."""
    data = (ROOT / name).read_bytes()
    if name.endswith(".sh"):
        return data.replace(b"\r\n", b"\n")
    if name.endswith(".bat"):
        return data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return data


def build(out: Path, label: str | None = None) -> Path:
    tag = f"CellTide-{label or version()}"
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{tag}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in game_files():
            info = zipfile.ZipInfo(f"{tag}/{name}", date_time=(2026, 1, 1, 0, 0, 0))
            info.external_attr = EXECUTABLE if name.endswith(".sh") else REGULAR
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content(name))
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "dist-release", help="folder for the zip")
    parser.add_argument("--version", help="version in the names, for a test version of the game")
    args = parser.parse_args()
    print(build(args.out, args.version))


if __name__ == "__main__":
    sys.exit(main())
