"""Incident memory: signatures, recall, and what it records."""

import json

from nightshift.memory import Attempt, Memory, Signature, signature_from


def evidence(errors="KeyError: promo", changes=None, release="v1.3"):
    changes = changes if changes is not None else [{"kind": "flag", "author": "release-manager", "detail": {"flag": "new_checkout", "new": True}}]
    return {"logs": {"content": f"Traceback...\n{errors}"}, "recent_changes": {"content": json.dumps(changes)}, "metrics": {"release": release}}


def test_signature_extracts_errors_and_external_changes():
    sig = signature_from({"rule": "high_error_rate"}, evidence())
    assert sig.errors == ["KeyError"] and sig.changes == ["flag:new_checkout"] and sig.release == "v1.3"
    own = signature_from({"rule": "r"}, evidence(changes=[{"kind": "flag", "author": "nightshift:INC-1", "detail": {"flag": "x"}}]))
    assert own.changes == []  # our own changes are not symptoms


def test_recall_returns_what_worked_and_what_did_not(tmp_path):
    m = Memory(tmp_path / "memory.jsonl")
    sig = Signature("high_error_rate", ["MemoryError"], ["release:v1.4"], "v1.4")
    m.record("INC-A", sig, [Attempt("flush_cache", {}, False), Attempt("rollback_release", {"version": "v1.3"}, True)], "leak in v1.4", "gemini")
    hits = m.recall(Signature("high_error_rate", ["MemoryError"], ["release:v1.4"], "v1.4"), exclude="INC-NEW")
    assert hits and hits[0]["worked"] == [{"tool": "rollback_release", "args": {"version": "v1.3"}}]
    assert hits[0]["did_not_work"] == [{"tool": "flush_cache", "args": {}}]


def test_unrelated_incident_is_not_recalled(tmp_path):
    m = Memory(tmp_path / "memory.jsonl")
    m.record("INC-A", Signature("high_error_rate", ["KeyError"], ["flag:new_checkout"], "v1.3"), [Attempt("set_feature_flag", {"flag": "new_checkout", "value": False}, True)], "flag", "gemini")
    assert m.recall(Signature("health_failing", ["ConnectionError"], ["config:cfg-0008"], "v1.3")) == []


def test_nothing_recorded_without_attempts(tmp_path):
    m = Memory(tmp_path / "memory.jsonl")
    assert m.record("INC-A", Signature("r"), [], "", "gemini") is None
    assert not (tmp_path / "memory.jsonl").exists()


def test_incident_without_a_working_fix_is_not_recorded(tmp_path):
    m = Memory(tmp_path / "memory.jsonl")
    assert m.record("INC-A", Signature("r"), [Attempt("flush_cache", {}, False)], "", "gemini") is None
