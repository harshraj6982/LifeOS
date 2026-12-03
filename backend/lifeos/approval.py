"""Approval_Manager: risk classification and approval workflow (Req 8.x, 9.3, 9.4, 9.7).

The Approval_Manager never changes Task_Status itself (the Orchestrator owns
that). A rejection is reported through ``DecisionResult`` and an optional
``on_rejection`` callback, carrying the TaskError the Orchestrator should apply
and a flag requesting replanning.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Literal
from uuid import UUID, uuid4

from lifeos.models import (
    ActionDescription,
    AgentRole,
    ApprovalRequest,
    AuditRecord,
    RiskTier,
    TaskError,
)
from lifeos.persistence.repository import Repository

# --- Risk rule table (Req 8.2-8.5) ----------------------------------------

# (tool, operation) -> tier. A tool of None matches any tool.
_LOW_OPS = {
    ("web_search", None),
    ("document_store", "create_artifact"),
    ("document_store", "save_artifact"),
    ("document_store", "generate_document"),
    ("document_store", "create_task"),
    ("gmail_drafts", "create_draft"),
    ("gmail_drafts", "read_draft"),
    (None, "create_task"),
    (None, "generate_document"),
    (None, "prepare_draft"),
}
_MEDIUM_OPS = {
    ("google_calendar", "create_event"),
    ("google_calendar", "update_event"),
    ("google_calendar", "modify_event"),
    ("document_store", "update_record"),
    ("document_store", "modify_record"),
    ("document_store", "update_preferences"),
}
_HIGH_OPS = {
    (None, "delete"),
    (None, "share_private"),
}

# Denylist: kinds that are never executable in the MVP (Req 8.11).
_DENY_PATTERN = re.compile(
    r"(^|_)(send|purchase|buy|pay|payment|transfer|checkout|financial|transaction)(_|$)"
)


def _norm(value: str) -> str:
    return re.sub(r"[\s\-]+", "_", value.strip().lower())


def is_excluded_action(action: ActionDescription) -> bool:
    """True for send email, purchase and financial transaction Actions (Req 8.11).
    Checked before classification; approval never makes these executable."""
    return bool(_DENY_PATTERN.search(_norm(action.operation)))


def classify_risk(action: ActionDescription) -> RiskTier:
    """Pure fixed-rule classification; unmatched Actions are high (Req 8.5)."""
    tool, op = action.tool, _norm(action.operation)
    if is_excluded_action(action):
        return RiskTier.HIGH
    for tier, table in (
        (RiskTier.LOW, _LOW_OPS),
        (RiskTier.MEDIUM, _MEDIUM_OPS),
        (RiskTier.HIGH, _HIGH_OPS),
    ):
        for t, o in table:
            if (t is None or t == tool) and (o is None or o == op):
                return tier
    return RiskTier.HIGH


def action_hash(action: ActionDescription) -> str:
    """Approval identity: hash of (action type, Tool, full parameters) (Req 8.8)."""
    canonical = json.dumps(
        [_norm(action.operation), action.tool, action.parameters],
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# --- Results ----------------------------------------------------------------


class ApprovalStatus(str, Enum):
    NOT_REQUIRED = "not_required"  # low risk
    PENDING = "pending"  # request exists, awaiting decision; Task -> awaiting_approval
    APPROVED = "approved"  # matching approval exists; may execute
    REJECTED = "rejected"  # matching request was rejected
    UNEXECUTABLE = "unexecutable"  # denylisted; never executable


@dataclass(frozen=True)
class ApprovalCheck:
    status: ApprovalStatus
    risk_tier: RiskTier
    action_hash: str
    request: ApprovalRequest | None = None
    created_new_request: bool = False

    @property
    def requires_awaiting_approval(self) -> bool:
        """Orchestrator should set Task to awaiting_approval (Req 8.6)."""
        return self.status == ApprovalStatus.PENDING

    @property
    def executable(self) -> bool:
        return self.status in (ApprovalStatus.NOT_REQUIRED, ApprovalStatus.APPROVED)


@dataclass(frozen=True)
class DecisionResult:
    request: ApprovalRequest
    audit_record_id: UUID
    # Rejection outcome for the Orchestrator (Req 8.9).
    task_failed: bool = False
    task_error: TaskError | None = None
    replan_needed: bool = False


class ApprovalError(Exception):
    pass


class UnexecutableActionError(ApprovalError):
    """Action kind is excluded from the executable set (Req 8.11)."""


class ApprovalNotFoundError(ApprovalError):
    pass


class StaleDecisionError(ApprovalError):
    """Decision attempted on a request that is no longer pending (Req 9.7).
    ``current`` holds the request's current state for display."""

    def __init__(self, current: ApprovalRequest):
        super().__init__(f"approval request {current.id} is already {current.decision}")
        self.current = current


RejectionCallback = Callable[[ApprovalRequest, TaskError], None]


class ApprovalManager:
    def __init__(
        self,
        repo: Repository,
        on_rejection: RejectionCallback | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self._repo = repo
        self._on_rejection = on_rejection
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # -- gating ---------------------------------------------------------------

    def get_approval(self, task_id: UUID, hash_: str) -> ApprovalRequest | None:
        """Latest approved request whose identity matches ``hash_`` (Req 8.7)."""
        matches = [
            r
            for r in self._repo.list_approval_requests(task_id=task_id)
            if r.action_hash == hash_ and r.decision == "approved"
        ]
        return matches[-1] if matches else None

    def check(
        self,
        task_id: UUID,
        action: ActionDescription,
        responsible_agent: AgentRole,
        audit_record_id: UUID | None = None,
    ) -> ApprovalCheck:
        """Classify and gate an Action. Creates an Approval_Request when a
        medium/high Action has neither an approved nor a pending request for
        its exact current parameters (Req 8.1, 8.6, 8.8)."""
        tier = classify_risk(action)
        h = action_hash(action)
        if is_excluded_action(action):
            return ApprovalCheck(ApprovalStatus.UNEXECUTABLE, tier, h)
        if tier == RiskTier.LOW:
            return ApprovalCheck(ApprovalStatus.NOT_REQUIRED, tier, h)

        same = [r for r in self._repo.list_approval_requests(task_id=task_id) if r.action_hash == h]
        for r in reversed(same):
            if r.decision == "approved":
                return ApprovalCheck(ApprovalStatus.APPROVED, tier, h, r)
            if r.decision == "pending":
                return ApprovalCheck(ApprovalStatus.PENDING, tier, h, r)
            break  # latest is rejected: a retry needs a fresh request
        request = ApprovalRequest(
            id=uuid4(),
            task_id=task_id,
            action_hash=h,
            action=action,
            risk_tier=tier,
            responsible_agent=responsible_agent,
            created_at=self._clock(),
        )
        self._repo.save_approval_request(request)
        return ApprovalCheck(ApprovalStatus.PENDING, tier, h, request, created_new_request=True)

    def require_executable(self, task_id: UUID, action: ActionDescription) -> ApprovalRequest | None:
        """Guard for the Execution_Agent: returns the matching approval (or None
        for low risk) or raises. Never allows excluded Actions (Req 8.7, 8.11)."""
        if is_excluded_action(action):
            raise UnexecutableActionError(f"{action.tool}.{action.operation} is not executable")
        if classify_risk(action) == RiskTier.LOW:
            return None
        approval = self.get_approval(task_id, action_hash(action))
        if approval is None:
            raise ApprovalError("no matching approval for the exact action parameters")
        return approval

    # -- decisions ------------------------------------------------------------

    def decide(
        self,
        request_id: UUID,
        decision: Literal["approved", "rejected"],
        reason: str | None = None,
        audit_record_id: UUID | None = None,
    ) -> DecisionResult:
        """Record a User decision (Req 9.3, 9.4). Raises StaleDecisionError if
        the request is not pending (Req 9.7)."""
        if decision not in ("approved", "rejected"):
            raise ValueError(f"invalid decision {decision!r}")
        request = self._repo.get_approval_request(request_id)
        if request is None:
            raise ApprovalNotFoundError(str(request_id))
        if request.decision != "pending":
            raise StaleDecisionError(request)

        decided_at = self._clock()
        updated = request.model_copy(
            update={"decision": decision, "decided_at": decided_at, "decision_reason": reason}
        )
        self._repo.save_approval_request(updated)
        audit_id = self._write_audit(updated, audit_record_id)

        if decision == "approved":
            return DecisionResult(updated, audit_id)

        error = TaskError(
            error_type="approval_rejected",
            error_message=f"Approval rejected: {reason}" if reason else "Approval rejected",
            failing_agent=updated.responsible_agent,
            occurred_at=decided_at,
        )
        if self._on_rejection is not None:
            self._on_rejection(updated, error)
        return DecisionResult(
            updated, audit_id, task_failed=True, task_error=error, replan_needed=True
        )

    def _write_audit(self, request: ApprovalRequest, audit_record_id: UUID | None) -> UUID:
        """Append the decision to the Action's single Audit_Record, creating
        the record if the Execution_Agent has not yet (Req 9.3, 9.4)."""
        decision_info = {
            "approval_request_id": str(request.id),
            "decision": request.decision,
            "decided_at": request.decided_at.isoformat() if request.decided_at else None,
            "reason": request.decision_reason,
        }
        if audit_record_id is None:
            audit_record_id = self._find_audit_record(request)
        if audit_record_id is None:
            audit_record_id = uuid4()
            self._repo.append_audit_record(
                AuditRecord(
                    id=audit_record_id,
                    task_id=request.task_id,
                    requested_action=request.action,
                    responsible_agent=request.responsible_agent,
                    approval_request_id=request.id,
                    result=None,
                    verification_record_id=None,
                    created_at=self._clock(),
                )
            )
        self._repo.append_audit_entry(
            audit_record_id,
            approval_request_id=request.id,
            result={"approval": decision_info},
        )
        return audit_record_id

    def _find_audit_record(self, request: ApprovalRequest) -> UUID | None:
        for rec in self._repo.list_audit_records(request.task_id):
            if rec.result is None and rec.requested_action == request.action:
                return rec.id
        return None
