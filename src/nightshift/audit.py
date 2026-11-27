"""Audit trail: every perception, decision, policy verdict and action.

One append-only JSONL file per incident in traces/ (plus traces/system.jsonl
for events outside an incident, such as the kill switch). Each event carries
the hash of the previous event in the same file, so editing or deleting a line
afterwards is detectable with `nightshift verify-trace`.

The same events stream live to the dashboard (server-sent events).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_DETAIL_CHARS = 8000


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _truncate(value: Any) -> Any:
    text = _canonical(value)
    if len(text) <= MAX_DETAIL_CHARS:
        return value
    return {"truncated": True, "chars": len(text), "head": text[:MAX_DETAIL_CHARS]}


class Audit:
    def __init__(self, traces_dir: Path) -> None:
        self.dir = Path(traces_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._chains: dict[str, tuple[int, str]] = {}
        self._subs: set[asyncio.Queue] = set()
        self.recent: deque[dict] = deque(maxlen=3000)

    def path_for(self, incident_id: str | None) -> Path:
        return self.dir / f"{incident_id or 'system'}.jsonl"

    def _chain(self, key: str) -> tuple[int, str]:
        if key not in self._chains:
            seq, prev = 0, "0" * 64
            p = self.path_for(None if key == "system" else key)
            if p.exists():
                lines = p.read_text(encoding="utf-8").splitlines()
                if lines:
                    last = json.loads(lines[-1])
                    seq, prev = last["seq"], last["hash"]
            self._chains[key] = (seq, prev)
        return self._chains[key]

    def emit(
        self,
        incident_id: str | None,
        actor: str,
        type: str,
        summary: str,
        detail: Any = None,
        state: str | None = None,
        **extra: Any,
    ) -> dict:
        key = incident_id or "system"
        seq, prev = self._chain(key)
        event = {
            "seq": seq + 1,
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "incident_id": incident_id,
            "state": state,
            "actor": actor,
            "type": type,
            "summary": summary,
            "detail": _truncate(detail) if detail is not None else None,
            **extra,
            "prev_hash": prev,
        }
        event["hash"] = hashlib.sha256((prev + _canonical(event)).encode()).hexdigest()
        with self.path_for(incident_id).open("a", encoding="utf-8") as f:
            f.write(_canonical(event) + "\n")
        self._chains[key] = (event["seq"], event["hash"])
        self.recent.append(event)
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass
        return event

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)


def verify_file(path: Path) -> tuple[bool, str]:
    """Recomputes the hash chain. Returns (ok, message)."""
    prev = "0" * 64
    n = 0
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        event = json.loads(line)
        claimed = event.pop("hash")
        if event.get("prev_hash") != prev:
            return False, f"line {n}: prev_hash does not match the previous event (a line was removed or reordered)"
        if hashlib.sha256((prev + _canonical(event)).encode()).hexdigest() != claimed:
            return False, f"line {n}: content does not match its hash (the line was edited)"
        prev = claimed
    return True, f"{n} events, chain intact"


def read_events(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
