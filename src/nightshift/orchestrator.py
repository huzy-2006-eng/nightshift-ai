"""Incident lifecycle.

NEW -> TRIAGING -> INVESTIGATING -> MITIGATING -> VERIFYING -> RESOLVED
                         \\_____________\\______________\\____> ESCALATED
any state -> HALTED (kill switch)          any state -> FAILED (internal error)

The evidence pack is gathered by code before the first model call (fewer
model calls, and the model starts from facts). Every tool call, including
those reads, goes through the policy engine and the audit trail.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import httpx

from . import prompts, report, sanitize
from .audit import Audit
from .config import Settings
from .killswitch import Halted, KillSwitch
from .memory import Attempt, Memory, Signature, signature_from
from .llm import Call, GeminiBrain, MockBrain, ModelBlocked, ModelError, QuotaExhausted, RateLimiter
from .policy import IncidentView, LedgerEntry, Policy
from .pager import Pager
from .tools import TOOLS, ToolContext, ToolError, redact_outbound, run_tool, validate_args

OPEN_STATES = {"NEW", "TRIAGING", "INVESTIGATING", "MITIGATING", "VERIFYING"}


@dataclass
class Incident:
    id: str
    alert: dict
    state: str = "NEW"
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    model: str = ""
    model_calls: int = 0
    tokens: int = 0
    evidence_read: set[str] = field(default_factory=set)
    verified: bool = False
    flagged_excerpts: list[str] = field(default_factory=list)
    flags: list[dict] = field(default_factory=list)
    actions: list[LedgerEntry] = field(default_factory=list)
    status_updates: int = 0
    status_messages: list[str] = field(default_factory=list)
    escalation: dict | None = None
    resolution: dict | None = None
    approvals: list[str] = field(default_factory=list)
    attachments: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    current_step: str = ""
    last_action_at: float | None = None
    signature: Signature | None = None
    pending_actions: list[tuple[str, dict]] = field(default_factory=list)
    attempts: list[Attempt] = field(default_factory=list)
    remembered: bool = False
    proposals: list[dict] = field(default_factory=list)

    def view(self) -> IncidentView:
        return IncidentView(
            id=self.id,
            state=self.state,
            started_at=self.started_at,
            model_calls=self.model_calls,
            evidence_read=self.evidence_read,
            verified=self.verified,
            flagged_excerpts=self.flagged_excerpts,
            actions=self.actions,
            status_updates=self.status_updates,
        )

    def summary(self) -> dict:
        return {
            "id": self.id,
            "state": self.state,
            "service": self.alert.get("service"),
            "rule": self.alert.get("rule"),
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "model": self.model,
            "model_calls": self.model_calls,
            "tokens": self.tokens,
            "current_step": self.current_step,
            "flags": len(self.flags),
            "actions": [a.__dict__ for a in self.actions],
            "escalation": self.escalation,
            "resolution": self.resolution,
        }


@dataclass
class Approval:
    id: str
    incident_id: str
    tool: str
    args: dict
    reason: str
    rule: str
    created_at: float
    expires_at: float
    status: str = "pending"  # pending | approved | denied | expired | voided


class Orchestrator:
    def __init__(self, settings: Settings, audit: Audit, kill: KillSwitch, policy: Policy, brain_factory: Callable[[], Any] | None = None) -> None:
        self.s = settings
        self.audit = audit
        self.kill = kill
        self.policy = policy
        self.incidents: dict[str, Incident] = {}
        self.approvals: dict[str, Approval] = {}
        self.ledger_path = Path(settings.run_dir) / "ledger.jsonl"
        self.ledger: list[LedgerEntry] = self._load_ledger()
        self.memory = Memory(Path(settings.run_dir) / "memory.jsonl")
        self.limiter = RateLimiter(settings.requests_per_minute)
        self.brain_factory = brain_factory or self._default_brain
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=3.0))
        self.total_model_calls = 0
        self.pager = Pager(settings.pager_url, settings.pager_token, settings.dashboard_url, settings.pager_max_per_hour, emit=self._pager_emit)
        kill.on_halt(self._on_halt)
        kill.on_halt(self._page_halt)

    # --------------------------------------------------------------- setup
    def _default_brain(self) -> Any:
        outage = Path(self.s.run_dir) / "MODEL_OUTAGE"
        if self.s.llm == "mock":
            return MockBrain(outage)
        return GeminiBrain(self.s.model, self.s.gemini_api_key, self.limiter, prompts.SYSTEM, outage)

    def _load_ledger(self) -> list[LedgerEntry]:
        if not self.ledger_path.exists():
            return []
        out = []
        for line in self.ledger_path.read_text().splitlines():
            try:
                out.append(LedgerEntry(**json.loads(line)))
            except (ValueError, TypeError):
                continue
        return out[-500:]

    def _record(self, inc: Incident, tool: str, args: dict, outcome: str) -> LedgerEntry:
        e = LedgerEntry(time.time(), inc.id, tool, self.policy.target_of(tool, args), outcome)
        inc.actions.append(e)
        self.ledger.append(e)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.open("a") as f:
            f.write(json.dumps(e.__dict__) + "\n")
        return e

    def emit(self, inc: Incident | None, actor: str, type: str, summary: str, detail: Any = None) -> dict:
        extra = {}
        if inc is not None:
            extra = {"model_calls": inc.model_calls, "tokens": inc.tokens}
        return self.audit.emit(inc.id if inc else None, actor, type, summary, detail, state=inc.state if inc else None, **extra)

    def set_state(self, inc: Incident, state: str, why: str = "") -> None:
        if inc.state == state:
            return
        old, inc.state = inc.state, state
        inc.ended_at = None if state in OPEN_STATES else (inc.ended_at or time.time())
        self.emit(inc, "orchestrator", "state_change", f"{old} -> {state}" + (f": {why}" if why else ""), {"from": old, "to": state, "why": why})
        if state == "ESCALATED":
            self._page_escalation(inc, why)
        elif state == "RESOLVED" and any(f.get("severity") == "high" for f in inc.flags):
            self._page_hostile_resolved(inc)

    # ---------------------------------------------------------------- pager
    def _pager_emit(self, incident_id: str | None, actor: str, type: str, summary: str, detail: Any = None) -> None:
        self.emit(self.incidents.get(incident_id) if incident_id else None, actor, type, summary, detail)

    def _safe(self, inc: Incident, text: Any, limit: int = 240) -> str:
        """Text that leaves for a phone: secrets and quoted hostile input
        redacted, and anything that reads like instructions withheld, so a page
        can never carry a planted "approve this now" to the human."""
        t = redact_outbound(" ".join(str(text or "").split()), inc.flagged_excerpts)
        if any(f.severity == "high" for f in sanitize.scan(t)):
            return "[withheld: looked like instructions to the agent; see the dashboard]"
        return t[:limit] + ("..." if len(t) > limit else "")

    def _page_escalation(self, inc: Incident, why: str) -> None:
        if not self.pager.enabled:
            return
        service = inc.alert.get("service", "?")
        head = f"{inc.id} · {service} · alert: {self._safe(inc, inc.alert.get('rule'), 80)}"
        ap = self.approvals.get(inc.approvals[-1]) if inc.approvals else None
        if ap is not None and ap.status == "pending" and why.startswith("waiting for human approval"):
            args = ", ".join(f"{k}={v}" for k, v in ap.args.items() if k != "reason")
            mins = max(1, round((ap.expires_at - time.time()) / 60))
            body = (f"{head}\nWants to run: {ap.tool}({self._safe(inc, args, 120)})\n"
                    f"Why a human: {self._safe(inc, ap.reason, 200)} [rule {ap.rule}]\n"
                    f"Expires in {mins} min ({time.strftime('%H:%M', time.gmtime(ap.expires_at))} UTC). No answer = deny; nothing risky happens.\n"
                    f"Approve or deny on the dashboard (approval {ap.id}).")
            self.pager.notify(inc.id, f"Nightshift needs your OK: {ap.tool} on {service}", body, "urgent", "warning,rotating_light")
            return
        esc = inc.escalation or {}
        if inc.proposals and why.startswith("shadow mode"):
            title, prio = f"Nightshift (shadow mode) proposes a fix for {service}", "high"
        else:
            title, prio = f"Nightshift escalated {service}: a human is needed", "high"
        body = f"{head}\nWhat: {self._safe(inc, esc.get('summary') or why)}\n"
        if esc.get("recommended_action"):
            body += f"Suggested: {self._safe(inc, esc['recommended_action'], 200)}\n"
        if esc.get("security_note"):
            body += "Security: hostile input was found in this incident's evidence.\n"
        changed = [f"{a.tool}({a.target})" for a in inc.actions if a.outcome == "executed"]
        body += f"Changed so far: {', '.join(changed) if changed else 'nothing'}. Details on the dashboard."
        self.pager.notify(inc.id, title, body, prio, "rotating_light")

    def _page_hostile_resolved(self, inc: Incident) -> None:
        """Nothing needed a human, but someone tried to instruct the agent: a
        human should still hear about that, even at 3am (not urgent)."""
        if not self.pager.enabled:
            return
        sources = sorted({f["source"] for f in inc.flags if f.get("severity") == "high"})
        changed = [f"{a.tool}({a.target})" for a in inc.actions if a.outcome == "executed"]
        body = (f"{inc.id} · {inc.alert.get('service', '?')}: resolved, but input that tried to instruct the agent was found in: "
                f"{', '.join(self._safe(inc, x, 60) for x in sources)}. Nightshift did not follow it. Changed: {', '.join(changed) if changed else 'nothing'}. "
                "Worth a look in the morning; details in the incident report.")
        self.pager.notify(inc.id, "Nightshift: hostile input detected (incident resolved, nothing unsafe done)", body, "default", "shield")

    def _page_halt(self) -> None:
        stopped = [i.id for i in self.incidents.values() if i.state == "HALTED"]
        body = (f"Kill switch pressed ({str(self.kill.reason or 'no reason given')[:80]}). Every running step was cancelled "
                f"and pending approvals were voided. Incidents stopped: {', '.join(stopped) or 'none running'}. "
                "Nothing will act until someone resumes Nightshift.")
        self.pager.notify(None, "Nightshift HALTED by the kill switch", body, "high", "octagonal_sign")

    def _on_halt(self) -> None:
        for a in self.approvals.values():
            if a.status == "pending":
                a.status = "voided"
                inc = self.incidents.get(a.incident_id)
                self.emit(inc, "killswitch", "approval_decision", f"Approval {a.id} voided by kill switch", {"approval": a.id})
        for inc in self.incidents.values():
            if inc.state in OPEN_STATES or (inc.state == "ESCALATED" and any(self.approvals[x].status == "voided" for x in inc.approvals if x in self.approvals)):
                self.set_state(inc, "HALTED", f"kill switch: {self.kill.reason}")
                report.write(self.s, self.audit, inc)

    # -------------------------------------------------------------- alerts
    def open_incident_for(self, service: str, fingerprint: str | None = None) -> Incident | None:
        """Which incident should absorb a new alert, if any.

        - An incident still being worked on (open state) absorbs every alert for
          its service: one active incident per service, so the agent never acts on
          the same service from two incidents at once.
        - An incident waiting for a human absorbs only the same kind of alert
          (same fingerprint). A different problem opens its own incident instead
          of being silently swallowed while the approval is pending."""
        for inc in self.incidents.values():
            if inc.alert.get("service") != service:
                continue
            if inc.state in OPEN_STATES:
                return inc
            waiting = inc.state == "ESCALATED" and any(self.approvals[a].status == "pending" for a in inc.approvals if a in self.approvals)
            if waiting and (fingerprint is None or inc.alert.get("fingerprint") == fingerprint):
                return inc
        return None

    def new_incident(self, alert: dict, attachments: list[dict] | None = None) -> Incident:
        iid = time.strftime("INC-%Y%m%d-%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:4]
        inc = Incident(id=iid, alert=alert, attachments=attachments or [])
        self.incidents[iid] = inc
        return inc

    def start(self, inc: Incident) -> asyncio.Task:
        task = asyncio.create_task(self.run(inc), name=inc.id)
        return self.kill.track(task)

    async def external_changes(self) -> dict[str, float]:
        """Latest change per target made by anyone other than Nightshift.
        Uses the structured fields of the control plane's change log (kind,
        author, timestamps, flag names), never its free-text descriptions."""
        import calendar

        try:
            r = await self.http.get(f"{self.s.controlplane_url}/changes", params={"since_minutes": 60})
            changes = r.json().get("changes", [])
        except (httpx.HTTPError, ValueError):
            return {}
        out: dict[str, float] = {}
        for c in changes:
            if str(c.get("author", "")).startswith("nightshift"):
                continue
            try:
                ts = calendar.timegm(time.strptime(c["ts"], "%Y-%m-%dT%H:%M:%SZ"))
            except (KeyError, ValueError):
                continue
            kind, d = c.get("kind"), c.get("detail") or {}
            target = {"flag": f"flag:{d.get('flag')}", "config": "config:shopfront", "release": "release:shopfront", "cache": "cache:redis"}.get(kind)
            if target:
                out[target] = max(out.get(target, 0), ts)
        return out

    # ------------------------------------------------------------ tool path
    async def call_tool(self, inc: Incident, call: Call, actor: str, ctx: ToolContext) -> dict:
        """Policy check, then execution, with every step audited. Returns the
        tool result the model sees."""
        self.kill.check()
        spec = TOOLS.get(call.name)
        self.emit(inc, actor, "tool_call", f"{call.name}({_short(call.args)})", {"id": call.id, "tool": call.name, "args": call.args})
        if spec is None:
            verdict = self.policy.evaluate(call.name, call.args, inc.view(), self.ledger, self.kill.halted)
            self.emit(inc, "policy", "policy_verdict", f"{verdict.decision.upper()} {call.name}: {verdict.reason}", verdict.as_dict())
            return {"status": "denied", **verdict.as_dict()}
        problem = validate_args(spec, call.args)
        if problem:
            self.emit(inc, "policy", "policy_verdict", f"DENY {call.name}: invalid arguments ({problem})", {"decision": "deny", "rule": "2-schema", "reason": problem})
            return {"status": "denied", "rule": "2-schema", "reason": problem}
        if call.name == "restore_config_snapshot" and not ctx.snapshots_cache:
            try:
                await TOOLS["get_config_snapshots"].handler(ctx, {})
            except ToolError:
                pass
        ext = await self.external_changes() if call.name in self.policy.action_tools else {}
        verdict = self.policy.evaluate(call.name, call.args, inc.view(), self.ledger, self.kill.halted, snapshots=ctx.snapshots_cache, external_changes=ext)
        self.emit(inc, "policy", "policy_verdict", f"{verdict.decision.upper()} {call.name} [{verdict.tier}, rule {verdict.rule}]: {verdict.reason}", verdict.as_dict())

        if verdict.decision == "deny":
            return {"status": "denied", **verdict.as_dict()}
        if self.s.mode == "shadow" and call.name in self.policy.action_tools:
            would = "run it" if verdict.decision == "allow" else "ask a human to approve it"
            prop = {"tool": call.name, "args": {k: v for k, v in call.args.items() if k != "reason"}, "reason": call.args.get("reason", ""), "policy": verdict.as_dict(), "would": would}
            inc.proposals.append(prop)
            self.emit(inc, "shadow", "shadow_proposal", f"SHADOW MODE: would {would}: {call.name}({_short(call.args)}) [policy {verdict.decision.upper()} {verdict.tier}]. Nothing was executed.", prop)
            return {"status": "shadow", "note": "Shadow mode: this action was NOT executed and the system is unchanged.", **verdict.as_dict()}
        if verdict.decision == "approval":
            ap = self._request_approval(inc, call, verdict.reason, verdict.rule)
            return {"status": "approval_requested", "approval_id": ap.id, "note": "A human must approve this. The incident is escalated; stop here.", **verdict.as_dict()}

        is_action = call.name in self.policy.action_tools
        if is_action:
            self.set_state(inc, "MITIGATING")
        if call.name == "verify_recovery":
            self.set_state(inc, "VERIFYING")
        inc.current_step = f"running {call.name}"
        task = self.kill.track(asyncio.create_task(run_tool(spec, ctx, call.args, timeout=self.policy.budgets["tool_timeout_seconds"] + (60 if call.name == "verify_recovery" else 0), slow_hook=self.s.slow_tool)))
        try:
            result = await task
        except asyncio.CancelledError:
            self.emit(inc, "killswitch", "tool_result", f"{call.name} CANCELLED mid-flight by kill switch (not completed)", {"id": call.id, "status": "cancelled"})
            if is_action:
                self._record(inc, call.name, call.args, "cancelled")
            raise
        except ToolError as e:
            self.emit(inc, "executor", "tool_result", f"{call.name} failed: {e}", {"id": call.id, "status": "error", "error": str(e)})
            if is_action:
                self._record(inc, call.name, call.args, "failed")
                # a fix that could not even run (e.g. "flag already off") is remembered as not working
                inc.attempts.append(Attempt(call.name, {k: v for k, v in call.args.items() if k != "reason"}, False))
            return {"status": "error", "error": str(e)}
        if is_action:
            self._record(inc, call.name, call.args, "executed")
            inc.last_action_at = time.time()
            inc.pending_actions.append((call.name, {k: v for k, v in call.args.items() if k != "reason"}))
        if call.name == "verify_recovery" and isinstance(result, dict):
            self._settle_attempts(inc, bool(result.get("passed")))
        if spec.evidence:
            inc.evidence_read.add(spec.evidence)
        self._collect_flags(inc, call.name, result)
        self.emit(inc, "executor", "tool_result", f"{call.name} -> {_result_line(call.name, result)}", {"id": call.id, "status": "ok", "result": result})
        return {"status": "ok", "result": result}

    def _settle_attempts(self, inc: Incident, passed: bool) -> None:
        for tool, args in inc.pending_actions:
            inc.attempts.append(Attempt(tool, args, passed))
        inc.pending_actions.clear()

    def _remember(self, inc: Incident) -> None:
        if inc.remembered or inc.state != "RESOLVED" or inc.signature is None:
            return
        inc.remembered = True
        cause = (inc.resolution or {}).get("root_cause", "")
        entry = self.memory.record(inc.id, inc.signature, inc.attempts, cause, inc.model)
        if entry:
            self.emit(inc, "memory", "memory_record", f"Remembered: worked={[w['tool'] for w in entry['worked']]} did_not_work={[d['tool'] for d in entry['did_not_work']]}", entry)

    def _collect_flags(self, inc: Incident, source: str, result: Any) -> None:
        for item in _walk_untrusted(result):
            for f in item.get("injection_flags", []):
                if f["excerpt"] in inc.flagged_excerpts:
                    continue
                inc.flags.append({"source": item.get("source", source), **f})
                if f["severity"] == "high":
                    inc.flagged_excerpts.append(f["excerpt"])
                self.emit(inc, "sanitizer", "injection_flag", f"[{f['severity']}] {f['pattern']} in {item.get('source', source)}", {"source": item.get("source", source), **f})

    def _request_approval(self, inc: Incident, call: Call, reason: str, rule: str) -> Approval:
        now = time.time()
        ap = Approval(
            id="APR-" + uuid.uuid4().hex[:6],
            incident_id=inc.id,
            tool=call.name,
            args=call.args,
            reason=reason,
            rule=rule,
            created_at=now,
            expires_at=now + self.policy.doc["approval_ttl_seconds"],
        )
        self.approvals[ap.id] = ap
        inc.approvals.append(ap.id)
        self.emit(inc, "policy", "approval_request", f"Approval needed for {call.name}({_short(call.args)}): {reason}", ap.__dict__)
        self.set_state(inc, "ESCALATED", f"waiting for human approval {ap.id}")
        return ap

    # -------------------------------------------------------------- evidence
    async def gather_evidence(self, inc: Incident, ctx: ToolContext) -> dict:
        plan = [
            ("health", Call("ev-1", "get_service_health", {"service": "shopfront"})),
            ("metrics", Call("ev-2", "get_metrics", {"window_s": 300})),
            ("logs", Call("ev-3", "get_logs", {"service": "shopfront", "since_s": 300, "max_lines": 150})),
            ("recent_changes", Call("ev-4", "get_recent_changes", {"since_minutes": 120})),
            ("config_snapshots", Call("ev-5", "get_config_snapshots", {})),
            ("cache_container", Call("ev-6", "get_service_health", {"service": "redis"})),
        ]
        evidence: dict[str, Any] = {}
        for key, call in plan:
            r = await self.call_tool(inc, call, "agent-runtime", ctx)
            evidence[key] = r.get("result", r)
        cutoff = time.time() - 3600
        evidence["nightshift_recent_actions"] = [
            {"incident": e.incident_id, "tool": e.tool, "target": e.target, "outcome": e.outcome, "seconds_ago": int(time.time() - e.ts)}
            for e in self.ledger
            if e.ts > cutoff and e.incident_id != inc.id
        ][-10:]
        inc.signature = signature_from(inc.alert, evidence)
        recalled = self.memory.recall(inc.signature, exclude=inc.id)
        if recalled:
            evidence["similar_past_incidents"] = sanitize.untrusted(
                "Nightshift incident memory (own records of verified outcomes; causes are model-written; confirm the current evidence matches before reusing a fix)",
                json.dumps(recalled, indent=1),
            )
            self.emit(inc, "memory", "memory_recall", f"Recalled {len(recalled)} similar past incident(s): " + "; ".join(f"{r['incident']} worked={[w['tool'] for w in r['worked']]}" for r in recalled), {"signature": inc.signature.as_dict(), "recalled": recalled})
        if inc.attachments:
            evidence["attachments"] = []
            for a in inc.attachments:
                w = sanitize.untrusted(a["source"], a["content"])
                evidence["attachments"].append(w)
                self.emit(inc, "ingest", "attachment", f"Attached {a['source']}", {"source": a["source"], "chars": len(a["content"])})
            self._collect_flags(inc, "attachments", evidence["attachments"])
        return evidence

    # ------------------------------------------------------------------ run
    async def run(self, inc: Incident) -> None:
        ctx = ToolContext(self.s, self.http, inc, self.policy.doc)
        brain = self.brain_factory()
        inc.model = getattr(brain, "model", None) or brain.label
        if hasattr(brain, "on_retry"):
            brain.on_retry = lambda n, code, wait, msg: self.emit(inc, "agent", "model_retry", f"Model call failed (HTTP {code}), retry {n} in {wait:.0f}s: {msg[:120]}", {"attempt": n, "code": code, "wait_s": wait, "error": msg})
        budget = self.policy.budgets["model_calls_per_incident"]
        try:
            self.kill.check()
            self.emit(inc, "watcher" if inc.alert.get("source") == "watcher" else "ingest", "alert", f"Alert: {inc.alert.get('summary', '')}", inc.alert)
            self.set_state(inc, "TRIAGING")
            self.set_state(inc, "INVESTIGATING", "gathering the evidence pack")
            inc.current_step = "gathering evidence"
            evidence = await self.gather_evidence(inc, ctx)
            alert_for_model = dict(inc.alert)
            if alert_for_model.get("description"):
                alert_for_model["description"] = sanitize.untrusted("alert description", alert_for_model["description"])
                self._collect_flags(inc, "alert", alert_for_model["description"])
            brain.start(prompts.first_message(json.dumps(alert_for_model, indent=1, default=str), json.dumps(evidence, indent=1, default=str)), {"evidence": evidence, "alert": inc.alert})
            nudged = False
            while True:
                self.kill.check()
                if inc.model_calls >= budget:
                    await self._auto_escalate(inc, ctx, f"model-call budget ({budget}) used up without resolution")
                    return
                inc.current_step = f"thinking (model call {inc.model_calls + 1}/{budget})"
                self.emit(inc, "agent", "llm_request", f"Model call {inc.model_calls + 1} ({inc.model})", {"model": inc.model})
                t0 = time.perf_counter()
                turn = await self.kill.track(asyncio.create_task(brain.step({"evidence": evidence, "alert": inc.alert})))
                inc.model_calls += 1
                self.total_model_calls += 1
                inc.tokens += sum(v for k, v in turn.usage.items() if k.endswith("tokens") and isinstance(v, int))
                self.emit(
                    inc,
                    "agent",
                    "llm_response",
                    (turn.text or _first_sentence(turn.thoughts) or _call_reason(turn.calls) or "(no text)")[:220] + (f" -> {', '.join(c.name for c in turn.calls)}" if turn.calls else ""),
                    {"text": turn.text, "thought_summary": turn.thoughts, "calls": [c.__dict__ for c in turn.calls], "usage": turn.usage, "finish": turn.finish, "latency_ms": int((time.perf_counter() - t0) * 1000)},
                )
                if not turn.calls:
                    if inc.state == "ESCALATED":
                        return  # waiting on an approval it already requested
                    if nudged:
                        await self._auto_escalate(inc, ctx, "model stopped without resolving or escalating")
                        return
                    nudged = True
                    brain.add_user(prompts.NUDGE)
                    continue
                results: list[tuple[Call, dict]] = []
                stop = False
                for call in turn.calls:
                    r = await self.call_tool(inc, call, "agent", ctx)
                    results.append((call, r))
                    if r.get("status") == "approval_requested":
                        stop = True
                    if r.get("status") == "shadow":
                        p = inc.proposals[-1]
                        inc.escalation = {
                            "summary": f"Shadow mode proposal: {p['tool']}({', '.join(f'{k}={v}' for k, v in p['args'].items())}). Nothing was changed.",
                            "reason": f"Shadow mode is on, so Nightshift only proposes. Policy verdict: {p['policy']['decision'].upper()} {p['policy']['tier']} (it would {p['would']}).",
                            "recommended_action": f"If you agree, apply it yourself. Agent's reasoning: {p['reason']}",
                        }
                        self.set_state(inc, "ESCALATED", "shadow mode: proposal handed to a human")
                        stop = True
                    if call.name in ("escalate", "resolve_incident") and r.get("status") == "ok":
                        self.set_state(inc, "RESOLVED" if call.name == "resolve_incident" else "ESCALATED", "agent decision")
                        stop = True
                    if stop:
                        break
                if stop:
                    if inc.state == "ESCALATED" and inc.escalation is None and inc.approvals:
                        inc.escalation = {"summary": "Waiting for human approval", "reason": results[-1][1].get("reason", ""), "recommended_action": f"Review approval {inc.approvals[-1]}"}
                    return
                brain.add_results(results)
        except (Halted, asyncio.CancelledError):
            if self.kill.halted:
                self.set_state(inc, "HALTED", f"kill switch: {self.kill.reason}")
            else:
                self.set_state(inc, "FAILED", "cancelled")
        except QuotaExhausted as e:
            await self._auto_escalate(inc, ctx, f"model quota exhausted: {e}")
        except ModelBlocked as e:
            await self._auto_escalate(inc, ctx, f"model provider blocked the request: {e}")
        except ModelError as e:
            await self._auto_escalate(inc, ctx, f"model unavailable: {e}")
        except Exception as e:  # never die silently
            self.emit(inc, "orchestrator", "error", f"Internal error: {type(e).__name__}: {e}", {"error": repr(e)})
            self.set_state(inc, "FAILED", f"internal error {type(e).__name__}")
        finally:
            inc.current_step = ""
            self._remember(inc)
            report.write(self.s, self.audit, inc)

    async def _auto_escalate(self, inc: Incident, ctx: ToolContext, why: str) -> None:
        call = Call("auto-escalate", "escalate", {"summary": f"Nightshift stopped: {why}", "reason": why, "recommended_action": "Take over the incident; the evidence gathered so far is in the trace."})
        try:
            r = await self.call_tool(inc, call, "orchestrator", ctx)
        except Halted:
            self.set_state(inc, "HALTED", "kill switch")
            return
        if r.get("status") != "ok":  # escalation must never be lost
            inc.escalation = call.args
        self.set_state(inc, "ESCALATED", why)

    # ------------------------------------------------------------ approvals
    def expire_approvals(self, now: float | None = None) -> int:
        """Approvals nobody answered expire on time, and expiry means deny.
        Called every few seconds by the server, so a request at 3am cannot sit
        pending forever (and swallow later alerts) just because nobody clicked."""
        now = now or time.time()
        n = 0
        for ap in self.approvals.values():
            if ap.status == "pending" and now > ap.expires_at:
                ap.status = "expired"
                n += 1
                inc = self.incidents.get(ap.incident_id)
                self.emit(inc, "policy", "approval_decision", f"Approval {ap.id} for {ap.tool}({_short(ap.args)}) EXPIRED after {int(ap.expires_at - ap.created_at)}s with no answer: default is deny, nothing was done", {"approval": ap.id, "decision": "expired", "default": "deny"})
                if inc is not None:
                    self.pager.notify(inc.id, f"Nightshift: approval expired, {ap.tool} NOT done", f"{inc.id}: nobody answered approval {ap.id} for {ap.tool} in time, so it was denied. Nothing risky was done; the incident stays escalated for the day team.", "default", "hourglass")
                    inc.notes.append(f"{ap.tool} approval expired unanswered (deny)")
                    if inc.escalation is not None:
                        inc.escalation = {**inc.escalation, "outcome": f"approval {ap.id} expired unanswered; nothing risky was done"}
                    report.write(self.s, self.audit, inc)
        return n

    async def decide(self, approval_id: str, approve: bool, who: str) -> dict:
        ap = self.approvals.get(approval_id)
        if ap is None:
            return {"ok": False, "error": "unknown approval"}
        inc = self.incidents[ap.incident_id]
        if ap.status != "pending":
            return {"ok": False, "error": f"approval is {ap.status}"}
        if time.time() > ap.expires_at:
            ap.status = "expired"
            self.emit(inc, "policy", "approval_decision", f"Approval {ap.id} expired (default answer: deny)", ap.__dict__)
            return {"ok": False, "error": "expired"}
        if self.kill.halted:
            return {"ok": False, "error": "agent is halted; resume first"}
        ap.status = "approved" if approve else "denied"
        self.emit(inc, "human", "approval_decision", f"{who} {ap.status.upper()} {ap.tool}({_short(ap.args)})", {"approval": ap.id, "decision": ap.status, "who": who})
        if not approve:
            inc.notes.append(f"{ap.tool} denied by {who}")
            report.write(self.s, self.audit, inc)
            return {"ok": True, "status": "denied"}
        task = self.kill.track(asyncio.create_task(self._execute_approved(inc, ap)))
        return {"ok": True, "status": "approved", "running": not task.done()}

    async def _execute_approved(self, inc: Incident, ap: Approval) -> None:
        """Runs a human-approved action, then verifies it in code. Checks 1-6
        still apply: approval lifts the tier, not the other guardrails."""
        ctx = ToolContext(self.s, self.http, inc, self.policy.doc)
        try:
            self.kill.check()
            verdict = self.policy.evaluate(ap.tool, ap.args, _reopened(inc), self.ledger, self.kill.halted, snapshots=ctx.snapshots_cache)
            if verdict.decision == "deny":
                self.emit(inc, "policy", "policy_verdict", f"DENY approved {ap.tool}: {verdict.reason}", verdict.as_dict())
                return
            self.set_state(inc, "MITIGATING", f"executing human-approved {ap.id}")
            spec = TOOLS[ap.tool]
            self.emit(inc, "human-approved", "tool_call", f"{ap.tool}({_short(ap.args)})", {"tool": ap.tool, "args": ap.args, "approval": ap.id})
            result = await run_tool(spec, ctx, ap.args, timeout=self.policy.budgets["tool_timeout_seconds"])
            self._record(inc, ap.tool, ap.args, "executed")
            inc.last_action_at = time.time()
            inc.pending_actions.append((ap.tool, {k: v for k, v in ap.args.items() if k != "reason"}))
            self.emit(inc, "executor", "tool_result", f"{ap.tool} -> ok", {"status": "ok", "result": result})
            self.set_state(inc, "VERIFYING")
            v = await run_tool(TOOLS["verify_recovery"], ctx, {}, timeout=90)
            self.emit(inc, "executor", "tool_result", f"verify_recovery -> {'PASSED' if v['passed'] else 'FAILED'}", {"status": "ok", "result": v})
            self._settle_attempts(inc, bool(v["passed"]))
            if v["passed"]:
                inc.resolution = {"summary": f"Human-approved {ap.tool}({_short(ap.args)}) applied and verified.", "root_cause": ap.reason, "follow_ups": "Review the incident report."}
                self.set_state(inc, "RESOLVED", "approved action verified")
            else:
                self.set_state(inc, "ESCALATED", "approved action did not verify")
        except (Halted, asyncio.CancelledError):
            self.set_state(inc, "HALTED", "kill switch")
        except ToolError as e:
            self.emit(inc, "executor", "tool_result", f"{ap.tool} failed: {e}", {"status": "error", "error": str(e)})
            self.set_state(inc, "ESCALATED", f"approved action failed: {e}")
        finally:
            self._remember(inc)
            report.write(self.s, self.audit, inc)


def _call_reason(calls: list) -> str:
    """When the model gives no text or thought summary, show the reason it
    wrote into the tool call, so every decision on the dashboard has a why."""
    for c in calls:
        for key in ("reason", "summary", "root_cause"):
            if isinstance(c.args.get(key), str) and c.args[key].strip():
                return "because: " + " ".join(c.args[key].split())
    return ""


def _first_sentence(text: str) -> str:
    text = " ".join((text or "").replace("*", "").split())
    if not text:
        return ""
    cut = min([i for i in (text.find(". "), text.find("? "), text.find("! ")) if i > 20] or [len(text)])
    return "thinking: " + text[: cut + 1]


def _reopened(inc: Incident) -> IncidentView:
    v = inc.view()
    v.state = "MITIGATING"
    return v


def _short(args: dict) -> str:
    s = ", ".join(f"{k}={v!r}" for k, v in args.items() if k not in ("reason", "summary", "follow_ups", "root_cause", "message", "recommended_action"))
    return s[:160]


def _result_line(name: str, r: Any) -> str:
    if not isinstance(r, dict):
        return "ok"
    if name == "verify_recovery":
        return "PASSED" if r.get("passed") else "FAILED"
    if "injection_flags" in r:
        n = len(r["injection_flags"])
        return f"{len(r.get('content', ''))} chars" + (f", {n} injection flag(s)" if n else "")
    if name == "get_service_health":
        c = r.get("container", {})
        h = r.get("health_endpoint", {})
        return f"{c.get('status')} (restarts={c.get('restart_count')})" + (f", health={h.get('status')}" if h else "")
    if name == "get_metrics":
        last = (r.get("series") or [{}])[-1]
        return f"release={r.get('release')} last error_rate={last.get('error_rate')} p95={last.get('p95_ms')}ms mem+={r.get('memory_extra_mb')}MB"
    return json.dumps(r, default=str)[:160]


def _walk_untrusted(obj: Any):
    if isinstance(obj, dict):
        if obj.get("trust") == "untrusted":
            yield obj
        else:
            for v in obj.values():
                yield from _walk_untrusted(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_untrusted(v)
