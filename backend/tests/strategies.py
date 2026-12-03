"""Shared Hypothesis strategies derived from lifeos.models."""

from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import strategies as st

from lifeos.models import (
    ARTIFACT_TYPES,
    TOOL_NAMES,
    ActionDescription,
    AgentRole,
    ApprovalRequest,
    Artifact,
    AuditRecord,
    Blocker,
    Evidence,
    ExecutionEvent,
    Objective,
    Plan,
    RiskTier,
    StructuredIntent,
    Task,
    TaskError,
    TaskStatus,
    UserPreferences,
    VerificationRecord,
)

text_nonempty = st.text(
    alphabet=st.characters(blacklist_categories=("Cs", "Cc", "Z")), min_size=1, max_size=30
)
text_any = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=30)
uuids = st.uuids()
datetimes = st.datetimes(
    min_value=datetime(2000, 1, 1),
    max_value=datetime(2100, 1, 1),
    timezones=st.just(timezone.utc),
)
optional_datetimes = st.none() | datetimes
optional_uuids = st.none() | uuids

# JSON-safe dicts so models round-trip through JSON.
json_scalars = st.none() | st.booleans() | st.integers(-1000, 1000) | text_any
json_dicts = st.dictionaries(text_nonempty, json_scalars, max_size=4)

task_statuses = st.sampled_from(TaskStatus)
agent_roles = st.sampled_from(AgentRole)
risk_tiers = st.sampled_from(RiskTier)


@st.composite
def task_errors(draw, max_history: int = 2) -> TaskError:
    history = (
        draw(st.lists(task_errors(max_history=max_history - 1), max_size=2))
        if max_history > 0
        else []
    )
    return TaskError(
        error_type=draw(text_nonempty),
        error_message=draw(text_nonempty),
        failing_agent=draw(agent_roles),
        occurred_at=draw(datetimes),
        history=history,
    )


@st.composite
def tasks(draw, dependencies: list | None = None) -> Task:
    return Task(
        id=draw(uuids),
        title=draw(text_nonempty),
        description=draw(text_nonempty),
        dependencies=dependencies if dependencies is not None else [],
        estimated_effort=draw(text_nonempty),
        priority=draw(st.integers(0, 10)),
        deadline=draw(optional_datetimes),
        assigned_agent=draw(agent_roles),
        task_status=draw(task_statuses),
        expected_output=draw(text_nonempty),
        inputs=draw(json_dicts),
        outputs=draw(json_dicts),
        execution_permissions=draw(st.lists(text_nonempty, max_size=3)),
        error=draw(st.none() | task_errors()),
        verification_record_id=draw(optional_uuids),
    )


@st.composite
def plans(draw, max_tasks: int = 6) -> Plan:
    """Plan with unique task ids and an acyclic, in-plan dependency graph."""
    ids = draw(st.lists(uuids, min_size=1, max_size=max_tasks, unique=True))
    built: list[Task] = []
    for i, tid in enumerate(ids):
        deps = draw(st.lists(st.sampled_from(ids[:i]), unique=True)) if i else []
        t = draw(tasks(dependencies=deps))
        built.append(t.model_copy(update={"id": tid}))
    return Plan(
        objective_id=draw(uuids),
        version=draw(st.integers(1, 20)),
        objective_statement=draw(text_nonempty),
        tasks=built,
        created_at=draw(datetimes),
    )


@st.composite
def structured_intents(draw) -> StructuredIntent:
    return StructuredIntent(
        goal=draw(text_nonempty),
        constraints=draw(st.lists(text_nonempty, max_size=3)),
        deadline=draw(optional_datetimes),
        missing_information=draw(st.lists(text_nonempty, max_size=3)),
    )


@st.composite
def objectives(draw) -> Objective:
    return Objective(
        id=draw(uuids),
        text=draw(text_nonempty),
        created_at=draw(datetimes),
        structured_intent=draw(st.none() | structured_intents()),
        current_plan_version=draw(st.integers(0, 20)),
    )


@st.composite
def evidences(draw) -> Evidence:
    return Evidence(
        source_url="https://example.com/" + draw(st.from_regex(r"[a-z0-9]{1,12}", fullmatch=True)),
        source_title=draw(text_nonempty),
        retrieved_at=draw(datetimes),
        excerpt=draw(text_nonempty),
        is_fallback_data=draw(st.booleans()),
    )


@st.composite
def artifacts(draw) -> Artifact:
    return Artifact(
        id=draw(uuids),
        objective_id=draw(uuids),
        source_task_id=draw(uuids),
        type=draw(st.sampled_from(ARTIFACT_TYPES)),
        title=draw(text_nonempty),
        content=draw(text_any),
        evidence=draw(st.lists(evidences(), max_size=3)),
        version=draw(st.integers(1, 20)),
        created_at=draw(datetimes),
        verification_record_id=draw(optional_uuids),
    )


@st.composite
def action_descriptions(draw) -> ActionDescription:
    return ActionDescription(
        tool=draw(st.sampled_from(TOOL_NAMES)),
        operation=draw(text_nonempty),
        parameters=draw(json_dicts),
    )


@st.composite
def approval_requests(draw) -> ApprovalRequest:
    decision = draw(st.sampled_from(["pending", "approved", "rejected"]))
    decided = decision != "pending"
    return ApprovalRequest(
        id=draw(uuids),
        task_id=draw(uuids),
        action_hash=draw(st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)),
        action=draw(action_descriptions()),
        risk_tier=draw(risk_tiers),
        responsible_agent=draw(agent_roles),
        created_at=draw(datetimes),
        decision=decision,
        decided_at=draw(datetimes) if decided else None,
        decision_reason=draw(st.none() | text_nonempty) if decided else None,
    )


@st.composite
def audit_records(draw) -> AuditRecord:
    return AuditRecord(
        id=draw(uuids),
        task_id=draw(uuids),
        requested_action=draw(action_descriptions()),
        responsible_agent=draw(agent_roles),
        approval_request_id=draw(optional_uuids),
        result=draw(st.none() | json_dicts),
        verification_record_id=draw(optional_uuids),
        used_fallback_data=draw(st.booleans()),
        live_failure_before_fallback=draw(st.none() | json_dicts),
        created_at=draw(datetimes),
    )


@st.composite
def verification_records(draw) -> VerificationRecord:
    outcome = draw(st.sampled_from(["pass", "fail"]))
    return VerificationRecord(
        id=draw(uuids),
        task_id=draw(uuids),
        method=draw(text_nonempty),
        observed_result=draw(json_dicts),
        outcome=outcome,
        discrepancy=draw(text_nonempty) if outcome == "fail" else None,
        suggested_alternative=draw(st.none() | text_nonempty) if outcome == "fail" else None,
        used_fallback_data=draw(st.booleans()),
        created_at=draw(datetimes),
    )


@st.composite
def blockers(draw) -> Blocker:
    return Blocker(
        id=draw(uuids),
        task_id=draw(uuids),
        missing_information=draw(text_nonempty),
        created_at=draw(datetimes),
        resolved_at=draw(optional_datetimes),
    )


@st.composite
def execution_events(draw) -> ExecutionEvent:
    return ExecutionEvent(
        id=draw(uuids),
        objective_id=draw(uuids),
        task_id=draw(optional_uuids),
        source=draw(text_nonempty),
        description=draw(text_nonempty),
        is_fallback_data=draw(st.booleans()),
        occurred_at=draw(datetimes),
    )


@st.composite
def user_preferences(draw) -> UserPreferences:
    hhmm = st.builds(
        lambda h, m: f"{h:02d}:{m:02d}", st.integers(0, 23), st.integers(0, 59)
    )
    return UserPreferences(
        time_zone=draw(
            st.sampled_from(["UTC", "America/New_York", "Europe/London", "Asia/Kolkata"])
        ),
        working_hours=(draw(hhmm), draw(hhmm)),
        demo_mode_enabled=draw(st.booleans()),
    )
