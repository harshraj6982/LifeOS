"""Scheduler, dispatch and Blocker creation (Requirements 4.3-4.6, 8.10, 11.1, 11.2, 11.8).

Eligibility and ordering are pure functions over a Task list. ``Scheduler``
applies them to persisted Tasks: Tasks missing required inputs are set
``blocked`` with a Blocker, and every other eligible Task is dispatched with
exactly its declared inputs and execution permissions. A Task that is
``blocked`` or ``awaiting_approval`` only affects its own dependents, so
unrelated Tasks keep being scheduled.
"""
from __future__ import annotations

import copy
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID, uuid4

from lifeos.models import AgentRole, Blocker, Task, TaskStatus, VerificationRecord
from lifeos.orchestrator.state_machine import TaskStateMachine
from lifeos.persistence.repository import Repository

MISSING_SEPARATOR = ", "

# Given a Task, the names of inputs it requires before it can run.
RequiredInputs = Callable[[Task], Sequence[str]]


def is_eligible(task: Task, tasks_by_id: Mapping[UUID, Task]) -> bool:
    """A Task is eligible iff every Dependency exists and is ``completed``
    (Req 4.3, 4.4). The status of unrelated Tasks has no influence (Req 8.10, 11.8)."""
    return all(
        dep in tasks_by_id and tasks_by_id[dep].task_status is TaskStatus.COMPLETED
        for dep in task.dependencies
    )


def _order_key(task: Task) -> tuple:
    # Priority descending, then earliest deadline first; no deadline sorts last.
    # Remaining ties fall back to the id so the order is deterministic.
    if task.deadline is None:
        deadline_key = (1, 0.0)
    else:
        deadline = task.deadline
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        deadline_key = (0, deadline.timestamp())
    return (-task.priority, deadline_key, str(task.id))


def order_tasks(tasks: Iterable[Task]) -> list[Task]:
    """Order by descending priority, ties by earliest deadline (Req 4.6)."""
    return sorted(tasks, key=_order_key)


def eligible_tasks(tasks: Sequence[Task]) -> list[Task]:
    """Planned Tasks whose Dependencies are all completed, in scheduling order."""
    by_id = {t.id: t for t in tasks}
    ready = [t for t in tasks if t.task_status is TaskStatus.PLANNED and is_eligible(t, by_id)]
    return order_tasks(ready)


def missing_required_inputs(task: Task, required: Sequence[str]) -> list[str]:
    """Required input names absent from the Task's inputs or set to ``None``/blank,
    in the order they were required, without duplicates (Req 11.1)."""
    missing: list[str] = []
    for name in required:
        value = task.inputs.get(name)
        blank = value is None or (isinstance(value, str) and not value.strip())
        if blank and name not in missing:
            missing.append(name)
    return missing


def format_missing_information(fields: Sequence[str]) -> str:
    return MISSING_SEPARATOR.join(fields)


def parse_missing_information(text: str) -> list[str]:
    return [p for p in text.split(MISSING_SEPARATOR) if p]


@dataclass(frozen=True)
class DispatchRequest:
    """What an agent receives: exactly the Task's declared inputs and permissions (Req 4.5)."""

    task_id: UUID
    assigned_agent: AgentRole
    inputs: dict
    execution_permissions: list[str]


def build_dispatch(task: Task) -> DispatchRequest:
    return DispatchRequest(
        task_id=task.id,
        assigned_agent=task.assigned_agent,
        inputs=copy.deepcopy(task.inputs),
        execution_permissions=list(task.execution_permissions),
    )


@dataclass
class ScheduleResult:
    dispatches: list[DispatchRequest] = field(default_factory=list)
    blockers: list[Blocker] = field(default_factory=list)


def _no_required_inputs(_: Task) -> Sequence[str]:
    return ()


class Scheduler:
    def __init__(
        self,
        repository: Repository,
        state_machine: TaskStateMachine,
        required_inputs: RequiredInputs = _no_required_inputs,
        clock: Callable[[], datetime] | None = None,
    ):
        self._repo = repository
        self._sm = state_machine
        self._required = required_inputs
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def block_for_missing_inputs(
        self, objective_id: UUID, task: Task, missing: Sequence[str]
    ) -> Blocker:
        """Set the Task ``blocked`` and persist a Blocker naming the gap (Req 11.1, 11.2)."""
        blocker = Blocker(
            id=uuid4(),
            task_id=task.id,
            missing_information=format_missing_information(missing),
            created_at=self._clock(),
        )
        # Blocker first so the Task is never blocked without a recorded reason.
        self._repo.save_blocker(blocker)
        self._sm.transition(
            objective_id,
            task.id,
            TaskStatus.BLOCKED,
            detail=f"Missing required input: {blocker.missing_information}",
        )
        return blocker

    def schedule(self, objective_id: UUID) -> ScheduleResult:
        """Block eligible Tasks with missing inputs and return dispatch requests,
        in scheduling order, for the rest. Other Tasks are unaffected."""
        result = ScheduleResult()
        for task in eligible_tasks(self._repo.list_tasks(objective_id)):
            missing = missing_required_inputs(task, self._required(task))
            if missing:
                result.blockers.append(self.block_for_missing_inputs(objective_id, task, missing))
            else:
                result.dispatches.append(build_dispatch(task))
        return result

    async def run_ready(
        self,
        objective_id: UUID,
        handler: Callable[[DispatchRequest], Awaitable[dict]],
        timeout_seconds: float,
        verify: Callable[[Task, dict], VerificationRecord] | None = None,
        audit_record_id_for: Callable[[Task, dict], UUID | None] | None = None,
    ) -> ScheduleResult:
        """Run every currently eligible Task one at a time. Each Task's new state is
        persisted and announced before the next starts (Req 4.7). A Task that ends
        blocked, awaiting approval or failed does not stop unrelated Tasks."""
        result = self.schedule(objective_id)
        for request in result.dispatches:
            async def work(_task: Task, request: DispatchRequest = request) -> dict:
                return await handler(request)

            await self._sm.run(
                objective_id, request.task_id, work, timeout_seconds, verify, audit_record_id_for
            )
        return result
