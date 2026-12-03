"""Shared data models and enums (design.md, Data Models)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class TaskStatus(str, Enum):
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    AWAITING_APPROVAL = "awaiting_approval"


ALLOWED_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.PLANNED: {TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED},
    TaskStatus.IN_PROGRESS: {
        TaskStatus.AWAITING_APPROVAL,
        TaskStatus.COMPLETED,
        TaskStatus.FAILED,
        TaskStatus.BLOCKED,
    },
    TaskStatus.AWAITING_APPROVAL: {
        TaskStatus.IN_PROGRESS,
        TaskStatus.FAILED,
        TaskStatus.BLOCKED,
    },
    TaskStatus.BLOCKED: {TaskStatus.PLANNED},
    TaskStatus.FAILED: {TaskStatus.PLANNED},
    TaskStatus.COMPLETED: set(),
}


class AgentRole(str, Enum):
    RESEARCH_AGENT = "research_agent"
    EXECUTION_AGENT = "execution_agent"
    VERIFICATION_AGENT = "verification_agent"
    REPLANNING_AGENT = "replanning_agent"


class RiskTier(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


ARTIFACT_TYPES = (
    "research_document",
    "preparation_guide",
    "checklist",
    "schedule",
    "email_draft",
    "agenda",
    "task_summary",
)

TOOL_NAMES = ("google_calendar", "gmail_drafts", "web_search", "document_store")


class TaskError(BaseModel):
    error_type: str
    error_message: str
    failing_agent: AgentRole
    occurred_at: datetime
    history: list[TaskError] = []  # retained across retries (Req 4.10)


class Task(BaseModel):
    id: UUID
    title: str
    description: str
    dependencies: list[UUID]
    estimated_effort: str
    priority: int
    deadline: datetime | None
    assigned_agent: AgentRole
    task_status: TaskStatus
    expected_output: str
    inputs: dict
    outputs: dict
    execution_permissions: list[str]
    error: TaskError | None = None
    verification_record_id: UUID | None = None


class Plan(BaseModel):
    objective_id: UUID
    version: int
    objective_statement: str
    tasks: list[Task]
    created_at: datetime


class StructuredIntent(BaseModel):
    goal: str
    constraints: list[str]
    deadline: datetime | None
    missing_information: list[str]


class Objective(BaseModel):
    id: UUID
    text: str
    created_at: datetime
    structured_intent: StructuredIntent | None
    current_plan_version: int


class Evidence(BaseModel):
    source_url: str
    source_title: str
    retrieved_at: datetime
    excerpt: str
    is_fallback_data: bool = False


class Artifact(BaseModel):
    id: UUID
    objective_id: UUID
    source_task_id: UUID
    type: Literal[
        "research_document",
        "preparation_guide",
        "checklist",
        "schedule",
        "email_draft",
        "agenda",
        "task_summary",
    ]
    title: str
    content: str
    evidence: list[Evidence] = []
    version: int
    created_at: datetime
    verification_record_id: UUID | None = None


class ActionDescription(BaseModel):
    tool: Literal["google_calendar", "gmail_drafts", "web_search", "document_store"]
    operation: str
    parameters: dict


class ApprovalRequest(BaseModel):
    id: UUID
    task_id: UUID
    action_hash: str
    action: ActionDescription
    risk_tier: RiskTier
    responsible_agent: AgentRole
    created_at: datetime
    decision: Literal["pending", "approved", "rejected"] = "pending"
    decided_at: datetime | None = None
    decision_reason: str | None = None


class AuditRecord(BaseModel):
    id: UUID
    task_id: UUID
    requested_action: ActionDescription
    responsible_agent: AgentRole
    approval_request_id: UUID | None
    result: dict | None
    verification_record_id: UUID | None
    used_fallback_data: bool = False
    live_failure_before_fallback: dict | None = None
    created_at: datetime


class VerificationRecord(BaseModel):
    id: UUID
    task_id: UUID
    method: str
    observed_result: dict
    outcome: Literal["pass", "fail"]
    discrepancy: str | None = None
    suggested_alternative: str | None = None
    used_fallback_data: bool = False
    created_at: datetime


class Blocker(BaseModel):
    id: UUID
    task_id: UUID
    missing_information: str
    created_at: datetime
    resolved_at: datetime | None = None


class ExecutionEvent(BaseModel):
    id: UUID
    objective_id: UUID
    task_id: UUID | None
    source: str
    description: str
    is_fallback_data: bool = False
    occurred_at: datetime


class UserPreferences(BaseModel):
    time_zone: str
    working_hours: tuple[str, str]
    demo_mode_enabled: bool = False


TaskError.model_rebuild()
