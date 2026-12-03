"""API tests (Requirements 1.1, 1.2, 3.1-3.5, 9.1-9.7, 18.3, 18.4, 21.7)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from lifeos.main import create_app
from lifeos.models import (
    ActionDescription,
    AgentRole,
    ApprovalRequest,
    Blocker,
    RiskTier,
    Task,
    TaskStatus,
)
from lifeos.orchestrator.scheduler import MISSING_SEPARATOR
from lifeos.persistence.repository import in_memory_repository

NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)


def mk(title, deps=(), status=TaskStatus.PLANNED):
    return Task(
        id=uuid4(), title=title, description="d", dependencies=list(deps),
        estimated_effort="1h", priority=1, deadline=None,
        assigned_agent=AgentRole.RESEARCH_AGENT, task_status=status,
        expected_output="x", inputs={}, outputs={}, execution_permissions=[],
    )


class StubLLM:
    def __init__(self):
        a, b = mk("research"), mk("prepare")
        b.dependencies = [a.id]
        self.tasks = [a, b]

    def complete(self, prompt: str) -> str:
        if prompt.startswith("Generate a Plan"):
            return json.dumps(
                {"objective_statement": "g", "tasks": [json.loads(t.model_dump_json()) for t in self.tasks]}
            )
        return json.dumps(
            {"goal": "g", "constraints": [], "deadline": None, "missing_information": []}
        )


@pytest.fixture
def repo():
    return in_memory_repository()


@pytest.fixture
def llm():
    return StubLLM()


@pytest.fixture
def client(repo, llm):
    return TestClient(create_app(repository=repo, llm=llm))


def make_objective(client):
    r = client.post("/objectives", json={"text": "Prepare for my interview"})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_empty_objective_rejected(client, repo, text):
    r = client.post("/objectives", json={"text": text})
    assert r.status_code == 422
    assert r.json()["detail"] == "An Objective description is required."
    assert repo.list_objectives() == []


def test_missing_text_rejected(client):
    r = client.post("/objectives", json={})
    assert r.status_code == 422
    assert r.json()["detail"] == "An Objective description is required."


def test_create_objective_stores_text_and_plan(client):
    body = make_objective(client)
    assert body["objective"]["text"] == "Prepare for my interview"
    assert body["plan"]["version"] == 1
    oid = body["objective"]["id"]
    assert client.get(f"/objectives/{oid}").json()["current_plan_version"] == 1
    assert len(client.get("/objectives").json()) == 1
    assert client.get(f"/objectives/{uuid4()}").status_code == 404


def test_plan_edit_creates_new_version_and_keeps_old(client):
    body = make_objective(client)
    oid = body["objective"]["id"]
    tasks = body["plan"]["tasks"]
    tasks[0]["title"] = "renamed"
    r = client.put(f"/objectives/{oid}/plan", json={"tasks": tasks})
    assert r.status_code == 201
    assert r.json()["version"] == 2
    versions = client.get(f"/objectives/{oid}/plan/versions").json()
    assert [v["version"] for v in versions] == [1, 2]
    assert versions[0]["tasks"][0]["title"] == "research"
    assert client.get(f"/objectives/{oid}/plan").json()["version"] == 2
    assert client.get(f"/objectives/{oid}/plan?version=1").json()["version"] == 1


def test_invalid_plan_edit_rejected_without_new_version(client):
    body = make_objective(client)
    oid = body["objective"]["id"]
    tasks = body["plan"]["tasks"]
    tasks[0]["dependencies"] = [tasks[1]["id"]]  # cycle
    r = client.put(f"/objectives/{oid}/plan", json={"tasks": tasks})
    assert r.status_code == 422
    assert any(e["code"] == "cycle" for e in r.json()["detail"]["errors"])
    assert len(client.get(f"/objectives/{oid}/plan/versions").json()) == 1


def test_removing_task_with_dependents_returns_dependents(client):
    body = make_objective(client)
    oid = body["objective"]["id"]
    tasks = body["plan"]["tasks"]
    removed, dependent = tasks[0], tasks[1]
    r = client.put(f"/objectives/{oid}/plan", json={"tasks": [dependent]})
    assert r.status_code == 422
    info = r.json()["detail"]["removed_task_dependents"]
    assert info[0]["removed_task_id"] == removed["id"]
    assert [d["id"] for d in info[0]["dependents"]] == [dependent["id"]]
    assert len(client.get(f"/objectives/{oid}/plan/versions").json()) == 1


def test_start_uses_latest_version_only_after_explicit_call(client, repo):
    body = make_objective(client)
    oid = body["objective"]["id"]
    tasks = body["plan"]["tasks"]
    client.put(f"/objectives/{oid}/plan", json={"tasks": tasks[:1] + [{**tasks[1], "title": "v2"}]})
    # Nothing is executing until start.
    assert repo.list_tasks(UUID(oid)) == []
    r = client.post(f"/objectives/{oid}/plan/start")
    assert r.status_code == 200
    assert r.json()["plan_version"] == 2
    assert {t["title"] for t in r.json()["tasks"]} == {"research", "v2"}
    stored = client.get(f"/objectives/{oid}/tasks").json()
    assert {t["title"] for t in stored} == {"research", "v2"}
    assert client.get(f"/tasks/{stored[0]['id']}").status_code == 200


def _seed_blocked(client, repo):
    body = make_objective(client)
    oid = body["objective"]["id"]
    client.post(f"/objectives/{oid}/plan/start")
    task = repo.get_task(UUID(body["plan"]["tasks"][0]["id"]))
    repo.save_task(UUID(oid), task.model_copy(update={"task_status": TaskStatus.BLOCKED}))
    blocker = Blocker(
        id=uuid4(), task_id=task.id, created_at=NOW,
        missing_information=MISSING_SEPARATOR.join(["portfolio_url"]),
    )
    repo.save_blocker(blocker)
    return oid, task


def test_blockers_list_and_supply_information(client, repo):
    oid, task = _seed_blocked(client, repo)
    assert len(client.get(f"/objectives/{oid}/blockers").json()) == 1
    url = f"/objectives/{oid}/tasks/{task.id}/blocker-information"
    r = client.post(url, json={"information": {}})
    assert r.json()["resumed"] is False and r.json()["still_missing"] == ["portfolio_url"]
    r = client.post(url, json={"information": {"portfolio_url": "https://x.example"}})
    assert r.json()["resumed"] is True
    assert r.json()["task"]["task_status"] == "planned"
    assert client.get(f"/objectives/{oid}/blockers").json() == []


def _seed_approval(client, repo):
    body = make_objective(client)
    oid = body["objective"]["id"]
    client.post(f"/objectives/{oid}/plan/start")
    task = repo.get_task(UUID(body["plan"]["tasks"][0]["id"]))
    req = ApprovalRequest(
        id=uuid4(), task_id=task.id, action_hash="h",
        action=ActionDescription(tool="google_calendar", operation="create_event", parameters={"title": "t"}),
        risk_tier=RiskTier.MEDIUM, responsible_agent=AgentRole.EXECUTION_AGENT, created_at=NOW,
    )
    repo.save_approval_request(req)
    return req


def test_approvals_list_decide_and_stale_conflict(client, repo):
    req = _seed_approval(client, repo)
    pending = client.get("/approvals?decision=pending").json()
    assert [a["id"] for a in pending] == [str(req.id)]
    assert client.get(f"/approvals/{req.id}").json()["action"]["tool"] == "google_calendar"
    r = client.post(f"/approvals/{req.id}/decision", json={"decision": "approved"})
    assert r.status_code == 200 and r.json()["decision"] == "approved"
    assert client.get("/approvals?decision=pending").json() == []
    r = client.post(f"/approvals/{req.id}/decision", json={"decision": "rejected"})
    assert r.status_code == 409
    assert r.json()["current"]["decision"] == "approved"
    assert client.post(f"/approvals/{uuid4()}/decision", json={"decision": "approved"}).status_code == 404


def test_audit_records_written_by_decision(client, repo):
    req = _seed_approval(client, repo)
    client.post(f"/approvals/{req.id}/decision", json={"decision": "approved"})
    recs = client.get(f"/tasks/{req.task_id}/audit-records").json()
    assert len(recs) == 1 and recs[0]["approval_request_id"] == str(req.id)


def test_rejection_fails_awaiting_task(client, repo):
    req = _seed_approval(client, repo)
    oid = repo.list_objectives()[0].id
    task = repo.get_task(req.task_id)
    repo.save_task(oid, task.model_copy(update={"task_status": TaskStatus.AWAITING_APPROVAL}))
    client.post(f"/approvals/{req.id}/decision", json={"decision": "rejected", "reason": "no"})
    assert repo.get_task(req.task_id).task_status is TaskStatus.FAILED


def test_artifacts_empty_and_missing(client):
    oid = make_objective(client)["objective"]["id"]
    assert client.get(f"/objectives/{oid}/artifacts").json() == []
    assert client.get(f"/artifacts/{uuid4()}").status_code == 404


def test_preferences_and_demo_mode(client):
    assert client.get("/preferences").json()["time_zone"] == "UTC"
    r = client.put(
        "/preferences", json={"time_zone": "America/New_York", "working_hours": ["08:00", "16:00"]}
    )
    assert r.status_code == 200
    assert client.get("/preferences").json()["working_hours"] == ["08:00", "16:00"]
    assert client.put("/preferences", json={"time_zone": "Nope/Zone", "working_hours": ["08:00", "16:00"]}).status_code == 422
    assert client.put("/preferences", json={"time_zone": "UTC", "working_hours": ["17:00", "09:00"]}).status_code == 422
    assert client.get("/settings/demo-mode").json() == {"enabled": False}
    assert client.put("/settings/demo-mode", json={"enabled": True}).json() == {"enabled": True}
    assert client.get("/settings/demo-mode").json() == {"enabled": True}
    # Demo_Mode toggle keeps other preferences.
    assert client.get("/preferences").json()["time_zone"] == "America/New_York"
