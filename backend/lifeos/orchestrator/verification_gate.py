"""Verification gate (Requirements 10.1, 10.2, 10.8, 10.9, 10.11, 12.4).

After a Task's Action or generation step finishes, the Orchestrator assigns a
verification step to the Verification_Agent. A Task becomes ``completed`` only
through ``VerificationGate.finalize`` with a persisted ``pass`` record; the state
machine also refuses ``completed`` without one. A ``fail`` record sets the Task
``failed`` with the discrepancy. A ``VerificationToolError`` (the check could
not run, no record written) sets the Task ``failed`` with the verification error.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from uuid import UUID

from lifeos.agents.verification_agent import VerificationToolError, verification_task_error
from lifeos.models import AgentRole, Task, TaskError, TaskStatus, VerificationRecord
from lifeos.persistence.repository import Repository

VERIFICATION_FAILED = "VerificationFailed"
VERIFICATION_MISSING = "VerificationMissing"

VerifyFn = Callable[[Task, dict], VerificationRecord]
AuditIdFn = Callable[[Task, dict], UUID | None]


class VerificationGate:
    def __init__(self, repository: Repository, state_machine) -> None:
        self._repo = repository
        self._sm = state_machine

    def finalize(
        self,
        objective_id: UUID,
        task_id: UUID,
        outputs: dict,
        verify: VerifyFn | None,
        audit_record_id_for: AuditIdFn | None = None,
    ) -> Task:
        """Verify a Task whose work finished (``in_progress``) and move it to
        ``completed`` or ``failed``."""
        task = self._sm._load(task_id).model_copy(update={"outputs": outputs})
        self._repo.save_task(objective_id, task)  # verification reads stored outputs
        if verify is None:
            return self._fail(
                objective_id, task_id, VERIFICATION_MISSING,
                "no verification step was assigned; a Task cannot complete unverified",
            )
        try:
            record = verify(task, outputs)
        except VerificationToolError as exc:  # 10.11
            err = verification_task_error(exc, self._sm._clock())
            return self._sm.transition(objective_id, task_id, TaskStatus.FAILED, error=err)
        self._link_audit(task, outputs, record, audit_record_id_for)
        if record.outcome == "pass" and record.task_id == task_id:
            return self._sm.transition(
                objective_id, task_id, TaskStatus.COMPLETED,
                verification_record_id=record.id,
            )
        message = record.discrepancy or "verification failed"  # 10.8
        if record.suggested_alternative:
            message += f" (suggested: {record.suggested_alternative})"
        return self._fail(objective_id, task_id, VERIFICATION_FAILED, message)

    async def run(
        self,
        objective_id: UUID,
        task_id: UUID,
        work: Callable[[Task], Awaitable[dict]],
        timeout_seconds: float,
        verify: VerifyFn | None,
        audit_record_id_for: AuditIdFn | None = None,
    ) -> Task:
        task = self._sm.transition(objective_id, task_id, TaskStatus.IN_PROGRESS)
        try:
            outputs = await asyncio.wait_for(work(task), timeout_seconds)
        except Exception as exc:  # noqa: BLE001 - every Task error becomes `failed`
            return self._sm.fail_from_exception(objective_id, task_id, exc, task.assigned_agent)
        return self.finalize(objective_id, task_id, outputs, verify, audit_record_id_for)

    def _link_audit(
        self, task: Task, outputs: dict, record: VerificationRecord, fn: AuditIdFn | None
    ) -> None:
        audit_id = fn(task, outputs) if fn else None
        if audit_id is not None:
            self._repo.append_audit_entry(audit_id, verification_record_id=record.id)  # 12.4

    def _fail(self, objective_id: UUID, task_id: UUID, error_type: str, message: str) -> Task:
        error = TaskError(
            error_type=error_type,
            error_message=message,
            failing_agent=AgentRole.VERIFICATION_AGENT,
            occurred_at=self._sm._clock(),
        )
        return self._sm.transition(objective_id, task_id, TaskStatus.FAILED, error=error)
