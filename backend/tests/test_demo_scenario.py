"""End-to-end interview-preparation scenario through the API in Demo_Mode (Req 21.1-21.6)."""
from __future__ import annotations

import time
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from lifeos.config import Settings
from lifeos.demo_llm import DemoLLM, select_llm
from lifeos.main import create_app
from lifeos.persistence.repository import in_memory_repository

OBJECTIVE = "I'm attending a job interview next Thursday. Help me prepare everything."
LINKS = ["https://portfolio.example.com/me", "https://github.com/example"]


@pytest.fixture
def repo():
    return in_memory_repository()


@pytest.fixture
def client(repo):
    return TestClient(create_app(repository=repo, start_engine=True, inline_engine=True))


def by_title(tasks, fragment):
    return next(t for t in tasks if fragment in t["title"])


def test_interview_scenario_end_to_end(client):
    started = time.monotonic()
    assert client.put("/settings/demo-mode", json={"enabled": True}).status_code == 200

    # 21.1: the Plan covers research, preparation, schedule, portfolio and verification.
    created = client.post("/objectives", json={"text": OBJECTIVE})
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["error"] is None
    oid = body["objective"]["id"]
    titles = " | ".join(t["title"] for t in body["plan"]["tasks"]).lower()
    for word in ("research", "preparation document", "calendar", "portfolio", "verify"):
        assert word in titles
    assert body["objective"]["structured_intent"]["deadline"] is not None  # "next Thursday"

    # Start: independent work proceeds while the others wait.
    assert client.post(f"/objectives/{oid}/plan/start").status_code == 200
    tasks = client.get(f"/objectives/{oid}/tasks").json()
    research = by_title(tasks, "Research")
    prep = by_title(tasks, "preparation document")
    schedule = by_title(tasks, "Schedule")
    portfolio = by_title(tasks, "portfolio")
    assert research["task_status"] == "completed" and research["verification_record_id"]
    assert prep["task_status"] == "completed" and prep["verification_record_id"]

    # 21.5: approval requested, and no calendar event exists yet.
    assert schedule["task_status"] == "awaiting_approval"
    approvals = client.get("/approvals", params={"decision": "pending"}).json()
    assert len(approvals) == 1 and approvals[0]["action"]["operation"] == "create_event"
    assert "event_id" not in schedule["outputs"]

    # 21.3: portfolio review blocked on missing links; dependents replanned (Plan_Version 2).
    assert portfolio["task_status"] == "blocked"
    blockers = client.get(f"/objectives/{oid}/blockers").json()
    assert len(blockers) == 1 and "portfolio_links" in blockers[0]["missing_information"]
    versions = client.get(f"/objectives/{oid}/plan/versions").json()
    assert [v["version"] for v in versions] == [1, 2]
    new_titles = {t["title"] for t in versions[1]["tasks"]} - {t["title"] for t in versions[0]["tasks"]}
    assert new_titles  # replanning added a Task
    verify_task = by_title(tasks, "Verify all")
    assert verify_task["task_status"] == "planned"

    # Approve: the event is created, then verified by re-fetching it.
    decided = client.post(f"/approvals/{approvals[0]['id']}/decision", json={"decision": "approved"})
    assert decided.status_code == 200
    schedule = client.get(f"/tasks/{schedule['id']}").json()
    assert schedule["task_status"] == "completed"
    assert schedule["outputs"]["event_id"]
    records = client.get(f"/tasks/{schedule['id']}/verification-records").json()
    assert [r["outcome"] for r in records] == ["pass"] and records[0]["used_fallback_data"]
    audit = client.get(f"/tasks/{schedule['id']}/audit-records").json()
    assert len(audit) == 1 and audit[0]["verification_record_id"] == records[0]["id"]
    assert client.get(f"/tasks/{portfolio['id']}").json()["task_status"] == "blocked"

    # 21.4: links supplied, the portfolio review resumes and dependents complete.
    resumed = client.post(
        f"/objectives/{oid}/tasks/{portfolio['id']}/blocker-information",
        json={"information": {"portfolio_links": LINKS}},
    )
    assert resumed.json()["resumed"] is True
    tasks = client.get(f"/objectives/{oid}/tasks").json()
    assert len(tasks) == 6
    assert all(t["task_status"] == "completed" for t in tasks), [
        (t["title"], t["task_status"]) for t in tasks
    ]
    assert all(t["verification_record_id"] for t in tasks)

    # 21.6: final dashboard.
    dash = client.get("/dashboard", params={"objective_id": oid}).json()
    assert dash["completed_task_count"] == 6
    assert dash["artifact_count"] == 5  # research, guide, checklist, report, agenda
    assert dash["verification_record_count"] == 6
    assert len(dash["resolved_blockers"]) == 1
    assert dash["pending_approval_count"] == 0 and dash["blocked_task_count"] == 0
    assert dash["demo_mode"] is True

    # Fallback_Data is labelled in the event stream; artifacts carry their verification.
    events = client.app.state.repository.list_events(UUID(oid))
    assert any(e.is_fallback_data for e in events)
    arts = client.get(f"/objectives/{oid}/artifacts").json()
    assert all(a["verification_record_id"] for a in arts)
    assert time.monotonic() - started < 180  # 21.2


def test_rejected_approval_fails_task_and_replans(client):
    client.put("/settings/demo-mode", json={"enabled": True})
    oid = client.post("/objectives", json={"text": OBJECTIVE}).json()["objective"]["id"]
    client.post(f"/objectives/{oid}/plan/start")
    approval = client.get("/approvals", params={"decision": "pending"}).json()[0]
    client.post(f"/approvals/{approval['id']}/decision", json={"decision": "rejected", "reason": "no"})
    tasks = client.get(f"/objectives/{oid}/tasks").json()
    assert by_title(tasks, "Schedule")["task_status"] == "failed"
    assert len(client.get(f"/objectives/{oid}/plan/versions").json()) >= 2
    assert client.get("/approvals", params={"decision": "pending"}).json() == []


def test_demo_llm_selected_without_key():
    assert isinstance(select_llm(Settings(llm_api_key=None)), DemoLLM)
    assert isinstance(select_llm(Settings(llm_api_key="k", demo_mode_default=True)), DemoLLM)
    assert select_llm(Settings(llm_api_key="k")) is None
