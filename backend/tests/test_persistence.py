"""Unit tests for the persistence layer using the in-memory store."""

from __future__ import annotations

import re
from importlib import resources
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from hypothesis import find

from lifeos.persistence import (
    AppendOnlyViolation,
    InMemoryRowStore,
    InvalidArtifactTypeError,
    Repository,
    TokenCipher,
    VersionConflictError,
    in_memory_repository,
)
from lifeos.persistence.tables import TABLES
from lifeos.redaction import REDACTION_MARKER
from strategies import (
    artifacts,
    audit_records,
    execution_events,
    plans,
)

def ex(strategy):
    """Deterministic minimal example from a strategy."""
    return find(strategy, lambda _: True)


SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"


def repo() -> Repository:
    return in_memory_repository(TokenCipher(Fernet.generate_key()))


def test_plan_versions_append_only_and_monotonic():
    r = repo()
    p1 = ex(plans()).model_copy(update={"version": 1})
    r.append_plan_version(p1)
    with pytest.raises(VersionConflictError):
        r.append_plan_version(p1)
    p2 = p1.model_copy(update={"version": 2, "objective_statement": "new"})
    r.append_plan_version(p2)
    assert r.get_plan(p1.objective_id).version == 2
    assert r.get_plan(p1.objective_id, 1) == p1
    assert [p.version for p in r.list_plan_versions(p1.objective_id)] == [1, 2]
    with pytest.raises(VersionConflictError):
        r.append_plan_version(p1.model_copy(update={"version": 1}))


def test_artifact_versions_and_queries():
    r = repo()
    a = ex(artifacts()).model_copy(update={"version": 1, "type": "checklist"})
    r.save_artifact(a)
    r.save_artifact(a.model_copy(update={"version": 2}))
    with pytest.raises(VersionConflictError):
        r.save_artifact(a)
    other = a.model_copy(update={"id": uuid4(), "type": "agenda"})
    r.save_artifact(other)
    assert r.get_artifact(a.id).version == 2
    assert r.get_artifact(a.id, 1).version == 1
    assert r.count_artifacts(a.objective_id) == 2
    assert [x.id for x in r.list_artifacts(a.objective_id, "agenda")] == [other.id]
    assert r.count_artifacts(uuid4()) == 0


def test_artifact_type_validated_on_save():
    r = repo()
    good = ex(artifacts())
    bad = good.model_construct(**{**good.__dict__, "type": "nope"})
    with pytest.raises(InvalidArtifactTypeError):
        r.save_artifact(bad)


def test_artifact_content_redacted():
    r = repo()
    a = ex(artifacts()).model_copy(update={"content": f"key {SECRET}", "version": 1})
    stored = r.save_artifact(a)
    assert SECRET not in stored.content and REDACTION_MARKER in stored.content
    assert SECRET not in r.get_artifact(a.id).content


def test_events_redacted_and_resumable():
    r = repo()
    base = ex(execution_events())
    evs = [
        base.model_copy(update={"id": uuid4(), "description": f"e{i} {SECRET}"})
        for i in range(3)
    ]
    for e in evs:
        r.append_event(e)
    got = r.list_events(base.objective_id)
    assert [e.id for e in got] == [e.id for e in evs]
    assert all(SECRET not in e.description for e in got)
    assert [e.id for e in r.list_events(base.objective_id, evs[0].id)] == [evs[1].id, evs[2].id]


def test_audit_lifecycle_merges_without_duplicates_or_mutation():
    r = repo()
    rec = ex(audit_records()).model_copy(
        update={
            "approval_request_id": None,
            "result": None,
            "verification_record_id": None,
            "used_fallback_data": False,
            "live_failure_before_fallback": None,
        }
    )
    r.append_audit_record(rec)
    assert r.list_audit_records(rec.task_id)[0].result is None
    approval, ver = uuid4(), uuid4()
    r.append_audit_entry(rec.id, approval_request_id=approval)
    r.append_audit_entry(rec.id, result={"event_id": "x", "token": SECRET})
    r.append_audit_entry(rec.id, verification_record_id=ver)
    merged = r.list_audit_records(rec.task_id)
    assert len(merged) == 1
    m = merged[0]
    assert (m.approval_request_id, m.verification_record_id) == (approval, ver)
    assert m.result == {"event_id": "x", "token": REDACTION_MARKER}
    assert m.requested_action == rec.requested_action
    with pytest.raises(VersionConflictError):
        r.append_audit_record(rec)


def test_audit_rejects_non_lifecycle_fields_and_has_no_mutators():
    r = repo()
    rec = ex(audit_records())
    r.append_audit_record(rec)
    with pytest.raises(Exception):
        r.append_audit_entry(rec.id, task_id=uuid4())
    for name in dir(r):
        if "audit" in name or "event" in name or "plan" in name:
            assert not re.match(r"(update|delete|remove|set|replace)", name)
    store = InMemoryRowStore()
    assert not hasattr(store, "delete")
    for t in ("audit_records", "audit_record_entries", "execution_events", "plan_versions", "artifact_versions"):
        with pytest.raises(AppendOnlyViolation):
            store.upsert(t, {})


def test_oauth_tokens_encrypted_in_separate_table():
    store = InMemoryRowStore()
    r = Repository(store, TokenCipher(Fernet.generate_key()))
    r.save_oauth_token("google", {"refresh_token": "abc"})
    assert r.get_oauth_token("google") == {"refresh_token": "abc"}
    row = store.get("oauth_tokens", ("default", "google"))
    assert "abc" not in row["ciphertext"]
    assert "payload" not in row
    assert r.get_oauth_token("other") is None


def test_schema_sql_matches_table_catalogue():
    sql = resources.files("lifeos.persistence").joinpath("schema.sql").read_text()
    for spec in TABLES.values():
        m = re.search(rf"CREATE TABLE IF NOT EXISTS {spec.name} \((.*?)\n\);", sql, re.S)
        assert m, spec.name
        for col in spec.columns:
            assert re.search(rf"^\s*{col}\s", m.group(1), re.M), (spec.name, col)
        if spec.has_payload:
            assert "jsonb" in m.group(1)
        if spec.append_only:
            assert f"'{spec.name}'" in sql  # trigger list
            assert re.search(rf"{spec.name}[,\s]", sql.split("GRANT SELECT, INSERT ON")[1].split("TO lifeos_app")[0])
    mutable_grant = sql.split("GRANT SELECT, INSERT, UPDATE ON")[1].split("TO lifeos_app")[0]
    for spec in TABLES.values():
        assert (spec.name in mutable_grant) != spec.append_only
