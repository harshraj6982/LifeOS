"""Task state machine and failure capture (Requirements 4.1, 4.2, 4.7-4.10).

``TaskStateMachine.transition`` is the only code path that changes a Task's
``task_status``. Each transition is validated against ALLOWED_TRANSITIONS,
persisted, and then announced with an Execution_Event, all synchronously, so
the new state is durable and visible before the caller can start another Task.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from uuid import UUID, uuid4

from lifeos.models import (
    ALLOWED_TRANSITIONS,
    AgentRole,
    ExecutionEvent,
    Task,
    TaskError,
    TaskStatus,
    VerificationRecord,
)
from lifeos.persistence.repository import NotFoundError, Repository

ORCHESTRATOR_SOURCE = "orchestrator"
TIMEOUT_ERROR_TYPE = "TimeoutError"


class CompletionNotVerifiedError(Exception):
    """A Task cannot be ``completed`` without a passing Verification_Record (Req 10.2)."""

    def __init__(self, task_id: UUID, reason: str):
        super().__init__(f"task {task_id}: cannot complete: {reason}")
        self.task_id = task_id


class InvalidTransitionError(Exception):
    def __init__(self, task_id: UUID, current: TaskStatus, requested: TaskStatus):
        super().__init__(
            f"task {task_id}: transition {current.value} -> {requested.value} is not allowed"
        )
        self.task_id = task_id
        self.current = current
        self.requested = requested


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _flat(error: TaskError) -> TaskError:
    return error.model_copy(update={"history": []})


class TaskStateMachine:
    def __init__(
        self,
        repository: Repository,
        clock: Callable[[], datetime] = _utcnow,
    ):
        self._repo = repository
        self._clock = clock

    def _load(self, task_id: UUID) -> Task:
        task = self._repo.get_task(task_id)
        if task is None:
            raise NotFoundError(f"task {task_id}")
        return task

    def transition(
        self,
        objective_id: UUID,
        task_id: UUID,
        new_status: TaskStatus,
        *,
        error: TaskError | None = None,
        detail: str | None = None,
        verification_record_id: UUID | None = None,
    ) -> Task:
        """Move a Task to ``new_status``, persist it and emit an Execution_Event.

        Raises InvalidTransitionError (leaving state untouched) if the move is
        not in ALLOWED_TRANSITIONS. ``error`` is required exactly when moving
        to ``failed`` (Req 4.9).
        """
        task = self._load(task_id)
        current = task.task_status
        if new_status not in ALLOWED_TRANSITIONS[current]:
            raise InvalidTransitionError(task_id, current, new_status)
        if (new_status is TaskStatus.FAILED) != (error is not None):
            raise ValueError("a TaskError is required if and only if moving to failed")

        updates: dict = {"task_status": new_status}
        if new_status is TaskStatus.COMPLETED:
            if verification_record_id is None:
                raise CompletionNotVerifiedError(task_id, "no Verification_Record given")
            record = self._repo.get_verification_record(verification_record_id)
            if record is None or record.task_id != task_id or record.outcome != "pass":
                raise CompletionNotVerifiedError(
                    task_id, "no passing Verification_Record exists for the Task"
                )
            updates["verification_record_id"] = verification_record_id
        description = f"Task '{task.title}' changed status: {current.value} -> {new_status.value}"
        if new_status is TaskStatus.FAILED:
            assert error is not None
            prior = task.error
            history = list(error.history)
            if prior is not None:
                # Keep every earlier failure, oldest first (Req 4.10).
                history = [*prior.history, _flat(prior), *history]
            updates["error"] = error.model_copy(update={"history": history})
            description += f" ({error.error_type}: {error.error_message})"
        # On reset to planned the last error (and its history) stays on the
        # Task; it is folded into history if the Task fails again (Req 4.10).
        if detail:
            description += f". {detail}"

        updated = task.model_copy(update=updates)
        self._repo.save_task(objective_id, updated)
        self._repo.append_event(
            ExecutionEvent(
                id=uuid4(),
                objective_id=objective_id,
                task_id=task_id,
                source=ORCHESTRATOR_SOURCE,
                description=description,
                occurred_at=self._clock(),
            )
        )
        return updated

    def fail(
        self,
        objective_id: UUID,
        task_id: UUID,
        *,
        error_type: str,
        error_message: str,
        failing_agent: AgentRole,
    ) -> Task:
        """Set a Task to ``failed`` and store the error (Req 4.8, 4.9)."""
        error = TaskError(
            error_type=error_type,
            error_message=error_message,
            failing_agent=failing_agent,
            occurred_at=self._clock(),
        )
        return self.transition(objective_id, task_id, TaskStatus.FAILED, error=error)

    def fail_from_exception(
        self, objective_id: UUID, task_id: UUID, exc: BaseException, failing_agent: AgentRole
    ) -> Task:
        is_timeout = isinstance(exc, (asyncio.TimeoutError, TimeoutError))
        return self.fail(
            objective_id,
            task_id,
            error_type=TIMEOUT_ERROR_TYPE if is_timeout else type(exc).__name__,
            error_message=str(exc) or ("timed out" if is_timeout else type(exc).__name__),
            failing_agent=failing_agent,
        )

    def reset(self, objective_id: UUID, task_id: UUID) -> Task:
        """Return a failed or blocked Task to ``planned``, keeping error history."""
        return self.transition(objective_id, task_id, TaskStatus.PLANNED)

    async def run(
        self,
        objective_id: UUID,
        task_id: UUID,
        work: Callable[[Task], Awaitable[dict]],
        timeout_seconds: float,
        verify: Callable[[Task, dict], VerificationRecord] | None = None,
        audit_record_id_for: Callable[[Task, dict], UUID | None] | None = None,
    ) -> Task:
        """Run ``work`` for a planned Task: in_progress, then verification through
        the verification gate, then completed (pass) or failed (Req 4.8, 10.1).
        Without ``verify`` the Task cannot complete and is set ``failed``."""
        from lifeos.orchestrator.verification_gate import VerificationGate

        return await VerificationGate(self._repo, self).run(
            objective_id, task_id, work, timeout_seconds, verify, audit_record_id_for
        )
