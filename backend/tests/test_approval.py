from uuid import uuid4

import pytest

from lifeos.approval import (
    ApprovalError,
    ApprovalManager,
    ApprovalStatus,
    StaleDecisionError,
    UnexecutableActionError,
    action_hash,
    classify_risk,
)
from lifeos.models import ActionDescription, AgentRole, RiskTier
from lifeos.persistence.repository import in_memory_repository


def _cal(**params):
    return ActionDescription(
        tool="google_calendar",
        operation="create_event",
        parameters=params or {"title": "Interview", "start": "2025-01-01T10:00"},
    )


def test_classification_table():
    assert classify_risk(ActionDescription(tool="web_search", operation="search", parameters={})) == RiskTier.LOW
    assert classify_risk(ActionDescription(tool="gmail_drafts", operation="create_draft", parameters={})) == RiskTier.LOW
    assert classify_risk(_cal()) == RiskTier.MEDIUM
    assert classify_risk(ActionDescription(tool="document_store", operation="mystery", parameters={})) == RiskTier.HIGH


def test_hash_changes_with_parameters():
    assert action_hash(_cal(title="a")) == action_hash(_cal(title="a"))
    assert action_hash(_cal(title="a")) != action_hash(_cal(title="b"))


def test_excluded_actions_never_executable():
    mgr = ApprovalManager(in_memory_repository())
    send = ActionDescription(tool="gmail_drafts", operation="send_email", parameters={})
    chk = mgr.check(uuid4(), send, AgentRole.EXECUTION_AGENT)
    assert chk.status == ApprovalStatus.UNEXECUTABLE and not chk.executable
    with pytest.raises(UnexecutableActionError):
        mgr.require_executable(uuid4(), send)


def test_approval_flow_and_parameter_change_invalidates():
    repo = in_memory_repository()
    mgr = ApprovalManager(repo)
    task = uuid4()
    chk = mgr.check(task, _cal(title="a"), AgentRole.EXECUTION_AGENT)
    assert chk.requires_awaiting_approval and chk.created_new_request
    # idempotent while pending
    assert not mgr.check(task, _cal(title="a"), AgentRole.EXECUTION_AGENT).created_new_request
    res = mgr.decide(chk.request.id, "approved")
    assert res.request.decided_at is not None and not res.task_failed
    assert mgr.require_executable(task, _cal(title="a")).id == chk.request.id
    with pytest.raises(ApprovalError):
        mgr.require_executable(task, _cal(title="changed"))
    assert mgr.check(task, _cal(title="changed"), AgentRole.EXECUTION_AGENT).created_new_request
    audit = repo.list_audit_records(task)
    assert audit and audit[0].approval_request_id == chk.request.id
    assert audit[0].result["approval"]["decision"] == "approved"


def test_rejection_reports_failure_and_stale_decision():
    seen = []
    mgr = ApprovalManager(in_memory_repository(), on_rejection=lambda r, e: seen.append((r, e)))
    chk = mgr.check(uuid4(), _cal(), AgentRole.EXECUTION_AGENT)
    res = mgr.decide(chk.request.id, "rejected", "too late")
    assert res.task_failed and res.replan_needed and "too late" in res.task_error.error_message
    assert len(seen) == 1
    with pytest.raises(StaleDecisionError) as ei:
        mgr.decide(chk.request.id, "approved")
    assert ei.value.current.decision == "rejected"
