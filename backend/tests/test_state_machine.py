"""Tests for the Task state machine (Requirements 4.1, 4.2, 4.7-4.10)."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from lifeos.models import ALLOWED_TRANSITIONS, AgentRole, Task, TaskStatus
from lifeos.orchestrator.state_machine import InvalidTransitionError, TaskStateMachine
from lifeos.persistence.repository import in_memory_repository


def _setup(status: TaskStatus = TaskStatus.PLANNED, task: Task | None = None):
    repo = in_memory_repository()
    oid = uuid4()
    base = task or Task(
        id=uuid4(), title="t", description="d", dependencies=[], estimated_effort="1h",
        priority=1, deadline=None, assigned_agent=AgentRole.RESEARCH_AGENT,
        task_status=status, expected_output="x", inputs={}, outputs={},
        execution_permissions=[],
    )
    base = base.model_copy(update={"task_status": status, "error": None})
    repo.save_task(oid, base)
    return repo, TaskStateMachine(repo), oid, base


@settings(max_examples=50, deadline=None)
@given(st.sampled_from(TaskStatus), st.sampled_from(TaskStatus))
def test_only_allowed_transitions_succeed(src, dst):
    repo, sm, oid, task = _setup(src)
    error = None
    if dst is TaskStatus.FAILED:
        from datetime import datetime, timezone
        from lifeos.models import TaskError
        error = TaskError(error_type="E", error_message="m",
                          failing_agent=AgentRole.RESEARCH_AGENT,
                          occurred_at=datetime.now(timezone.utc))
    kwargs = {}
    if dst is TaskStatus.COMPLETED:
        from datetime import datetime, timezone
        from lifeos.models import VerificationRecord
        rec = VerificationRecord(id=uuid4(), task_id=task.id, method="m", observed_result={},
                                 outcome="pass", created_at=datetime.now(timezone.utc))
        repo.add_verification_record(rec)
        kwargs["verification_record_id"] = rec.id
    events_before = len(repo.list_events(oid))
    if dst in ALLOWED_TRANSITIONS[src]:
        updated = sm.transition(oid, task.id, dst, error=error, **kwargs)
        assert updated.task_status is dst
        assert repo.get_task(task.id).task_status is dst
        events = repo.list_events(oid)
        assert len(events) == events_before + 1
        assert events[-1].task_id == task.id
    else:
        with pytest.raises(InvalidTransitionError):
            sm.transition(oid, task.id, dst, error=error, **kwargs)
        assert repo.get_task(task.id).task_status is src
        assert len(repo.list_events(oid)) == events_before


def test_fail_stores_error_fields():
    repo, sm, oid, task = _setup()
    sm.transition(oid, task.id, TaskStatus.IN_PROGRESS)
    failed = sm.fail(oid, task.id, error_type="ToolError", error_message="boom",
                     failing_agent=AgentRole.EXECUTION_AGENT)
    stored = repo.get_task(task.id)
    assert stored.task_status is TaskStatus.FAILED
    assert stored.error.error_type == "ToolError"
    assert stored.error.error_message == "boom"
    assert stored.error.failing_agent is AgentRole.EXECUTION_AGENT
    assert stored.error.occurred_at == failed.error.occurred_at


def test_errors_retained_in_history_across_retries():
    repo, sm, oid, task = _setup()
    for i in range(3):
        sm.transition(oid, task.id, TaskStatus.IN_PROGRESS)
        sm.fail(oid, task.id, error_type=f"E{i}", error_message="m",
                failing_agent=AgentRole.RESEARCH_AGENT)
        reset = sm.reset(oid, task.id)
        assert reset.task_status is TaskStatus.PLANNED
        assert reset.error.error_type == f"E{i}"
    sm.transition(oid, task.id, TaskStatus.IN_PROGRESS)
    final = sm.fail(oid, task.id, error_type="E3", error_message="m",
                    failing_agent=AgentRole.RESEARCH_AGENT)
    assert [e.error_type for e in final.error.history] == ["E0", "E1", "E2"]


def test_run_timeout_and_exception_fail_task():
    async def slow(_t):
        await asyncio.sleep(1)
        return {}

    async def bad(_t):
        raise ValueError("nope")

    async def good(_t):
        return {"k": 1}

    repo, sm, oid, task = _setup()
    out = asyncio.run(sm.run(oid, task.id, slow, 0.01))
    assert out.task_status is TaskStatus.FAILED and out.error.error_type == "TimeoutError"

    repo, sm, oid, task = _setup()
    out = asyncio.run(sm.run(oid, task.id, bad, 1))
    assert out.error.error_type == "ValueError" and out.error.error_message == "nope"

    repo, sm, oid, task = _setup()
    out = asyncio.run(sm.run(oid, task.id, good, 1))  # no verification step assigned
    assert out.task_status is TaskStatus.FAILED and out.error.error_type == "VerificationMissing"
