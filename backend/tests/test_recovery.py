"""Tests for restart rehydration and resume (Requirements 4.11, 19.2)."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from hypothesis import given, settings
from hypothesis import strategies as st

from lifeos.models import (
    ActionDescription, AgentRole, AuditRecord, Objective, Plan, Task, TaskStatus,
)
from lifeos.orchestrator.recovery import (
    RecoveryService, has_executed_result, should_reissue,
)
from lifeos.persistence.repository import in_memory_repository

NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)
ACTION = ActionDescription(tool="gmail_drafts", operation="create_draft", parameters={"a": 1})


def _task(status=TaskStatus.PLANNED) -> Task:
    return Task(
        id=uuid4(), title="t", description="d", dependencies=[], estimated_effort="1h",
        priority=1, deadline=None, assigned_agent=AgentRole.EXECUTION_AGENT,
        task_status=status, expected_output="x", inputs={}, outputs={}, execution_permissions=[],
    )


def _audit(result) -> AuditRecord:
    return AuditRecord(
        id=uuid4(), task_id=uuid4(), requested_action=ACTION,
        responsible_agent=AgentRole.EXECUTION_AGENT, approval_request_id=None,
        result=result, verification_record_id=None, created_at=NOW,
    )


def test_should_reissue_decisions():
    assert should_reissue(ACTION, [])
    assert should_reissue(ACTION, [_audit(None)])
    assert should_reissue(ACTION, [_audit({"approval": {"decision": "approved"}})])
    assert not should_reissue(ACTION, [_audit({"status": "succeeded"})])
    other = ActionDescription(tool="web_search", operation="q", parameters={})
    assert should_reissue(other, [_audit({"status": "succeeded"})])


@settings(max_examples=50, deadline=None)
@given(st.one_of(st.none(), st.dictionaries(st.sampled_from(["approval", "status", "error"]), st.just(1))))
def test_executed_result_ignores_approval_only(result):
    expected = bool(result) and set(result) != {"approval"}
    assert has_executed_result(result) == expected


def test_rehydrate_resets_in_progress_and_ignores_removed_tasks():
    repo = in_memory_repository()
    oid = uuid4()
    kept, removed, done = _task(TaskStatus.IN_PROGRESS), _task(), _task(TaskStatus.COMPLETED)
    objective = Objective(id=oid, text="o", created_at=NOW, structured_intent=None,
                          current_plan_version=2)
    repo.save_objective(objective)
    repo.append_plan_version(Plan(objective_id=oid, version=1, objective_statement="s",
                                  tasks=[kept, removed, done], created_at=NOW))
    repo.append_plan_version(Plan(objective_id=oid, version=2, objective_statement="s",
                                  tasks=[kept, done], created_at=NOW))
    for t in (kept, removed, done):
        repo.save_task(oid, t)

    # An Objective whose tasks are all completed is not in flight.
    oid2 = uuid4()
    repo.save_objective(objective.model_copy(update={"id": oid2, "current_plan_version": 1}))
    repo.append_plan_version(Plan(objective_id=oid2, version=1, objective_statement="s",
                                  tasks=[done], created_at=NOW))

    result = RecoveryService(repo).rehydrate()
    assert [r.objective.id for r in result] == [oid]
    r = result[0]
    assert {t.id for t in r.tasks} == {kept.id, done.id}
    assert r.reset_task_ids == [kept.id]
    reset = repo.get_task(kept.id)
    assert reset.task_status is TaskStatus.PLANNED
    assert reset.error is not None and reset.error.error_type == "InterruptedByRestart"
    assert repo.get_task(removed.id).task_status is TaskStatus.PLANNED
