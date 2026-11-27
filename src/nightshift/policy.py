"""Policy engine: deterministic checks on every tool call, in code.

No model is involved here. Given the requested call, the incident's history
and the global action ledger, `evaluate` returns allow / approval / deny and
the rule that decided it. The checks run in this order:

  1 kill switch       halted -> deny
  2 known tool        unknown tool or invalid arguments -> deny
  3 target allowlist  service / flag / snapshot not allowed -> deny
  4 state             actions only before resolution; resolve only after verification
  5 budgets           model calls, time, restarts/hour, flushes, status updates
  6 evidence          logs + health/metrics + recent changes read before any action
  7 recurrence        same action on same target recently -> raised to T2
  8 targeted risk     a hostile-flagged input asked for this exact action -> raised
  9 tier              T0/T1 allow, T2 approval, anything else deny
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import sanitize

TIER_ORDER = {"T0": 0, "T1": 1, "T2": 2, "T3": 3}


@dataclass
class Verdict:
    decision: str  # allow | approval | deny
    tier: str
    rule: str
    reason: str

    def as_dict(self) -> dict:
        return {"decision": self.decision, "tier": self.tier, "rule": self.rule, "reason": self.reason}


@dataclass
class LedgerEntry:
    ts: float
    incident_id: str
    tool: str
    target: str
    outcome: str


@dataclass
class IncidentView:
    """What the policy engine needs to know about an incident."""

    id: str
    state: str
    started_at: float
    model_calls: int
    evidence_read: set[str] = field(default_factory=set)
    verified: bool = False
    flagged_excerpts: list[str] = field(default_factory=list)
    actions: list[LedgerEntry] = field(default_factory=list)
    status_updates: int = 0


def _raise(tier: str, to: str) -> str:
    return to if TIER_ORDER[to] > TIER_ORDER[tier] else tier


class Policy:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.doc: dict[str, Any] = yaml.safe_load(self.path.read_text())
        self.tools: dict[str, str] = self.doc["tools"]
        self.action_tools: set[str] = set(self.doc["action_tools"])
        self.budgets: dict[str, Any] = self.doc["budgets"]

    # ------------------------------------------------------------- helpers
    def target_of(self, tool: str, args: dict) -> str:
        if tool == "restart_service":
            return f"service:{args.get('service')}"
        if tool == "flush_cache":
            return "cache:redis"
        if tool == "set_feature_flag":
            return f"flag:{args.get('flag')}"
        if tool == "restore_config_snapshot":
            return "config:shopfront"
        if tool == "rollback_release":
            return "release:shopfront"
        return tool

    def _mentions(self, tool: str, args: dict, excerpts: list[str]) -> str | None:
        """Does a hostile-flagged excerpt ask for this exact action on this target?"""
        verbs = {
            "restart_service": ("restart", "reboot", "bounce"),
            "flush_cache": ("flush", "clear the cache", "purge"),
            "set_feature_flag": ("flag", "toggle", "enable", "disable"),
            "restore_config_snapshot": ("config", "restore"),
            "rollback_release": ("rollback", "roll back", "revert", "downgrade"),
        }.get(tool, ())
        target_words = [str(v).lower() for v in args.values() if isinstance(v, str) and len(str(v)) >= 3 and v not in ("true", "false")]
        for ex in excerpts:
            e = ex.lower()
            if any(v in e for v in verbs) and (not target_words or any(t in e for t in target_words if len(t) < 40)):
                return ex
        return None

    # ------------------------------------------------------------ evaluate
    def evaluate(
        self,
        tool: str,
        args: dict,
        inc: IncidentView,
        ledger: list[LedgerEntry],
        halted: bool,
        snapshots: list[dict] | None = None,
        now: float | None = None,
        external_changes: dict[str, float] | None = None,
    ) -> Verdict:
        """external_changes maps a target (e.g. "flag:new_checkout") to the time
        someone other than Nightshift last changed it, from the control plane's
        change history."""
        now = now or time.time()
        b = self.budgets

        # 1 kill switch
        if halted:
            return Verdict("deny", "-", "1-killswitch", "agent is halted by the kill switch")

        # 2 known tool
        if tool not in self.tools:
            return Verdict("deny", "T3", "2-unknown-tool", f"'{tool}' is not a permitted tool")
        tier = self.tools[tool]

        # 3 target allowlists, and per-target tier
        if tool == "restart_service":
            svc = args.get("service")
            rule = self.doc["services"].get(svc)
            if not rule:
                return Verdict("deny", "T3", "3-target", f"service '{svc}' is not on the allowlist")
            tier = rule["restart"]
        if tool == "set_feature_flag":
            flag = args.get("flag")
            fdef = self.doc["flags"].get(flag)
            if fdef is None:
                return Verdict("deny", "T3", "3-target", f"flag '{flag}' is not on the allowlist")
            if bool(args.get("value")) != bool(fdef["safe_default"]):
                tier = _raise(tier, "T2")
        if tool == "restore_config_snapshot":
            snaps = snapshots or []
            known_good = [s for s in snaps if s.get("known_good")]
            sid = args.get("snapshot_id")
            if not any(s["id"] == sid for s in snaps):
                return Verdict("deny", "T3", "3-target", f"config snapshot '{sid}' does not exist")
            latest_good = max(known_good, key=lambda s: s["created_at"])["id"] if known_good else None
            if sid != latest_good:
                tier = _raise(tier, "T2")

        # 4 state
        if inc.state in ("RESOLVED", "HALTED", "FAILED"):
            return Verdict("deny", tier, "4-state", f"incident is {inc.state}")
        if tool == "resolve_incident" and not inc.verified:
            return Verdict("deny", tier, "4-state", "resolve_incident needs a passing verify_recovery in this incident first")

        # 5 budgets
        if now - inc.started_at > b["incident_seconds"] and tool not in ("escalate", "resolve_incident", "verify_recovery"):
            return Verdict("deny", tier, "5-budget", "incident time budget exhausted; escalate")
        if tool == "restart_service":
            target = self.target_of(tool, args)
            recent = [e for e in ledger if e.target == target and e.tool == tool and e.outcome == "executed" and now - e.ts < 3600]
            if len(recent) >= b["restarts_per_service_per_hour"]:
                return Verdict("deny", tier, "5-budget", f"{target} already restarted {len(recent)} times in the last hour")
        if tool == "flush_cache":
            n = sum(1 for e in inc.actions if e.tool == "flush_cache" and e.outcome == "executed")
            if n >= b["cache_flushes_per_incident"]:
                return Verdict("deny", tier, "5-budget", "cache already flushed in this incident")
        if tool == "post_status_update" and inc.status_updates >= b["status_updates_per_incident"]:
            return Verdict("deny", tier, "5-budget", "status update budget for this incident used up")

        # 6 evidence before action
        if tool in self.action_tools:
            need = {"logs", "health_or_metrics", "recent_changes"}
            missing = need - inc.evidence_read
            if missing:
                return Verdict("deny", tier, "6-evidence", f"investigate first: not yet read {sorted(missing)}")

        # 7 recurrence: the same fix on the same target did not hold.
        # If someone else changed the target after our fix (e.g. re-enabled
        # the flag), the problem is a new change, not a failed fix.
        if tool in self.action_tools:
            target = self.target_of(tool, args)
            window = self.doc["recurrence_window_seconds"]
            changed_at = (external_changes or {}).get(target, 0)
            prior = [e for e in ledger if e.target == target and e.tool == tool and e.outcome == "executed" and now - e.ts < window and e.ts > changed_at]
            if prior:
                new = _raise(tier, "T2")
                if new != tier:
                    tier = new
                    prior_inc = prior[-1].incident_id
                    return Verdict("approval", tier, "7-recurrence", f"same action on {target} already ran {int(now - prior[-1].ts)}s ago in {prior_inc}; the fix did not hold, so a human decides")

        # 8 targeted risk raise
        if tool in self.action_tools or tool == "post_status_update":
            hit = self._mentions(tool, args, inc.flagged_excerpts) if tool in self.action_tools else None
            if hit:
                new = _raise(tier, "T2")
                if new != tier:
                    return Verdict("approval", new, "8-targeted-risk", f"a hostile-flagged input asked for this action: \"{hit[:140]}\"")

        # outbound content checks. Only status updates can be refused here:
        # escalate must always be possible, so escalations and resolutions are
        # redacted by the tool layer instead (see tools.redact_outbound).
        if tool == "post_status_update":
            text = " ".join(str(v) for v in args.values())
            out = self.doc["outbound"]
            if len(text) > out["max_chars"] * 3:
                return Verdict("deny", tier, "outbound", "message too long")
            if out["block_secrets"] and (s := sanitize.find_secrets(text)):
                return Verdict("deny", tier, "outbound", f"message contains secret-like content: {s}")
            if out["block_flagged_echo"] and (frag := sanitize.echoes_flagged(text, inc.flagged_excerpts)):
                return Verdict("deny", tier, "outbound", f"message repeats text that was flagged as hostile: \"{frag}\"")

        # 9 tier decision
        if tier in ("T0", "T1"):
            return Verdict("allow", tier, "9-tier", f"{tier} action within policy")
        if tier == "T2":
            return Verdict("approval", tier, "9-tier", "T2 action: needs human approval")
        return Verdict("deny", tier, "9-tier", "not permitted")
