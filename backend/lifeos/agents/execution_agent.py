"""Execution_Agent: the single code path for Tool calls (Req 7.x, 8.7, 12.1-12.3).

``execute_action`` never changes Task_Status. It returns an ``ExecutionResult``
that the Orchestrator applies (``apply_result`` does so through the
TaskStateMachine). Order of checks: denylist, approval gate, adapter call.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Callable
from uuid import UUID, uuid4

from lifeos.approval import (
    ApprovalManager,
    ApprovalRequest,
    ApprovalStatus,
    is_excluded_action,
)
from lifeos.models import (
    ActionDescription,
    AgentRole,
    AuditRecord,
    Blocker,
    Task,
    TaskError,
    TaskStatus,
)
from lifeos.orchestrator.state_machine import TaskStateMachine
from lifeos.persistence.repository import NotFoundError, Repository
from lifeos.tools import (
    ToolAuthorizationError,
    ToolError,
    ToolRegistry,
    blocker_from_authorization_error,
    call_with_fallback,
)

# Keys that identify the created external object in a Tool response (Req 7.4).
EXTERNAL_ID_KEYS = ("event_id", "draft_id", "id")


class ExecutionOutcome(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"  # Tool error or excluded action -> Task failed
    BLOCKED = "blocked"  # authorization error -> Task blocked + Blocker
    AWAITING_APPROVAL = "awaiting_approval"  # approval missing/pending


@dataclass(frozen=True)
class ExecutionResult:
    outcome: ExecutionOutcome
    audit_record_id: UUID | None = None
    outputs: dict = field(default_factory=dict)  # Tool response + external ids
    external_ids: dict = field(default_factory=dict)
    used_fallback_data: bool = False
    error: TaskError | None = None
    blocker: Blocker | None = None
    approval_request: ApprovalRequest | None = None


class ExecutionAgent:
    def __init__(
        self,
        repo: Repository,
        registry: ToolRegistry,
        approvals: ApprovalManager,
        clock: Callable[[], datetime] | None = None,
    ):
        self._repo = repo
        self._registry = registry
        self._approvals = approvals
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # -- entry point ----------------------------------------------------------

    def execute_action(
        self, task_id: UUID, action: ActionDescription, demo_mode: bool = False
    ) -> ExecutionResult:
        # 1. Static denylist, before risk classification (Req 8.11).
        if is_excluded_action(action):
            return self._failed(
                task_id,
                action,
                "UnexecutableActionError",
                f"{action.tool}.{action.operation} is not executable in the MVP",
                create_audit=True,
            )

        # 2. Approval gate for the exact current parameters (Req 8.7).
        check = self._approvals.check(task_id, action, AgentRole.EXECUTION_AGENT)
        if check.status == ApprovalStatus.UNEXECUTABLE:  # defensive
            return self._failed(
                task_id, action, "UnexecutableActionError",
                f"{action.tool}.{action.operation} is not executable", create_audit=True,
            )
        if not check.executable:
            # Pending (new or existing) or rejected-then-renewed request: no Tool call.
            return ExecutionResult(
                ExecutionOutcome.AWAITING_APPROVAL, approval_request=check.request
            )

        # 3. Audit_Record created for this Action before the call (Req 12.1).
        audit_id = self._open_audit(task_id, action, check.request)

        def record_live_failure(failure: dict) -> None:
            # Persisted before the fallback result is used (Req 7.8).
            self._repo.append_audit_entry(audit_id, live_failure_before_fallback=failure)

        try:
            outcome = call_with_fallback(
                self._registry,
                action.tool,
                action.operation,
                dict(action.parameters),
                demo_mode,
                record_live_failure,
            )
        except ToolAuthorizationError as exc:
            blocker = blocker_from_authorization_error(task_id, exc)
            self._repo.save_blocker(blocker)
            self._repo.append_audit_entry(
                audit_id, result={"status": "blocked", "error": exc.message, "tool": exc.tool}
            )
            return ExecutionResult(
                ExecutionOutcome.BLOCKED,
                audit_record_id=audit_id,
                error=self._error("ToolAuthorizationError", exc.message),
                blocker=blocker,
            )
        except ToolError as exc:
            return self._failed(
                task_id, action, type(exc).__name__, str(exc) or type(exc).__name__,
                audit_id=audit_id,
            )
        except Exception as exc:  # noqa: BLE001 - any adapter error fails the Task
            return self._failed(
                task_id, action, type(exc).__name__, str(exc) or type(exc).__name__,
                audit_id=audit_id,
            )

        external_ids = {k: outcome.result[k] for k in EXTERNAL_ID_KEYS if k in outcome.result}
        self._repo.append_audit_entry(
            audit_id,
            result={"status": "succeeded", "response": outcome.result, "external_ids": external_ids},
            used_fallback_data=outcome.used_fallback_data,
        )
        return ExecutionResult(
            ExecutionOutcome.SUCCEEDED,
            audit_record_id=audit_id,
            outputs=dict(outcome.result),
            external_ids=external_ids,
            used_fallback_data=outcome.used_fallback_data,
        )

    # -- helpers --------------------------------------------------------------

    def _error(self, error_type: str, message: str) -> TaskError:
        return TaskError(
            error_type=error_type,
            error_message=message,
            failing_agent=AgentRole.EXECUTION_AGENT,
            occurred_at=self._clock(),
        )

    def _failed(
        self,
        task_id: UUID,
        action: ActionDescription,
        error_type: str,
        message: str,
        audit_id: UUID | None = None,
        create_audit: bool = False,
    ) -> ExecutionResult:
        if audit_id is None and create_audit:
            audit_id = self._open_audit(task_id, action, None)
        if audit_id is not None:
            self._repo.append_audit_entry(
                audit_id, result={"status": "failed", "error_type": error_type, "error": message}
            )
        return ExecutionResult(
            ExecutionOutcome.FAILED,
            audit_record_id=audit_id,
            error=self._error(error_type, message),
        )

    def _open_audit(
        self, task_id: UUID, action: ActionDescription, approval: ApprovalRequest | None
    ) -> UUID:
        """Reuse the Action's existing Audit_Record (e.g. one holding the approval
        decision) so there is a single record per Action (Req 12.1, 12.2)."""
        for rec in self._repo.list_audit_records(task_id):
            if rec.requested_action == action and not _has_execution_result(rec):
                if approval is not None and rec.approval_request_id not in (None, approval.id):
                    continue
                if approval is not None and rec.approval_request_id is None:
                    self._repo.append_audit_entry(rec.id, approval_request_id=approval.id)
                return rec.id
        audit_id = uuid4()
        self._repo.append_audit_record(
            AuditRecord(
                id=audit_id,
                task_id=task_id,
                requested_action=action,
                responsible_agent=AgentRole.EXECUTION_AGENT,
                approval_request_id=approval.id if approval else None,
                result=None,
                verification_record_id=None,
                created_at=self._clock(),
            )
        )
        return audit_id


def _has_execution_result(rec: AuditRecord) -> bool:
    return bool(rec.result) and "status" in rec.result


def apply_result(
    machine: TaskStateMachine,
    repo: Repository,
    objective_id: UUID,
    task_id: UUID,
    result: ExecutionResult,
) -> Task:
    """Apply an ExecutionResult for an in_progress Task: record outputs (with
    external ids) on success, fail, block, or await approval (Req 7.4-7.6, 8.6)."""
    task = repo.get_task(task_id)
    if task is None:
        raise NotFoundError(f"task {task_id}")
    if result.outcome is ExecutionOutcome.SUCCEEDED:
        outputs = {**task.outputs, **result.outputs, "audit_record_id": str(result.audit_record_id)}
        updated = task.model_copy(update={"outputs": outputs})
        repo.save_task(objective_id, updated)
        return updated
    if result.outcome is ExecutionOutcome.FAILED:
        assert result.error is not None
        return machine.transition(objective_id, task_id, TaskStatus.FAILED, error=result.error)
    if result.outcome is ExecutionOutcome.BLOCKED:
        assert result.blocker is not None
        return machine.transition(
            objective_id, task_id, TaskStatus.BLOCKED, detail=result.blocker.missing_information
        )
    return machine.transition(objective_id, task_id, TaskStatus.AWAITING_APPROVAL)
