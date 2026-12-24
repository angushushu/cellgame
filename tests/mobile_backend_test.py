"""The Android client: the files Gradle stages are complete, and its backend works.

No Android tools are needed. The tree is laid out as android/app/build.gradle
does it (task stageGame), outside this checkout, and the backend runs from there.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "a-secret"


def stage(folder: Path) -> None:
    gradle = (ROOT / "android/app/build.gradle").read_text(encoding="utf-8")
    components = re.search(r"\[([^\]]+)\]\.each \{ component", gradle)[1]
    skip = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "cellgame", folder / "cellgame", ignore=skip)
    for name in re.findall(r"'(\w+)'", components):
        shutil.copytree(ROOT / name, folder / "cellgame" / name, ignore=skip)
    shutil.copy(ROOT / "android/app/src/main/python/mobile_backend.py", folder)


def main() -> None:
    import mobile_backend

    port = mobile_backend.start(TOKEN)
    base, opener = f"http://127.0.0.1:{port}/", build_opener(ProxyHandler({}))
    cookie = {"Cookie": f"cellgame_session={TOKEN}"}

    def get(path, headers=cookie):
        with opener.open(Request(base + path, headers=headers), timeout=10) as reply:
            return reply.read()

    def post(path, body):
        headers = {**cookie, "Content-Type": "application/json"}
        with opener.open(Request(base + path, json.dumps(body).encode(), headers), timeout=30) as reply:
            return json.load(reply)

    try:
        try:
            get("", {})
            raise AssertionError("another app on the phone can open the page")
        except HTTPError as error:
            assert error.code == 403
        page = get("").decode("utf-8")
        files = re.findall(r'<(?:script|link)[^>]*?(?:src|href)="/([^"]+)"', page)
        assert len(files) > 20 and "gl-renderer.js" in files and "world-view-3d.js" in files, files
        for path in files:
            assert get(path), path
        for control in ('id="mapExpand"', "data-touch-mode", "data-touch-hint", 'id="firstSteps"'):
            assert control in page, control
        state = json.loads(get("api/state"))
        assert not state["connected"]
        # A flowchart species runs; code that somebody typed does not.
        from cellgame.species.flow_design import presets
        applied = post("api/compose/apply", {"design": presets()["hunter"]["design"]})
        assert applied["ok"], applied
        for path in ("api/rules", "api/preview", "api/submit", "api/service/apply"):
            assert not post(path, {"source": "def decide(*a): return []"})["ok"], path
    finally:
        mobile_backend.stop()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main()
    else:
        with tempfile.TemporaryDirectory() as folder:
            stage(Path(folder))
            shutil.copy(__file__, folder)
            env = {**os.environ, "PYTHONPATH": folder, "PYTHONDONTWRITEBYTECODE": "1"}
            subprocess.run([sys.executable, Path(folder) / Path(__file__).name, "staged"], cwd=folder, env=env, check=True, timeout=120)
        print("MOBILE BACKEND TEST PASSED")
