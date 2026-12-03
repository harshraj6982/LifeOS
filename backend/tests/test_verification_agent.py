from datetime import datetime, timezone
from uuid import uuid4

import pytest

from lifeos.agents.research_agent import Claim, ResearchResult, Section
from lifeos.agents.verification_agent import (
    VerificationAgent,
    VerificationToolError,
    verification_task_error,
)
from lifeos.models import Artifact, Evidence
from lifeos.persistence.repository import in_memory_repository
from lifeos.tools import ToolError, build_default_registry


def _agent():
    repo = in_memory_repository()
    return VerificationAgent(repo, build_default_registry()), repo


def _artifact(repo, content, evidence=(), type_="task_summary"):
    a = Artifact(
        id=uuid4(), objective_id=uuid4(), source_task_id=uuid4(), type=type_,
        title="t", content=content, evidence=list(evidence), version=1,
        created_at=datetime.now(timezone.utc),
    )
    repo.save_artifact(a)
    return a


def test_calendar_pass_and_fail_with_fallback_label():
    agent, _ = _agent()
    reg = agent._registry
    params = {"title": "Prep", "start": "2030-01-02T09:00:00", "end": "2030-01-02T10:00:00"}
    created = reg.get("google_calendar", True).call("create_event", params)
    tid = uuid4()
    ok = agent.verify_calendar_event(tid, created["event_id"], params, demo_mode=True)
    assert ok.outcome == "pass" and ok.used_fallback_data and ok.discrepancy is None
    bad = agent.verify_calendar_event(tid, created["event_id"], {**params, "title": "Other"}, True)
    assert bad.outcome == "fail" and "title" in bad.discrepancy and bad.suggested_alternative


def test_calendar_tool_error_is_not_a_fail_record():
    agent, repo = _agent()
    tid = uuid4()
    with pytest.raises(VerificationToolError) as ei:
        agent.verify_calendar_event(tid, "missing", {}, demo_mode=True)
    assert repo.list_verification_records(tid) == []
    assert verification_task_error(ei.value).failing_agent.value == "verification_agent"
    assert isinstance(ei.value.cause, ToolError)


def test_artifact_save_match_and_mismatch():
    agent, repo = _agent()
    a = _artifact(repo, "hello")
    tid = uuid4()
    assert agent.verify_artifact_save(tid, a.id, "hello").outcome == "pass"
    bad = agent.verify_artifact_save(tid, a.id, "other")
    assert bad.outcome == "fail" and bad.suggested_alternative
    assert agent.verify_artifact_save(tid, uuid4(), "x").outcome == "fail"


def test_research_artifact_sections_and_evidence():
    agent, repo = _agent()
    ev = Evidence(source_url="u", source_title="s", retrieved_at=datetime.now(timezone.utc),
                  excerpt="e", is_fallback_data=True)
    good = ResearchResult(
        sections=[Section(heading="Overview", claims=[Claim(text="c", evidence=[ev])])],
        evidence=[ev],
    )
    a = _artifact(repo, good.model_dump_json(), [ev], "research_document")
    tid = uuid4()
    r = agent.verify_research_artifact(tid, a.id, ["Overview"])
    assert r.outcome == "pass" and r.used_fallback_data
    r = agent.verify_research_artifact(tid, a.id, ["Overview", "Risks"])
    assert r.outcome == "fail" and "Risks" in r.discrepancy
    nobody = ResearchResult(
        sections=[Section(heading="Overview", claims=[Claim(text="c", evidence=[])])], evidence=[]
    )
    b = _artifact(repo, nobody.model_dump_json(), [], "research_document")
    assert agent.verify_research_artifact(tid, b.id, ["Overview"]).outcome == "fail"


def test_email_draft_compare():
    agent, _ = _agent()
    params = {"to": "a@b.com", "subject": "S", "body": "B"}
    d = agent._registry.get("gmail_drafts", True).call("create_draft", params)
    tid = uuid4()
    assert agent.verify_email_draft(tid, d["draft_id"], params, True).outcome == "pass"
    bad = agent.verify_email_draft(tid, d["draft_id"], {**params, "body": "X"}, True)
    assert bad.outcome == "fail" and "body" in bad.discrepancy
