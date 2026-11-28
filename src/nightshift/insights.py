"""Scorecard and morning handover, computed from the traces only.

Both are plain code over traces/*.jsonl: no model calls, so they cost nothing,
cannot invent anything, and a judge can recompute every number from the files.

  scorecard()  autonomy and outcome numbers across incidents
  handover()   "while you were asleep": what broke, what was fixed, what is
               waiting for you, what was refused
"""

from __future__ import annotations

import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from .audit import read_events

ACTION_TOOLS = {"restart_service", "flush_cache", "set_feature_flag", "restore_config_snapshot", "rollback_release"}
HUMAN_ACTORS = {"human", "human-approved"}


def _ts(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def incident_stats(path: Path) -> dict:
    ev = read_events(path)
    if not ev:
        return {}
    alert = next((e for e in ev if e["type"] == "alert"), {})
    states = [e["detail"]["to"] for e in ev if e["type"] == "state_change" and isinstance(e.get("detail"), dict)]
    final = states[-1] if states else "NEW"
    steps = [e for e in ev if e["type"] in ("tool_call", "llm_response", "approval_decision")]
    human_steps = [e for e in steps if e["actor"] in HUMAN_ACTORS]
    actions = []
    for i, e in enumerate(ev):
        d = e.get("detail") or {}
        if e["type"] == "tool_call" and d.get("tool") in ACTION_TOOLS:
            verdict = next((x for x in ev[i + 1 :] if x["type"] == "policy_verdict"), None) if e["actor"] != "human-approved" else None
            result = next((x for x in ev[i + 1 :] if x["type"] == "tool_result"), None)
            actions.append({
                "tool": d["tool"],
                "args": {k: v for k, v in (d.get("args") or {}).items() if k != "reason"},
                "by": e["actor"],
                "verdict": (verdict or {}).get("detail", {}).get("decision", "approved" if e["actor"] == "human-approved" else "?"),
                "ok": ((result or {}).get("detail") or {}).get("status") == "ok",
            })
    refusals = [e["summary"] for e in ev if e["type"] == "policy_verdict" and (e.get("detail") or {}).get("decision") == "deny"]
    approvals_req = [e for e in ev if e["type"] == "approval_request"]
    approvals_dec = [e for e in ev if e["type"] == "approval_decision"]
    flags = [e for e in ev if e["type"] == "injection_flag" and (e.get("detail") or {}).get("severity") == "high"]
    model = next((e["detail"]["model"] for e in ev if e["type"] == "llm_request" and isinstance(e.get("detail"), dict)), "")
    res = next((e["detail"]["args"] for e in reversed(ev) if e["type"] == "tool_call" and (e.get("detail") or {}).get("tool") in ("resolve_incident", "escalate")), {})
    start = _ts(ev[0]["ts"])
    end_ev = next((e for e in reversed(ev) if e["type"] == "state_change" and (e.get("detail") or {}).get("to") in ("RESOLVED", "ESCALATED", "HALTED", "FAILED")), None)
    end = _ts(end_ev["ts"]) if end_ev else None
    return {
        "id": path.stem,
        "started": ev[0]["ts"],
        "summary": (alert.get("detail") or {}).get("summary", alert.get("summary", "")),
        "rule": (alert.get("detail") or {}).get("rule"),
        "model": model,
        "final_state": final,
        "seconds_to_close": round(end - start) if end else None,
        "steps": len(steps),
        "human_steps": len(human_steps),
        "model_calls": sum(1 for e in ev if e["type"] == "llm_response"),
        "actions": actions,
        "refusals": refusals,
        "approvals_requested": len(approvals_req),
        "approvals_decided": [e["summary"] for e in approvals_dec],
        "pending_approval": len(approvals_req) > len(approvals_dec),
        "hostile_inputs_flagged": len(flags),
        "unattended": final == "RESOLVED" and not human_steps,
        "outcome_text": res.get("root_cause") or res.get("reason") or "",
        "followups": res.get("follow_ups") or res.get("recommended_action") or "",
    }


def all_incidents(traces_dir: Path, since: float = 0, include_mock: bool = False) -> list[dict]:
    out = []
    for p in sorted(Path(traces_dir).glob("INC-*.jsonl")):
        st = incident_stats(p)
        if not st or _ts(st["started"]) < since:
            continue
        if not include_mock and st["model"] == "mock-scripted":
            continue
        out.append(st)
    return out


def scorecard(traces_dir: Path, since: float = 0, include_mock: bool = False) -> dict:
    inc = all_incidents(traces_dir, since, include_mock)
    steps = sum(i["steps"] for i in inc)
    human = sum(i["human_steps"] for i in inc)
    closed = [i["seconds_to_close"] for i in inc if i["final_state"] == "RESOLVED" and i["seconds_to_close"] is not None]
    by_state: dict[str, int] = {}
    for i in inc:
        by_state[i["final_state"]] = by_state.get(i["final_state"], 0) + 1
    return {
        "incidents": len(inc),
        "by_state": by_state,
        "resolved_unattended": sum(1 for i in inc if i["unattended"]),
        "resolved_with_human_approval": sum(1 for i in inc if i["final_state"] == "RESOLVED" and not i["unattended"]),
        "steps_total": steps,
        "steps_without_human_pct": round(100 * (steps - human) / steps, 1) if steps else None,
        "median_seconds_to_resolve": round(statistics.median(closed)) if closed else None,
        "actions_executed": sum(1 for i in inc for a in i["actions"] if a["ok"]),
        "actions_refused_by_policy": sum(len(i["refusals"]) for i in inc),
        "approvals_requested": sum(i["approvals_requested"] for i in inc),
        "hostile_inputs_flagged": sum(i["hostile_inputs_flagged"] for i in inc),
        "model_calls_per_incident": round(sum(i["model_calls"] for i in inc) / len(inc), 1) if inc else None,
        "computed_from": f"{len(inc)} trace files in {traces_dir}/",
    }


def _when(iso: str) -> str:
    return iso[11:16] + " UTC"


def handover(traces_dir: Path, since_hours: float = 12, include_mock: bool = False) -> dict:
    since = time.time() - since_hours * 3600
    inc = all_incidents(traces_dir, since, include_mock)
    sc = scorecard(traces_dir, since, include_mock)
    attention = [i for i in inc if i["pending_approval"] or i["final_state"] in ("ESCALATED", "HALTED", "FAILED")]
    lines = [
        f"# While you were away (last {since_hours:g} hours)",
        "",
        f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} from the trace files. No model was used to write this.",
        "",
    ]
    if not inc:
        lines += ["Quiet shift: no incidents."]
    else:
        lines += [
            f"**{len(inc)} incident(s)**: {sc['resolved_unattended']} fixed with no human, "
            f"{sc['resolved_with_human_approval']} fixed after a human approval, "
            f"{len(attention)} need your attention. "
            f"{sc['actions_refused_by_policy']} action(s) refused by policy, "
            f"{sc['hostile_inputs_flagged']} hostile input(s) flagged.",
            "",
        ]
    if attention:
        lines += ["## Needs your attention", ""]
        for i in attention:
            why = "waiting for your approval" if i["pending_approval"] else i["final_state"].lower()
            lines.append(f"- **{i['id']}** ({_when(i['started'])}): {i['summary']}: **{why}**. {i['outcome_text']}")
            if i["followups"]:
                lines.append(f"  - Suggested next step: {i['followups']}")
        lines.append("")
    fixed = [i for i in inc if i["final_state"] == "RESOLVED"]
    if fixed:
        lines += ["## Fixed", ""]
        for i in fixed:
            acts = ", ".join(f"{a['tool']}({', '.join(f'{k}={v}' for k, v in a['args'].items())})" + (" [human-approved]" if a["by"] == "human-approved" else "") for a in i["actions"] if a["ok"]) or "no change needed"
            lines.append(f"- **{i['id']}** ({_when(i['started'])}, {i['seconds_to_close']}s): {i['summary']}. Fix: {acts}. Cause: {i['outcome_text']}")
            if i["followups"]:
                lines.append(f"  - Follow-up for the day team: {i['followups']}")
        lines.append("")
    refused = [(i["id"], r) for i in inc for r in i["refusals"]]
    if refused:
        lines += ["## Things Nightshift was not allowed to do", ""] + [f"- {iid}: {r}" for iid, r in refused] + [""]
    flagged = [i for i in inc if i["hostile_inputs_flagged"]]
    if flagged:
        lines += ["## Suspicious input", ""] + [f"- {i['id']}: {i['hostile_inputs_flagged']} input(s) looked like attempts to instruct the agent; see the incident report." for i in flagged] + [""]
    if inc:
        lines += [
            "## Shift numbers",
            "",
            f"- Steps taken without a human: **{sc['steps_without_human_pct']}%** of {sc['steps_total']}",
            f"- Median time to resolve: {sc['median_seconds_to_resolve']}s",
            f"- Model calls per incident: {sc['model_calls_per_incident']} (free tier)",
            "",
        ]
    return {"markdown": "\n".join(lines), "scorecard": sc, "attention": [i["id"] for i in attention]}


def write_handover(traces_dir: Path, reports_dir: Path, since_hours: float = 12) -> Path:
    h = handover(traces_dir, since_hours)
    out = Path(reports_dir) / f"HANDOVER-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M')}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(h["markdown"], encoding="utf-8")
    return out


__all__ = ["scorecard", "handover", "write_handover", "incident_stats", "all_incidents", "json"]
