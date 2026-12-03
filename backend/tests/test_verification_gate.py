"""Tests for the verification gate (Requirements 10.1, 10.2, 10.8, 10.9, 10.11, 12.4)."""
from __future__ import annotations
import asyncio
from datetime import datetime, timezone
from uuid import uuid4
import pytest
from lifeos.agents.verification_agent import VerificationToolError
from lifeos.models import ActionDescription, AgentRole, AuditRecord, Task, TaskStatus, VerificationRecord
from lifeos.orchestrator.state_machine import CompletionNotVerifiedError, TaskStateMachine
from lifeos.persistence.repository import in_memory_repository

NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)


def setup():
    repo = in_memory_repository()
    oid = uuid4()
    task = Task(
        id=uuid4(), title="t", description="d", dependencies=[], estimated_effort="1h",
        priority=1, deadline=None, assigned_agent=AgentRole.EXECUTION_AGENT,
        task_status=TaskStatus.PLANNED, expected_output="x", inputs={}, outputs={},
        execution_permissions=[],
    )
    repo.save_task(oid, task)
    return repo, TaskStateMachine(repo), oid, task


async def work(_t):
    return {"k": 1}


def record(repo, task, outcome):
    rec = VerificationRecord(
        id=uuid4(), task_id=task.id, method="m", observed_result={}, outcome=outcome,
        discrepancy="title differs" if outcome == "fail" else None,
        suggested_alternative="redo" if outcome == "fail" else None, created_at=NOW,
    )
    repo.add_verification_record(rec)
    return rec


def test_pass_completes_and_stores_record_id_and_audit_reference():
    repo, sm, oid, task = setup()
    audit = repo.append_audit_record(AuditRecord(
        id=uuid4(), task_id=task.id,
        requested_action=ActionDescription(tool="google_calendar", operation="create", parameters={}),
        responsible_agent=AgentRole.EXECUTION_AGENT, approval_request_id=None, result=None,
        verification_record_id=None, created_at=NOW,
    )) if hasattr(repo, "append_audit_record") else None
    holder = {}

    def verify(t, outputs):
        holder["rec"] = record(repo, t, "pass")
        return holder["rec"]

    audit_id = audit.id if audit is not None else None
    out = asyncio.run(sm.run(oid, task.id, work, 1, verify, lambda t, o: audit_id))
    assert out.task_status is TaskStatus.COMPLETED
    assert out.verification_record_id == holder["rec"].id
    assert repo.get_task(task.id).verification_record_id == holder["rec"].id
    if audit_id:
        assert repo.get_audit_record(audit_id).verification_record_id == holder["rec"].id


def test_fail_record_fails_task_with_discrepancy():
    repo, sm, oid, task = setup()
    out = asyncio.run(sm.run(oid, task.id, work, 1, lambda t, o: record(repo, t, "fail")))
    assert out.task_status is TaskStatus.FAILED and out.verification_record_id is None
    assert "title differs" in out.error.error_message
    assert out.error.failing_agent is AgentRole.VERIFICATION_AGENT


def test_verification_tool_error_fails_task():
    repo, sm, oid, task = setup()

    def verify(t, o):
        raise VerificationToolError("calendar down", "calendar_event_refetch")

    out = asyncio.run(sm.run(oid, task.id, work, 1, verify))
    assert out.task_status is TaskStatus.FAILED
    assert out.error.error_type == "VerificationToolError" and "calendar down" in out.error.error_message


def test_state_machine_refuses_completed_without_passing_record():
    repo, sm, oid, task = setup()
    sm.transition(oid, task.id, TaskStatus.IN_PROGRESS)
    with pytest.raises(CompletionNotVerifiedError):
        sm.transition(oid, task.id, TaskStatus.COMPLETED)
    with pytest.raises(CompletionNotVerifiedError):
        sm.transition(oid, task.id, TaskStatus.COMPLETED,
                      verification_record_id=record(repo, task, "fail").id)
    assert repo.get_task(task.id).task_status is TaskStatus.IN_PROGRESS
