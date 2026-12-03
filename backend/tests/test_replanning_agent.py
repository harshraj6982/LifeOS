"""Tests for Replanning_Agent and Blocker resolution (Requirements 8.9, 11.3-11.7, 11.9)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import uuid4

from lifeos.agents.replanning_agent import ReplanningAgent, resolve_blocker
from lifeos.models import AgentRole, Plan, Task, TaskStatus
from lifeos.orchestrator.scheduler import Scheduler
from lifeos.orchestrator.state_machine import TaskStateMachine
from lifeos.persistence.repository import in_memory_repository

NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)


def mk(title, status=TaskStatus.PLANNED, deps=(), **kw):
    return Task(
        id=uuid4(), title=title, description="d", dependencies=list(deps),
        estimated_effort="1h", priority=1, deadline=None,
        assigned_agent=AgentRole.RESEARCH_AGENT, task_status=status,
        expected_output="x", inputs={}, outputs=kw.get("outputs", {}), execution_permissions=[],
        verification_record_id=kw.get("vr"),
    )


class FakeLLM:
    def __init__(self, outputs):
        self.outputs = list(outputs)

    def complete(self, prompt):
        return self.outputs.pop(0)


def draft(tasks):
    return json.dumps({"tasks": [json.loads(t.model_dump_json()) for t in tasks]})


def setup(tasks):
    repo = in_memory_repository()
    oid = uuid4()
    plan = Plan(objective_id=oid, version=1, objective_statement="g", tasks=tasks, created_at=NOW)
    repo.append_plan_version(plan)
    for t in tasks:
        repo.save_task(oid, t)
    return repo, oid


def scenario():
    done = mk("done", TaskStatus.COMPLETED, outputs={"k": 1}, vr=uuid4())
    blocked = mk("blocked", TaskStatus.BLOCKED, deps=[done.id])
    dep = mk("dep", deps=[blocked.id])
    other = mk("other")
    return done, blocked, dep, other


def test_replan_adopts_new_version_and_protects_other_tasks():
    done, blocked, dep, other = scenario()
    repo, oid = setup([done, blocked, dep, other])
    # LLM tampers with protected tasks, modifies the dependent and adds a new task.
    tampered_done = done.model_copy(update={"outputs": {}, "verification_record_id": None})
    tampered_other = other.model_copy(update={"title": "changed"})
    new_dep = dep.model_copy(update={"title": "dep v2"})
    added = mk("added", deps=[dep.id])
    llm = FakeLLM([draft([tampered_done, blocked, tampered_other, new_dep, added])])
    result = ReplanningAgent(llm, repo).replan(oid, blocked.id, "missing links")
    assert result.adopted and result.plan.version == 2
    by_id = {t.id: t for t in result.plan.tasks}
    assert by_id[done.id] == done and by_id[other.id] == other and by_id[blocked.id] == blocked
    assert by_id[dep.id].title == "dep v2"
    assert result.summary.added == ["added"] and result.summary.modified == ["dep v2"]
    assert repo.get_plan(oid).version == 2 and repo.get_task(added.id) is not None


def test_replan_removes_dependent():
    done, blocked, dep, other = scenario()
    repo, oid = setup([done, blocked, dep, other])
    result = ReplanningAgent(FakeLLM([draft([done, blocked, other])]), repo).replan(oid, blocked.id)
    assert result.adopted and result.summary.removed == ["dep"]


def test_invalid_replan_keeps_current_version_and_surfaces_reason():
    done, blocked, dep, other = scenario()
    repo, oid = setup([done, blocked, dep, other])
    cyc = dep.model_copy(update={"dependencies": [dep.id]})
    llm = FakeLLM([draft([cyc])] * 3)
    result = ReplanningAgent(llm, repo).replan(oid, blocked.id)
    assert not result.adopted and "depends on itself" in result.failure_reason
    assert repo.get_plan(oid).version == 1 and result.current_plan.version == 1


def test_replan_rejects_non_triggering_task():
    done, blocked, dep, other = scenario()
    repo, oid = setup([done, blocked, dep, other])
    result = ReplanningAgent(FakeLLM([]), repo).replan(oid, other.id)
    assert not result.adopted and repo.get_plan(oid).version == 1


def test_blocker_resumes_only_when_all_missing_info_supplied():
    t = mk("review")
    repo, oid = setup([t])
    sm = TaskStateMachine(repo)
    sched = Scheduler(repo, sm)
    sched.block_for_missing_inputs(oid, t, ["github_url", "site_url"])

    partial = resolve_blocker(repo, sm, oid, t.id, {"github_url": "https://g", "site_url": " "})
    assert not partial.resumed and partial.still_missing == ["site_url"]
    assert repo.get_task(t.id).task_status is TaskStatus.BLOCKED
    assert repo.list_blockers(t.id, unresolved_only=True)

    full = resolve_blocker(repo, sm, oid, t.id, {"github_url": "https://g", "site_url": "https://s"})
    assert full.resumed
    stored = repo.get_task(t.id)
    assert stored.task_status is TaskStatus.PLANNED
    assert stored.inputs == {"github_url": "https://g", "site_url": "https://s"}
    assert not repo.list_blockers(t.id, unresolved_only=True)
