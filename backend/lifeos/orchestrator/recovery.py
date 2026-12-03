"""Restart rehydration and resume (Requirements 4.11, 19.2).

On startup the Orchestrator reloads every in-flight Objective from the
database. Only Tasks in the Objective's current Plan_Version are considered:
the Tasks table keeps rows for Tasks removed by replanning, so they must be
filtered out (``current_plan_tasks``). Tasks left ``in_progress`` by a crash
are moved back to ``planned`` through ALLOWED_TRANSITIONS (in_progress ->
failed -> planned), keeping the interruption in the Task's error history.
An Action is re-issued only if its Audit_Records hold no executed result
(``should_reissue``).
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID

from lifeos.models import (
    ActionDescription,
    AgentRole,
    Objective,
    Task,
    TaskStatus,
)
from lifeos.orchestrator.state_machine import TaskStateMachine
from lifeos.persistence.repository import Repository

INTERRUPTED_ERROR_TYPE = "InterruptedByRestart"
INTERRUPTED_MESSAGE = "Task was in_progress when the backend stopped; resetting to planned"
APPROVAL_KEY = "approval"


# -- Pure helpers -------------------------------------------------------------
def has_executed_result(result: dict | None) -> bool:
    """True if a merged Audit_Record ``result`` records an executed Action.
    An approval decision (``{"approval": ...}``) alone is not an executed result."""
    if not result:
        return False
    return any(key != APPROVAL_KEY for key in result)


def should_reissue(action: ActionDescription, audit_records: Sequence) -> bool:
    """Re-issue ``action`` only if no Audit_Record for it has an executed result."""
    return not any(
        rec.requested_action == action and has_executed_result(rec.result)
        for rec in audit_records
    )


def filter_current_plan_tasks(stored: Sequence[Task], plan_tasks: Sequence[Task]) -> list[Task]:
    """Stored Task state for exactly the Tasks of the current Plan_Version, in
    plan order. Plan Tasks with no stored row fall back to their plan copy;
    stored Tasks absent from the plan (removed by replanning) are dropped."""
    by_id = {t.id: t for t in stored}
    return [by_id.get(t.id, t) for t in plan_tasks]


def is_in_flight(tasks: Sequence[Task]) -> bool:
    """An Objective is in flight while its current plan has an unfinished Task."""
    return any(t.task_status is not TaskStatus.COMPLETED for t in tasks)


# -- Repository-backed operations --------------------------------------------
def current_plan_tasks(repo: Repository, objective: Objective) -> list[Task]:
    """Tasks of the Objective's current Plan_Version with their persisted state."""
    plan = repo.get_plan(objective.id, objective.current_plan_version)
    if plan is None:
        return []
    return filter_current_plan_tasks(repo.list_tasks(objective.id), plan.tasks)


@dataclass
class RehydratedObjective:
    objective: Objective
    tasks: list[Task]
    reset_task_ids: list[UUID] = field(default_factory=list)


class RecoveryService:
    def __init__(
        self,
        repository: Repository,
        state_machine: TaskStateMachine | None = None,
        clock=lambda: datetime.now(timezone.utc),
    ):
        self._repo = repository
        self._sm = state_machine or TaskStateMachine(repository, clock)
        self._clock = clock

    def reset_interrupted_task(self, objective_id: UUID, task_id: UUID) -> Task:
        """in_progress -> failed (interrupted) -> planned, via allowed transitions."""
        self._sm.fail(
            objective_id,
            task_id,
            error_type=INTERRUPTED_ERROR_TYPE,
            error_message=INTERRUPTED_MESSAGE,
            failing_agent=self._agent_of(task_id),
        )
        return self._sm.reset(objective_id, task_id)

    def _agent_of(self, task_id: UUID) -> AgentRole:
        task = self._repo.get_task(task_id)
        return task.assigned_agent if task else AgentRole.EXECUTION_AGENT

    def rehydrate(self) -> list[RehydratedObjective]:
        """Load every in-flight Objective with its current-plan Tasks, resetting
        Tasks left ``in_progress``. Objectives without a plan, or whose Tasks
        are all completed, are not in flight."""
        result: list[RehydratedObjective] = []
        for objective in self._repo.list_objectives():
            tasks = current_plan_tasks(self._repo, objective)
            if not is_in_flight(tasks):
                continue
            reset_ids: list[UUID] = []
            for task in tasks:
                if task.task_status is TaskStatus.IN_PROGRESS:
                    self.reset_interrupted_task(objective.id, task.id)
                    reset_ids.append(task.id)
            if reset_ids:
                tasks = current_plan_tasks(self._repo, objective)
            result.append(RehydratedObjective(objective, tasks, reset_ids))
        return result

    def should_reissue_action(self, task_id: UUID, action: ActionDescription) -> bool:
        return should_reissue(action, self._repo.list_audit_records(task_id))
