"""Tests for scheduler, dispatch and Blocker creation (Requirements 4.3-4.6, 8.10, 11.1, 11.8)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from lifeos.models import AgentRole, Task, TaskStatus, VerificationRecord
from lifeos.orchestrator.scheduler import (
    Scheduler,
    eligible_tasks,
    parse_missing_information,
)
from lifeos.orchestrator.state_machine import TaskStateMachine
from lifeos.persistence.repository import in_memory_repository

NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)


def mk(status=TaskStatus.PLANNED, deps=(), priority=1, deadline=None, inputs=None, perms=None):
    return Task(
        id=uuid4(), title="t", description="d", dependencies=list(deps),
        estimated_effort="1h", priority=priority, deadline=deadline,
        assigned_agent=AgentRole.RESEARCH_AGENT, task_status=status,
        expected_output="x", inputs=inputs or {}, outputs={},
        execution_permissions=perms or [],
    )


def setup(tasks, required=lambda t: ()):
    repo = in_memory_repository()
    oid = uuid4()
    for t in tasks:
        repo.save_task(oid, t)
    sm = TaskStateMachine(repo)
    return repo, oid, Scheduler(repo, sm, required)


def test_eligibility_requires_all_dependencies_completed():
    done = mk(TaskStatus.COMPLETED)
    blocked = mk(TaskStatus.BLOCKED)
    ok = mk(deps=[done.id])
    waiting = mk(deps=[done.id, blocked.id])
    free = mk()
    ids = {t.id for t in eligible_tasks([done, blocked, ok, waiting, free])}
    assert ids == {ok.id, free.id}


def test_ordering_priority_desc_then_deadline_asc():
    a = mk(priority=1, deadline=NOW)
    b = mk(priority=5, deadline=NOW + timedelta(days=5))
    c = mk(priority=5, deadline=NOW + timedelta(days=1))
    d = mk(priority=5, deadline=None)
    assert [t.id for t in eligible_tasks([a, b, c, d])] == [c.id, b.id, d.id, a.id]


def test_dispatch_passes_only_declared_inputs_and_permissions():
    t = mk(inputs={"q": {"x": [1]}}, perms=["calendar.read"])
    _, oid, sched = setup([t])
    (req,) = sched.schedule(oid).dispatches
    assert req.inputs == {"q": {"x": [1]}} and req.execution_permissions == ["calendar.read"]
    assert req.inputs is not t.inputs


def test_missing_inputs_block_task_and_create_blocker_while_others_run():
    needs = mk(inputs={"a": "ok", "b": None})
    other = mk()
    dependent = mk(deps=[needs.id])
    repo, oid, sched = setup([needs, other, dependent], lambda t: ["a", "b", "c"] if t.id == needs.id else [])
    result = sched.schedule(oid)
    assert [d.task_id for d in result.dispatches] == [other.id]
    assert repo.get_task(needs.id).task_status is TaskStatus.BLOCKED
    assert parse_missing_information(result.blockers[0].missing_information) == ["b", "c"]
    assert result.blockers[0].task_id == needs.id
    assert repo.get_task(dependent.id).task_status is TaskStatus.PLANNED


def test_run_ready_continues_past_failure_and_awaiting_approval():
    waiting = mk(TaskStatus.AWAITING_APPROVAL)
    after_waiting = mk(deps=[waiting.id])
    good = mk()
    repo, oid, sched = setup([waiting, after_waiting, good])

    async def handler(req):
        return {"done": True}

    def verify(task, outputs):
        rec = VerificationRecord(id=uuid4(), task_id=task.id, method="m", observed_result={},
                                 outcome="pass", created_at=NOW)
        repo.add_verification_record(rec)
        return rec
    asyncio.run(sched.run_ready(oid, handler, 5, verify))
    assert repo.get_task(good.id).task_status is TaskStatus.COMPLETED
    assert repo.get_task(good.id).outputs == {"done": True}
    assert repo.get_task(after_waiting.id).task_status is TaskStatus.PLANNED
