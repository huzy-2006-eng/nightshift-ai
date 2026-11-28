"""Scorecard and handover are computed from traces; check the arithmetic on a
synthetic trace written through the real audit writer."""

from nightshift.audit import Audit
from nightshift.insights import handover, scorecard


def _incident(a: Audit, iid: str, human: bool, final: str):
    a.emit(iid, "watcher", "alert", "Alert: errors", {"summary": "errors", "rule": "high_error_rate"})
    a.emit(iid, "agent", "llm_request", "call 1", {"model": "gemini-test"})
    a.emit(iid, "agent", "llm_response", "fix", {"calls": []})
    a.emit(iid, "agent", "tool_call", "set_feature_flag()", {"tool": "set_feature_flag", "args": {"flag": "new_checkout", "value": False, "reason": "r"}})
    a.emit(iid, "policy", "policy_verdict", "ALLOW", {"decision": "allow", "tier": "T1"})
    a.emit(iid, "executor", "tool_result", "ok", {"status": "ok"})
    if human:
        a.emit(iid, "policy", "approval_request", "needs approval", {})
        a.emit(iid, "human", "approval_decision", "approved", {})
    a.emit(iid, "policy", "policy_verdict", "DENY flush_cache", {"decision": "deny"})
    a.emit(iid, "agent", "tool_call", "resolve_incident()", {"tool": "resolve_incident", "args": {"root_cause": "flag", "follow_ups": "fix code"}})
    a.emit(iid, "orchestrator", "state_change", f"-> {final}", {"to": final})


def test_scorecard_counts(tmp_path):
    a = Audit(tmp_path)
    _incident(a, "INC-20261128-000001-aaaa", human=False, final="RESOLVED")
    _incident(a, "INC-20261128-000002-bbbb", human=True, final="RESOLVED")
    _incident(a, "INC-20261128-000003-cccc", human=False, final="ESCALATED")
    sc = scorecard(tmp_path)
    assert sc["incidents"] == 3
    assert sc["resolved_unattended"] == 1
    assert sc["resolved_with_human_approval"] == 1
    assert sc["approvals_requested"] == 1
    assert sc["actions_refused_by_policy"] == 3
    assert 0 < sc["steps_without_human_pct"] < 100


def test_handover_lists_attention_first(tmp_path):
    a = Audit(tmp_path)
    _incident(a, "INC-20261128-000004-dddd", human=False, final="ESCALATED")
    _incident(a, "INC-20261128-000005-eeee", human=False, final="RESOLVED")
    h = handover(tmp_path, since_hours=24)
    md = h["markdown"]
    assert md.index("Needs your attention") < md.index("Fixed")
    assert "INC-20261128-000004-dddd" in h["attention"]
    assert "No model was used" in md
