"""When a player who does not answer is taken for gone: soon after it has played,
but not while its first answer is still on the way over a slow connection."""
import queue
import sys
import threading
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from celltide.server.attendance import FIRST_ANSWER_SECONDS, Attendance
from celltide.server.sim_process import sim_loop
from celltide.shared.contract import MAX_SILENT_TICKS
from celltide.shared.models import INTENTION_DTYPE


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def test_a_new_player_has_time_for_its_first_answer():
    clock = Clock()
    attendance = Attendance(clock)
    attendance.join(1)
    for _ in range(10 * MAX_SILENT_TICKS):
        assert attendance.close_window(answered=()) == []
    clock.now += FIRST_ANSWER_SECONDS - 1
    assert attendance.close_window(answered=()) == []
    clock.now += 2
    assert attendance.close_window(answered=()) == [1]
    assert attendance.close_window(answered=()) == [], "it is reported once"


def test_a_slow_world_still_gives_every_window():
    """With windows of a minute, the time is over before the first one is."""
    clock = Clock()
    attendance = Attendance(clock)
    attendance.join(1)
    gone = []
    for _ in range(MAX_SILENT_TICKS):
        assert not gone
        clock.now += 60
        gone = attendance.close_window(answered=())
    assert gone == [1]


def test_after_its_first_answer_a_player_may_miss_few_windows():
    attendance = Attendance(Clock())
    attendance.join(1)
    attendance.join(2)
    assert attendance.close_window(answered={1, 2}) == []
    for _ in range(MAX_SILENT_TICKS - 1):
        assert attendance.close_window(answered={2}) == []
    assert attendance.close_window(answered={1, 2}) == [], "an answer starts the count again"
    for _ in range(MAX_SILENT_TICKS - 1):
        assert attendance.close_window(answered={2}) == []
    assert attendance.close_window(answered={2}) == [1]


def test_a_player_that_left_is_forgotten():
    clock = Clock()
    attendance = Attendance(clock)
    attendance.join(1)
    attendance.leave(1)
    attendance.leave(1)
    clock.now += 2 * FIRST_ANSWER_SECONDS
    for _ in range(MAX_SILENT_TICKS):
        assert attendance.close_window(answered=()) == []


def test_the_simulation_waits_for_the_first_answer():
    commands, events = queue.Queue(), queue.Queue()
    commands.put(("join", 1, "slow"))
    sim = threading.Thread(target=sim_loop, daemon=True, args=(commands, events, {
        "world_w": 32, "world_h": 32, "seed": 1, "tick_ms": 60, "deadline_ms": 50,
        "world_rules_path": str(ROOT / "server" / "default_world_rules.py")}))
    sim.start()
    windows, answered_at = 0, None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        event = events.get(timeout=10)
        if event[0] == "sense":
            windows += 1
            if windows == 4 * MAX_SILENT_TICKS:
                answered_at = windows
            if answered_at and windows <= answered_at + 1:       # two in a row: one may come too late
                commands.put(("intentions", 1, event[2]["tick"], np.empty(0, dtype=INTENTION_DTYPE)))
        elif event[0] == "player_died":
            assert answered_at, f"taken for gone after {windows} windows, before its first answer"
            assert event[1:] == (1, "timeout") and windows <= answered_at + 1 + MAX_SILENT_TICKS, windows
            break
    else:
        raise AssertionError("a player that stopped answering stayed")
    commands.put(("shutdown",))
    sim.join(timeout=10)
    assert not sim.is_alive()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("ATTENDANCE TEST PASSED")
