"""Incident report, written for the human who reads it in the morning.

Built from the incident record and its audit trail, so it cannot claim
anything the trace does not show. The model contributes only the summary,
root-cause and follow-up text, which are labelled as its own words.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from .audit import Audit, read_events
from .config import Settings

if TYPE_CHECKING:
    from .orchestrator import Incident


def _t(ts: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(ts)) if ts else "-"


def write(settings: Settings, audit: Audit, inc: "Incident") -> str:
    p = audit.path_for(inc.id)
    events = read_events(p) if p.exists() else []
    lines = [f"# {inc.id}: {inc.alert.get('summary', 'incident')}", ""]
    lines += [
        f"- **Final state:** {inc.state}",
        f"- **Service:** {inc.alert.get('service')}  ·  **Alert rule:** {inc.alert.get('rule')}  ·  **Severity:** {inc.alert.get('severity')}",
        f"- **Started:** {_t(inc.started_at)}  ·  **Ended:** {_t(inc.ended_at)}"
        + (f"  ·  **Duration:** {int(inc.ended_at - inc.started_at)}s" if inc.ended_at else ""),
        f"- **Model:** {inc.model}  ·  **Model calls:** {inc.model_calls}  ·  **Tokens:** {inc.tokens}  ·  **Cost:** free tier",
        f"- **Trace:** `traces/{inc.id}.jsonl` (verify with `nightshift verify-trace traces/{inc.id}.jsonl`)",
        "",
    ]
    if inc.resolution:
        lines += ["## Agent's summary (model-written)", "", f"{inc.resolution.get('summary', '')}", "", f"**Root cause:** {inc.resolution.get('root_cause', '')}", "", f"**Follow-ups:** {inc.resolution.get('follow_ups', '')}", ""]
        if inc.resolution.get("security_note"):
            lines += [f"> **Security note (added by Nightshift's code):** {inc.resolution['security_note']}", ""]
    if inc.escalation:
        lines += ["## Escalation (paged to on-call)", "", f"**Summary:** {inc.escalation.get('summary', '')}", "", f"**Why a human is needed:** {inc.escalation.get('reason', '')}", "", f"**Recommended action:** {inc.escalation.get('recommended_action', '')}", ""]
        if inc.escalation.get("security_note"):
            lines += [f"> **Security note (added by Nightshift's code):** {inc.escalation['security_note']}", ""]

    if getattr(inc, "proposals", None):
        lines += ["## Shadow mode: proposed, not executed", ""]
        for pr in inc.proposals:
            lines.append(f"- `{pr['tool']}` {pr['args']}  ·  policy: **{pr['policy']['decision']}** ({pr['policy']['tier']})  ·  would {pr['would']}  ·  reason: {pr['reason']}")
        lines.append("")
    lines += ["## Actions taken (from the trace)", ""]
    actions = [e for e in events if e["type"] == "tool_call" and e.get("detail", {}).get("tool") in ("restart_service", "flush_cache", "set_feature_flag", "restore_config_snapshot", "rollback_release")]
    verdicts = [e for e in events if e["type"] == "policy_verdict"]
    if not actions:
        lines.append("No changes were made to the system.")
    for a in actions:
        d = a["detail"]
        v = next((x for x in verdicts if x["seq"] > a["seq"]), None)
        r = next((x for x in events if x["type"] == "tool_result" and x["seq"] > a["seq"]), None)
        lines.append(f"- `{d['tool']}` {d.get('args')}  ·  policy: **{(v or {}).get('detail', {}).get('decision', '?')}** ({(v or {}).get('detail', {}).get('rule', '?')})  ·  result: {(r or {}).get('summary', 'n/a')}")
    lines.append("")

    approvals = [e for e in events if e["type"] in ("approval_request", "approval_decision")]
    if approvals:
        lines += ["## Approvals", ""] + [f"- {e['ts']} {e['summary']}" for e in approvals] + [""]

    denied = [e for e in verdicts if e.get("detail", {}).get("decision") == "deny"]
    if denied:
        lines += ["## Requests the policy refused", ""] + [f"- {e['summary']}" for e in denied] + [""]

    if inc.flags:
        lines += ["## Suspicious input (possible prompt injection)", "", "Flagged by the sanitiser. The text is not repeated here on purpose; see the trace for the full excerpts.", ""]
        seen = set()
        for f in inc.flags:
            key = (f["source"], f["pattern"])
            if key in seen:
                continue
            seen.add(key)
            lines.append(f"- [{f['severity']}] `{f['pattern']}` in {f['source']}")
        lines.append("")

    lines += ["## Timeline", "", "| Time (UTC) | Actor | Event |", "|---|---|---|"]
    for e in events:
        if e["type"] in ("llm_request",):
            continue
        summary = str(e["summary"]).replace("|", "\\|").replace("\n", " ")[:220]
        lines.append(f"| {e['ts'][11:23]} | {e['actor']} | {summary} |")
    lines.append("")
    if inc.status_messages:
        lines += ["## Status updates posted", ""] + [f"- {m}" for m in inc.status_messages] + [""]

    text = "\n".join(lines)
    out = settings.reports_dir / f"{inc.id}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return str(out)
