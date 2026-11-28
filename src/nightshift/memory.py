"""Incident memory: what worked last time for the same symptoms.

After an incident closes as RESOLVED, Nightshift records its symptom signature
and, for every fix it executed, whether the code-run verification that
followed passed. When a new incident has a similar signature, those records go
into the evidence pack as a hint.

Safety properties:
  - Only verified outcomes are recorded ("worked" means verify_recovery passed
    after it, "did not work" means it failed); the actions come from the
    orchestrator's own records, not from model text.
  - The model's root-cause sentence is stored redacted and labelled as
    model-written, and reaches the model again as untrusted evidence.
  - Memory never grants permission: every action still goes through the full
    policy. A rollback remembered as "worked" still needs a human.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ERR_RX = re.compile(r"\b([A-Z][A-Za-z]+(?:Error|Exception))\b")


@dataclass
class Attempt:
    tool: str
    args: dict
    worked: bool


@dataclass
class Signature:
    rule: str
    errors: list[str] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)
    release: str = ""

    def as_dict(self) -> dict:
        return {"rule": self.rule, "errors": self.errors, "changes": self.changes, "release": self.release}


def signature_from(alert: dict, evidence: dict) -> Signature:
    logs = str((evidence.get("logs") or {}).get("content", ""))
    errors = sorted(set(ERR_RX.findall(logs)))[:6]
    changes: list[str] = []
    try:
        for c in json.loads((evidence.get("recent_changes") or {}).get("content", "[]"))[-8:]:
            if str(c.get("author", "")).startswith("nightshift"):
                continue
            d = c.get("detail") or {}
            label = {"flag": f"flag:{d.get('flag')}", "release": f"release:{d.get('version') or d.get('new')}", "config": f"config:{d.get('new')}"}.get(c.get("kind"))
            if label:
                changes.append(label)
    except (ValueError, TypeError, AttributeError):
        pass
    release = str((evidence.get("metrics") or {}).get("release", ""))
    return Signature(rule=str(alert.get("rule", "")), errors=errors, changes=sorted(set(changes)), release=release)


def _similarity(a: Signature, b: dict) -> float:
    score = 0.0
    if a.rule == b.get("rule"):
        score += 1
    ea, eb = set(a.errors), set(b.get("errors", []))
    if ea and eb:
        score += 2 * len(ea & eb) / len(ea | eb)
    ca, cb = set(a.changes), set(b.get("changes", []))
    if ca and cb:
        score += 2 * len(ca & cb) / len(ca | cb)
    if a.release and a.release == b.get("release"):
        score += 0.5
    return score


class Memory:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out[-300:]

    def record(self, incident_id: str, sig: Signature, attempts: list[Attempt], root_cause: str, model: str) -> dict | None:
        if not attempts or not any(a.worked for a in attempts):
            return None  # only incidents with a verified working fix are worth remembering
        entry = {
            "ts": time.time(),
            "incident": incident_id,
            "signature": sig.as_dict(),
            "worked": [{"tool": a.tool, "args": a.args} for a in attempts if a.worked],
            "did_not_work": [{"tool": a.tool, "args": a.args} for a in attempts if not a.worked],
            "root_cause_model_written": root_cause[:300],
            "model": model,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        return entry

    def recall(self, sig: Signature, exclude: str = "", limit: int = 3, min_score: float = 2.0) -> list[dict[str, Any]]:
        scored = []
        for e in self._entries():
            if e.get("incident") == exclude:
                continue
            s = _similarity(sig, e.get("signature", {}))
            if s >= min_score:
                scored.append((s, e))
        scored.sort(key=lambda x: (x[0], x[1]["ts"]), reverse=True)
        out = []
        for s, e in scored[:limit]:
            out.append({
                "incident": e["incident"],
                "minutes_ago": int((time.time() - e["ts"]) / 60),
                "similarity": round(s, 2),
                "symptoms": e["signature"],
                "worked": e["worked"],
                "did_not_work": e["did_not_work"],
                "root_cause_model_written": e.get("root_cause_model_written", ""),
            })
        return out
