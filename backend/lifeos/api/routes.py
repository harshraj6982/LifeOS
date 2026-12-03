"""REST API (Requirements 1.1, 1.2, 3.1-3.3, 3.5, 9.1, 9.2, 9.6, 18.3, 18.4, 21.7)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from lifeos.agents.intent_interpreter import (
    EMPTY_OBJECTIVE_MESSAGE,
    EmptyObjectiveError,
    IntentInterpreter,
    create_objective,
)
from lifeos.agents.planning_agent import PlanGenerationError, PlanningAgent
from lifeos.agents.replanning_agent import resolve_blocker
from lifeos.api.deps import get_llm, get_repository
from lifeos.approval import ApprovalManager, ApprovalNotFoundError, StaleDecisionError
from lifeos.config import get_settings
from lifeos.llm import LLMClient
from lifeos.models import (
    ApprovalRequest,
    Artifact,
    AuditRecord,
    Blocker,
    ExecutionEvent,
    Objective,
    Plan,
    Task,
    TaskStatus,
    UserPreferences,
    VerificationRecord,
)
from lifeos.orchestrator.state_machine import InvalidTransitionError, TaskStateMachine
from lifeos.persistence.repository import Repository
from lifeos.plan_validation import dependents_of, validate_plan

router = APIRouter()

API_SOURCE = "api"
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# -- request / response bodies ------------------------------------------------
class ObjectiveCreate(BaseModel):
    text: str = ""


class ObjectiveCreated(BaseModel):
    objective: Objective
    plan: Plan | None = None
    error: str | None = None  # set when interpretation or planning failed


class PlanEdit(BaseModel):
    objective_statement: str | None = None
    tasks: list[Task]


class PlanStarted(BaseModel):
    objective_id: UUID
    plan_version: int
    tasks: list[Task]


class BlockerInformation(BaseModel):
    information: dict[str, Any]


class BlockerResolutionOut(BaseModel):
    resumed: bool
    still_missing: list[str]
    task: Task | None


class ApprovalDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    reason: str | None = None


class PreferencesIn(BaseModel):
    time_zone: str
    working_hours: tuple[str, str]


class DemoModeSetting(BaseModel):
    enabled: bool


# -- helpers ------------------------------------------------------------------
def _not_found(what: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{what} not found.")


def _objective(repo: Repository, objective_id: UUID) -> Objective:
    obj = repo.get_objective(objective_id)
    if obj is None:
        raise _not_found("Objective")
    return obj


def _preferences(repo: Repository) -> UserPreferences:
    prefs = repo.get_preferences()
    if prefs is not None:
        return prefs
    return UserPreferences(
        time_zone="UTC",
        working_hours=("09:00", "17:00"),
        demo_mode_enabled=get_settings().demo_mode_default,
    )


def _objective_of_task(repo: Repository, task_id: UUID) -> UUID | None:
    for obj in repo.list_objectives():
        if any(t.id == task_id for t in repo.list_tasks(obj.id)):
            return obj.id
    return None


def _objective_tasks(repo: Repository, obj: Objective) -> list[Task]:
    """Current-plan Tasks with persisted state; plan Tasks before execution starts."""
    plan = repo.get_plan(obj.id)
    if plan is None:
        return []
    stored = {t.id: t for t in repo.list_tasks(obj.id)}
    return [stored.get(t.id, t) for t in plan.tasks]


def _notify_change(request: Request, objective_id: UUID) -> None:
    """Tell the Orchestrator an approval decision or Blocker answer arrived."""
    hook = getattr(request.app.state, "on_objective_change", None)
    if hook is not None:
        hook(objective_id)


def _emit(repo: Repository, objective_id: UUID, description: str) -> None:
    repo.append_event(
        ExecutionEvent(
            id=uuid4(),
            objective_id=objective_id,
            task_id=None,
            source=API_SOURCE,
            description=description,
            occurred_at=datetime.now(timezone.utc),
        )
    )


# -- Objectives ---------------------------------------------------------------
@router.post("/objectives", status_code=201, response_model=ObjectiveCreated)
def create_objective_endpoint(
    body: ObjectiveCreate,
    repo: Repository = Depends(get_repository),
    llm: LLMClient = Depends(get_llm),
) -> ObjectiveCreated:
    try:
        objective = create_objective(body.text)
    except EmptyObjectiveError:
        raise HTTPException(status_code=422, detail=EMPTY_OBJECTIVE_MESSAGE)
    repo.save_objective(objective)
    prefs = _preferences(repo)
    result = IntentInterpreter(llm).interpret(objective, prefs.time_zone)
    if not result.success:
        # Objective stays stored and editable (Req 1.5).
        return ObjectiveCreated(objective=objective, error=result.failure_reason)
    objective = result.objective
    repo.save_objective(objective)
    assert objective.structured_intent is not None
    try:
        plan = PlanningAgent(llm, repo).generate_plan(
            objective.id, objective.structured_intent, prefs
        )
    except PlanGenerationError as exc:
        return ObjectiveCreated(objective=objective, error="; ".join(exc.errors))
    return ObjectiveCreated(objective=repo.get_objective(objective.id) or objective, plan=plan)


@router.get("/objectives", response_model=list[Objective])
def list_objectives(repo: Repository = Depends(get_repository)) -> list[Objective]:
    return repo.list_objectives()


@router.get("/objectives/{objective_id}", response_model=Objective)
def get_objective(objective_id: UUID, repo: Repository = Depends(get_repository)) -> Objective:
    return _objective(repo, objective_id)


# -- Plans --------------------------------------------------------------------
@router.get("/objectives/{objective_id}/plan", response_model=Plan)
def get_plan(
    objective_id: UUID, version: int | None = None, repo: Repository = Depends(get_repository)
) -> Plan:
    _objective(repo, objective_id)
    plan = repo.get_plan(objective_id, version)
    if plan is None:
        raise _not_found("Plan")
    return plan


@router.get("/objectives/{objective_id}/plan/versions", response_model=list[Plan])
def list_plan_versions(
    objective_id: UUID, repo: Repository = Depends(get_repository)
) -> list[Plan]:
    _objective(repo, objective_id)
    return repo.list_plan_versions(objective_id)


@router.put("/objectives/{objective_id}/plan", status_code=201, response_model=Plan)
def edit_plan(
    objective_id: UUID, body: PlanEdit, repo: Repository = Depends(get_repository)
) -> Plan:
    """Validate an edited Plan and store it as a new Plan_Version (Req 3.2, 3.3, 3.6)."""
    obj = _objective(repo, objective_id)
    latest = repo.get_plan(objective_id)
    if latest is None:
        raise _not_found("Plan")
    candidate = Plan(
        objective_id=objective_id,
        version=latest.version + 1,
        objective_statement=body.objective_statement or latest.objective_statement,
        tasks=body.tasks,
        created_at=datetime.now(timezone.utc),
    )
    started = bool(repo.list_tasks(objective_id))
    errors = validate_plan(candidate, require_initial_status=not started)
    new_ids = {t.id for t in candidate.tasks}
    removed_dependents = []
    for old in latest.tasks:
        if old.id in new_ids:
            continue
        deps = dependents_of(candidate, old.id)
        if deps:
            removed_dependents.append(
                {
                    "removed_task_id": str(old.id),
                    "removed_task_title": old.title,
                    "dependents": [d.model_dump(mode="json") for d in deps],
                }
            )
    if errors or removed_dependents:
        message = (
            "Removed Tasks still have dependents; resolve their dependencies before saving."
            if removed_dependents
            else "The edited Plan is not valid."
        )
        raise HTTPException(
            status_code=422,
            detail={
                "message": message,
                "errors": [
                    {"code": e.code, "message": e.message, "task_id": str(e.task_id) if e.task_id else None}
                    for e in errors
                ],
                "removed_task_dependents": removed_dependents,
            },
        )
    repo.append_plan_version(candidate)
    repo.save_objective(obj.model_copy(update={"current_plan_version": candidate.version}))
    return candidate


@router.post("/objectives/{objective_id}/plan/start", response_model=PlanStarted)
def start_plan(
    request: Request, objective_id: UUID, repo: Repository = Depends(get_repository)
) -> PlanStarted:
    """Explicit start: execution targets the latest Plan_Version only (Req 3.5)."""
    obj = _objective(repo, objective_id)
    plan = repo.get_plan(objective_id)  # latest
    if plan is None:
        raise _not_found("Plan")
    existing = {t.id for t in repo.list_tasks(objective_id)}
    for t in plan.tasks:
        if t.id not in existing:
            repo.save_task(objective_id, t)
    if obj.current_plan_version != plan.version:
        repo.save_objective(obj.model_copy(update={"current_plan_version": plan.version}))
    _emit(repo, objective_id, f"Execution started on Plan_Version {plan.version}")
    hook = getattr(request.app.state, "on_plan_start", None)
    if hook is not None:
        hook(objective_id, plan)
    return PlanStarted(
        objective_id=objective_id, plan_version=plan.version, tasks=_objective_tasks(repo, obj)
    )


# -- Tasks --------------------------------------------------------------------
@router.get("/objectives/{objective_id}/tasks", response_model=list[Task])
def list_tasks(objective_id: UUID, repo: Repository = Depends(get_repository)) -> list[Task]:
    return _objective_tasks(repo, _objective(repo, objective_id))


@router.get("/tasks/{task_id}", response_model=Task)
def get_task(task_id: UUID, repo: Repository = Depends(get_repository)) -> Task:
    task = repo.get_task(task_id)
    if task is None:
        raise _not_found("Task")
    return task


@router.get("/tasks/{task_id}/verification-records", response_model=list[VerificationRecord])
def list_verification_records(
    task_id: UUID, repo: Repository = Depends(get_repository)
) -> list[VerificationRecord]:
    return repo.list_verification_records(task_id)


# -- Audit_Records ------------------------------------------------------------
@router.get("/tasks/{task_id}/audit-records", response_model=list[AuditRecord])
def list_task_audit_records(
    task_id: UUID, repo: Repository = Depends(get_repository)
) -> list[AuditRecord]:
    return repo.list_audit_records(task_id)


@router.get("/objectives/{objective_id}/audit-records", response_model=list[AuditRecord])
def list_objective_audit_records(
    objective_id: UUID, repo: Repository = Depends(get_repository)
) -> list[AuditRecord]:
    _objective(repo, objective_id)
    records: list[AuditRecord] = []
    for t in repo.list_tasks(objective_id):
        records.extend(repo.list_audit_records(t.id))
    return sorted(records, key=lambda r: r.created_at)


# -- Blockers -----------------------------------------------------------------
@router.get("/objectives/{objective_id}/blockers", response_model=list[Blocker])
def list_blockers(
    objective_id: UUID,
    include_resolved: bool = False,
    repo: Repository = Depends(get_repository),
) -> list[Blocker]:
    _objective(repo, objective_id)
    out: list[Blocker] = []
    for t in repo.list_tasks(objective_id):
        out.extend(repo.list_blockers(t.id, unresolved_only=not include_resolved))
    return sorted(out, key=lambda b: b.created_at)


@router.post(
    "/objectives/{objective_id}/tasks/{task_id}/blocker-information",
    response_model=BlockerResolutionOut,
)
def supply_blocker_information(
    objective_id: UUID,
    task_id: UUID,
    body: BlockerInformation,
    request: Request,
    repo: Repository = Depends(get_repository),
) -> BlockerResolutionOut:
    _objective(repo, objective_id)
    task = repo.get_task(task_id)
    if task is None:
        raise _not_found("Task")
    result = resolve_blocker(repo, TaskStateMachine(repo), objective_id, task_id, body.information)
    if result.resumed:
        _notify_change(request, objective_id)
    return BlockerResolutionOut(
        resumed=result.resumed, still_missing=result.still_missing, task=result.task
    )


# -- Approvals ----------------------------------------------------------------
@router.get("/approvals", response_model=list[ApprovalRequest])
def list_approvals(
    decision: Literal["pending", "approved", "rejected"] | None = None,
    repo: Repository = Depends(get_repository),
) -> list[ApprovalRequest]:
    return repo.list_approval_requests(decision=decision)


@router.get("/approvals/{request_id}", response_model=ApprovalRequest)
def get_approval(request_id: UUID, repo: Repository = Depends(get_repository)) -> ApprovalRequest:
    req = repo.get_approval_request(request_id)
    if req is None:
        raise _not_found("Approval request")
    return req


@router.post("/approvals/{request_id}/decision", response_model=ApprovalRequest)
def decide_approval(
    request: Request,
    request_id: UUID,
    body: ApprovalDecision,
    repo: Repository = Depends(get_repository),
):
    manager = ApprovalManager(repo)
    try:
        result = manager.decide(request_id, body.decision, body.reason)
    except ApprovalNotFoundError:
        raise _not_found("Approval request")
    except StaleDecisionError as exc:
        # Req 9.7: report the request's current state.
        return JSONResponse(
            status_code=409,
            content={
                "detail": "This Approval Request has already been decided.",
                "current": exc.current.model_dump(mode="json"),
            },
        )
    if result.task_failed and result.task_error is not None:
        # Req 8.9: a rejection fails the awaiting Task.
        objective_id = _objective_of_task(repo, result.request.task_id)
        task = repo.get_task(result.request.task_id)
        if objective_id is not None and task is not None:
            try:
                TaskStateMachine(repo).transition(
                    objective_id, task.id, TaskStatus.FAILED, error=result.task_error
                )
            except InvalidTransitionError:
                pass
    # Resume (approved) or replan (rejected) the Objective's execution.
    objective_id = _objective_of_task(repo, result.request.task_id)
    if objective_id is not None:
        _notify_change(request, objective_id)
    return result.request


# -- Artifacts ----------------------------------------------------------------
@router.get("/objectives/{objective_id}/artifacts", response_model=list[Artifact])
def list_artifacts(
    objective_id: UUID, type: str | None = None, repo: Repository = Depends(get_repository)
) -> list[Artifact]:
    _objective(repo, objective_id)
    return repo.list_artifacts(objective_id, type)


@router.get("/artifacts/{artifact_id}", response_model=Artifact)
def get_artifact(
    artifact_id: UUID, version: int | None = None, repo: Repository = Depends(get_repository)
) -> Artifact:
    art = repo.get_artifact(artifact_id, version)
    if art is None:
        raise _not_found("Artifact")
    return art


@router.get("/artifacts/{artifact_id}/verification-record", response_model=VerificationRecord)
def get_artifact_verification(
    artifact_id: UUID, repo: Repository = Depends(get_repository)
) -> VerificationRecord:
    art = repo.get_artifact(artifact_id)
    if art is None:
        raise _not_found("Artifact")
    rec = repo.get_verification_record(art.verification_record_id) if art.verification_record_id else None
    if rec is None:
        raise _not_found("Verification record")
    return rec


# -- Dashboard (Req 21.6) -----------------------------------------------------
class Dashboard(BaseModel):
    completed_task_count: int
    artifact_count: int
    verification_record_count: int
    resolved_blockers: list[Blocker]
    pending_approval_count: int
    blocked_task_count: int
    demo_mode: bool


@router.get("/dashboard", response_model=Dashboard)
def get_dashboard(
    objective_id: UUID | None = None, repo: Repository = Depends(get_repository)
) -> Dashboard:
    """Final dashboard figures for one Objective, or for all when omitted."""
    objectives = [_objective(repo, objective_id)] if objective_id else repo.list_objectives()
    completed = blocked = artifacts = records = 0
    resolved: list[Blocker] = []
    task_ids: set[UUID] = set()
    for obj in objectives:
        tasks = _objective_tasks(repo, obj)
        task_ids.update(t.id for t in tasks)
        completed += sum(t.task_status is TaskStatus.COMPLETED for t in tasks)
        blocked += sum(t.task_status is TaskStatus.BLOCKED for t in tasks)
        artifacts += repo.count_artifacts(obj.id)
        for t in tasks:
            records += len(repo.list_verification_records(t.id))
            resolved.extend(b for b in repo.list_blockers(t.id) if b.resolved_at is not None)
    pending = [r for r in repo.list_approval_requests(decision="pending") if r.task_id in task_ids]
    return Dashboard(
        completed_task_count=completed,
        artifact_count=artifacts,
        verification_record_count=records,
        resolved_blockers=sorted(resolved, key=lambda b: b.created_at),
        pending_approval_count=len(pending),
        blocked_task_count=blocked,
        demo_mode=_preferences(repo).demo_mode_enabled,
    )


# -- Preferences and Demo_Mode ------------------------------------------------
@router.get("/preferences", response_model=UserPreferences)
def get_preferences(repo: Repository = Depends(get_repository)) -> UserPreferences:
    return _preferences(repo)


@router.put("/preferences", response_model=UserPreferences)
def update_preferences(
    body: PreferencesIn, repo: Repository = Depends(get_repository)
) -> UserPreferences:
    try:
        ZoneInfo(body.time_zone)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise HTTPException(status_code=422, detail="Time zone must be a valid IANA time zone.")
    start, end = body.working_hours
    if not (_HHMM.match(start) and _HHMM.match(end)) or start >= end:
        raise HTTPException(
            status_code=422,
            detail="Working hours must be HH:MM values with the start before the end.",
        )
    prefs = _preferences(repo).model_copy(
        update={"time_zone": body.time_zone, "working_hours": (start, end)}
    )
    repo.save_preferences(prefs)
    return prefs


@router.get("/settings/demo-mode", response_model=DemoModeSetting)
def get_demo_mode(repo: Repository = Depends(get_repository)) -> DemoModeSetting:
    return DemoModeSetting(enabled=_preferences(repo).demo_mode_enabled)


@router.put("/settings/demo-mode", response_model=DemoModeSetting)
def set_demo_mode(
    body: DemoModeSetting, repo: Repository = Depends(get_repository)
) -> DemoModeSetting:
    repo.save_preferences(_preferences(repo).model_copy(update={"demo_mode_enabled": body.enabled}))
    return body
