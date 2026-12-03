from datetime import datetime, timezone
from uuid import uuid4

from lifeos.agents.execution_agent import ExecutionAgent, ExecutionOutcome, apply_result
from lifeos.approval import ApprovalManager
from lifeos.models import ActionDescription, AgentRole, Task, TaskStatus
from lifeos.orchestrator.state_machine import TaskStateMachine
from lifeos.persistence.repository import in_memory_repository
from lifeos.tools import build_default_registry


def _setup(clients=None):
    repo = in_memory_repository()
    obj = uuid4()
    task = Task(
        id=uuid4(), title="t", description="d", dependencies=[], estimated_effort="1h",
        priority=1, deadline=None, assigned_agent=AgentRole.EXECUTION_AGENT,
        task_status=TaskStatus.IN_PROGRESS, expected_output="x", inputs={}, outputs={},
        execution_permissions=[],
    )
    repo.save_task(obj, task)
    agent = ExecutionAgent(repo, build_default_registry(clients), ApprovalManager(repo))
    return repo, obj, task, agent


CAL = ActionDescription(
    tool="google_calendar", operation="create_event", parameters={"title": "A", "start": "s"}
)
DRAFT = ActionDescription(tool="gmail_drafts", operation="create_draft", parameters={"to": "x"})


def test_denylisted_fails_even_if_approved():
    repo, obj, task, agent = _setup()
    send = ActionDescription(tool="gmail_drafts", operation="send_email", parameters={})
    res = agent.execute_action(task.id, send, demo_mode=True)
    assert res.outcome is ExecutionOutcome.FAILED
    assert len(repo.list_audit_records(task.id)) == 1


def test_medium_requires_approval_then_executes_with_single_audit_record():
    repo, obj, task, agent = _setup()
    res = agent.execute_action(task.id, CAL, demo_mode=True)
    assert res.outcome is ExecutionOutcome.AWAITING_APPROVAL
    assert repo.list_audit_records(task.id) == []
    agent._approvals.decide(res.approval_request.id, "approved")
    res = agent.execute_action(task.id, CAL, demo_mode=True)
    assert res.outcome is ExecutionOutcome.SUCCEEDED
    assert res.external_ids["event_id"] and res.used_fallback_data
    recs = repo.list_audit_records(task.id)
    assert len(recs) == 1 and recs[0].used_fallback_data and recs[0].result["status"] == "succeeded"
    # changed parameters need a new approval
    changed = CAL.model_copy(update={"parameters": {"title": "B", "start": "s"}})
    assert agent.execute_action(task.id, changed, demo_mode=True).outcome is ExecutionOutcome.AWAITING_APPROVAL


def test_authorization_error_blocks_with_blocker():
    repo, obj, task, agent = _setup()
    res = agent.execute_action(task.id, DRAFT, demo_mode=False)
    assert res.outcome is ExecutionOutcome.BLOCKED and "Reconnect gmail_drafts" in res.blocker.missing_information
    assert repo.list_blockers(task.id)
    out = apply_result(TaskStateMachine(repo), repo, obj, task.id, res)
    assert out.task_status is TaskStatus.BLOCKED


def test_tool_error_fails_and_success_records_outputs():
    class Client:
        def create_draft(self, **kw):
            raise __import__("lifeos.tools").tools.ToolError("boom")

    repo, obj, task, agent = _setup({"gmail_drafts": Client()})
    res = agent.execute_action(task.id, DRAFT, demo_mode=False)
    assert res.outcome is ExecutionOutcome.SUCCEEDED and res.used_fallback_data
    assert repo.list_audit_records(task.id)[0].live_failure_before_fallback
    out = apply_result(TaskStateMachine(repo), repo, obj, task.id, res)
    assert out.outputs["draft_id"]
