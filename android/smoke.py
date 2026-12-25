"""Install the app on the connected (emulated) phone and wait for the game page.

    python android/smoke.py app.apk FOLDER

Leaves a screenshot and the phone's log in FOLDER.
"""
import subprocess
import sys
import time
from pathlib import Path

APP = "io.github.angushushu.celltide"
PAGE = "CELL TIDE"      # the page's own heading, so Python, server and page all work


def adb(*args: str) -> bytes:
    return subprocess.run(["adb", *args], capture_output=True, timeout=180).stdout


def screen_text() -> str:
    adb("shell", "uiautomator", "dump", "/sdcard/window.xml")
    return adb("exec-out", "cat", "/sdcard/window.xml").decode("utf-8", "replace")


def main() -> None:
    apk, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(exist_ok=True)
    subprocess.run(["adb", "install", "-r", apk], check=True, timeout=300)
    adb("logcat", "-c")
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
    text, deadline = "", time.monotonic() + 180
    while PAGE not in text and "无法启动" not in text and time.monotonic() < deadline:
        time.sleep(3)
        text = screen_text()
    time.sleep(5)
    (out / "screen.png").write_bytes(adb("exec-out", "screencap", "-p"))
    (out / "window.xml").write_text(text, encoding="utf-8")
    log = adb("logcat", "-d").decode("utf-8", "replace")
    (out / "logcat.txt").write_text(log, encoding="utf-8")
    if PAGE not in text or not adb("shell", "pidof", APP).strip():
        print("\n".join(line for line in log.splitlines() if "AndroidRuntime" in line or "Cell Tide" in line or "python" in line)[-6000:])
        raise SystemExit("the game page did not appear")
    print("ANDROID SMOKE TEST PASSED")


if __name__ == "__main__":
    main()
