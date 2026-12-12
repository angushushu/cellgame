"""The process that runs code macros, with a time limit per tick.

The order book sends one message a tick: the batch, the cells that follow a
code macro, and the source of any macro the worker has not loaded yet. The
worker answers with one decision per cell, plus the first error of each
macro. A macro that raises lets that cell's species program decide. When a
tick takes longer than the limit the worker is stopped and started again on
the next use. Process isolation is not a sandbox: player code is trusted.
"""
from __future__ import annotations

import multiprocessing
import threading
from typing import Any

from cellgame.species.units import _per_cell_views
from .executor import RuleExecutor
from .macro_code import load_code, make_cell, run_code
from .macros import Context

TIMEOUT = 1.0          # seconds for all code macros of one tick
START_TIMEOUT = 10.0
PARENT_CHECK_SECONDS = 1.0
BATCH_KEYS = ("cells", "neighborhood", "env", "constraints", "tick", "observation")


def _error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def decide(entries: dict, message: dict) -> dict:
    """Decisions for one tick's jobs (runs in the worker; plain function for tests)."""
    errors: dict = {}
    for code, source in message.get("sources", {}).items():
        try:
            entries[code] = load_code(source)
        except BaseException as exc:  # noqa: BLE001 - reported to the lab
            entries[code] = None
            errors[code] = _error(exc)
    batch, jobs = message["batch"], message["jobs"]
    views = _per_cell_views(batch["observation"], len(batch["cells"])) if jobs else []
    decisions = []
    for index, code, target in jobs:
        entry = entries.get(code)
        if entry is None:
            decisions.append(("program",))
            errors.setdefault(code, "宏没有载入")
            continue
        try:
            cell = make_cell(batch, views, index)
            ctx = Context(tuple(target) if target else None, message["centres"], batch.get("constraints") or {},
                          int(batch.get("tick", 0)))
            decisions.append(run_code(entry, cell, ctx))
        except Exception as exc:  # noqa: BLE001 - one cell's error must not stop the others
            decisions.append(("program",))
            errors.setdefault(code, _error(exc))
    used = {code for _, code, _ in jobs}
    for code in list(entries):
        if code not in used:
            del entries[code]
    return {"decisions": decisions, "errors": errors}


def serve_macros(connection: Any) -> None:
    parent = multiprocessing.parent_process()
    entries: dict = {}
    connection.send((True, None))
    try:
        while True:
            while not connection.poll(PARENT_CHECK_SECONDS):
                if parent is not None and not parent.is_alive():
                    return
            try:
                message = connection.recv()
            except (EOFError, OSError):
                return
            try:
                connection.send((True, decide(entries, message)))
            except Exception as exc:  # noqa: BLE001 - reported to the lab
                connection.send((False, _error(exc)))
    finally:
        connection.close()


class MacroRunner:
    """The parent side: starts the worker on first use and restarts it after a timeout."""

    def __init__(self, timeout: float = TIMEOUT) -> None:
        self.timeout = timeout
        self.lock = threading.Lock()
        self.context = multiprocessing.get_context("spawn")
        self.process = None
        self.connection = None
        self.loaded: set = set()

    def _start(self) -> None:
        parent, child = self.context.Pipe()
        process = self.context.Process(target=serve_macros, args=(child,), daemon=True)
        process.start()
        child.close()
        if not parent.poll(START_TIMEOUT):
            RuleExecutor._stop(process, parent)
            raise TimeoutError("宏进程启动超时")
        parent.recv()
        self.process, self.connection, self.loaded = process, parent, set()

    def ensure(self) -> None:
        """Start the worker now (e.g. when a code macro is ordered) so the first tick is not slowed."""
        with self.lock:
            if self.process is None or not self.process.is_alive():
                self._stop()
                self._start()

    def _stop(self) -> None:
        RuleExecutor._stop(self.process, self.connection)
        self.process, self.connection, self.loaded = None, None, set()

    def run(self, batch: dict, jobs: list, sources: dict, centres: dict) -> dict:
        """{"decisions": [...], "errors": {code: text}}; TimeoutError when too slow."""
        with self.lock:
            if self.process is None or not self.process.is_alive():
                self._stop()
                self._start()
            needed = {code for _, code, _ in jobs}
            message = {"batch": {k: batch.get(k) for k in BATCH_KEYS}, "jobs": jobs, "centres": centres,
                       "sources": {code: sources[code] for code in needed - self.loaded}}
            try:
                self.connection.send(message)
                if not self.connection.poll(self.timeout):
                    raise TimeoutError(f"代码宏超过 {self.timeout:g} 秒没有算完")
                ok, reply = self.connection.recv()
            except (TimeoutError, EOFError, BrokenPipeError, OSError):
                self._stop()
                raise
            self.loaded = needed
            if not ok:
                raise ValueError(reply)
            return reply

    def close(self) -> None:
        with self.lock:
            self._stop()
