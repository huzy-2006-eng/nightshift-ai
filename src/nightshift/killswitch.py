"""Kill switch: one action stops everything, immediately, mid-run.

Triggers (all equivalent): the dashboard button, `nightshift kill` / `make kill`,
POST /api/kill, or creating the file run/KILL.

Effects, in order:
  1. the halt flag is set; every loop step and every tool call checks it first
  2. every tracked task (model calls, running tool calls, incident loops) is
     cancelled, so in-flight work is abandoned rather than finished
  3. pending approvals are voided by the orchestrator (an approval clicked
     after a kill does nothing)
  4. affected incidents move to HALTED and the audit trail records it
Nothing restarts on its own: `nightshift resume` is a separate, logged action.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Callable

from .audit import Audit


class Halted(Exception):
    """Raised at a checkpoint when the kill switch is engaged."""


class KillSwitch:
    def __init__(self, run_dir: Path, audit: Audit) -> None:
        self.file = Path(run_dir) / "KILL"
        self.audit = audit
        self.halted = False
        self.reason = ""
        self.source = ""
        self.at = 0.0
        self._tasks: set[asyncio.Task] = set()
        self._listeners: list[Callable[[], None]] = []

    def on_halt(self, fn: Callable[[], None]) -> None:
        self._listeners.append(fn)

    def track(self, task: asyncio.Task) -> asyncio.Task:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def check(self) -> None:
        if not self.halted and self.file.exists():
            self.trigger("kill-file", self.file.read_text(errors="replace").strip() or "KILL file present")
        if self.halted:
            raise Halted(self.reason)

    def trigger(self, source: str, reason: str = "") -> dict:
        if self.halted:
            return {"halted": True, "already": True, "reason": self.reason}
        t0 = time.perf_counter()
        self.halted, self.reason, self.source, self.at = True, reason or "manual stop", source, time.time()
        cancelled = 0
        current = asyncio.current_task() if _loop_running() else None
        for task in list(self._tasks):
            if task is not current and not task.done():
                task.cancel()
                cancelled += 1
        for fn in self._listeners:
            fn()
        self.audit.emit(
            None,
            "killswitch",
            "halt",
            f"KILL SWITCH engaged by {source}: {self.reason}",
            {"source": source, "reason": self.reason, "tasks_cancelled": cancelled, "took_ms": round((time.perf_counter() - t0) * 1000, 2)},
        )
        return {"halted": True, "tasks_cancelled": cancelled}

    def resume(self, source: str) -> dict:
        was = self.halted
        self.halted, self.reason = False, ""
        if self.file.exists():
            self.file.unlink()
        self.audit.emit(None, "human", "resume", f"Kill switch cleared by {source}", {"source": source, "was_halted": was})
        return {"halted": False}

    async def watch_file(self, interval: float = 0.25) -> None:
        while True:
            if not self.halted and self.file.exists():
                self.trigger("kill-file", self.file.read_text(errors="replace").strip() or "KILL file present")
            await asyncio.sleep(interval)


def _loop_running() -> bool:
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False
