"""Replanning_Agent and Blocker resolution (Requirements 8.9, 11.3-11.7, 11.9).

``ReplanningAgent.replan`` revises the dependents of a blocked or failed Task
into a new Plan_Version. Everything outside that set is protected: completed
Tasks (with outputs and verification_record_id), the triggering Task and
unrelated Tasks are copied from persisted state regardless of what the LLM
returned. The candidate is validated before adoption; on failure the current
Plan_Version stays and the reason is returned for display.

``resolve_blocker`` records User-supplied information and resumes a blocked
Task only if every missing item of its Blockers is supplied.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel

from lifeos.llm import LLMClient
from lifeos.models import Blocker, ExecutionEvent, Plan, Task, TaskStatus
from lifeos.orchestrator.scheduler import parse_missing_information
from lifeos.orchestrator.state_machine import TaskStateMachine
from lifeos.persistence.repository import Repository
from lifeos.plan_validation import PlanDiff, dependents_of, diff_plans, validate_plan
from lifeos.structured import (
    RetriesExhaustedError,
    StructuredParseError,
    parse_structured,
    with_retry,
)

MAX_RETRIES = 2
REPLANNING_SOURCE = "replanning_agent"
TRIGGER_STATUSES = (TaskStatus.BLOCKED, TaskStatus.FAILED)


class ReplanDraft(BaseModel):
    """The LLM's output schema: the full revised Task list."""

    objective_statement: str | None = None
    tasks: list[Task]


@dataclass(frozen=True)
class PlanDiffSummary:
    """Added, removed and modified Task titles for display (Req 11.7)."""

    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        def line(label: str, titles: list[str]) -> str:
            return f"{label} ({len(titles)}): " + (", ".join(titles) if titles else "none")

        return "\n".join(
            [line("Added", self.added), line("Removed", self.removed), line("Modified", self.modified)]
        )


def summarize_diff(diff: PlanDiff) -> PlanDiffSummary:
    return PlanDiffSummary(
        added=[t.title for t in diff.added],
        removed=[t.title for t in diff.removed],
        modified=[t.title for t in diff.modified],
    )


@dataclass(frozen=True)
class ReplanResult:
    adopted: bool
    plan: Plan | None = None  # the new Plan_Version when adopted
    current_plan: Plan | None = None  # the Plan_Version in force afterwards
    summary: PlanDiffSummary | None = None
    failure_reason: str | None = None


def build_prompt(
    plan: Plan, trigger: Task, reason: str, dependent_ids: list[UUID], previous_errors: list[str]
) -> str:
    parts = [
        "Revise the Plan after a Task became blocked or failed. Return JSON with key 'tasks' "
        "(and optionally 'objective_statement').",
        f"Triggering Task ({trigger.task_status.value}): {trigger.model_dump_json()}",
        f"Reason: {reason}",
        "You may modify, remove or add only Tasks that depend on the triggering Task; added Tasks "
        "need status 'planned'. All other Tasks are kept unchanged.",
        "Dependents to revise: " + json.dumps([str(i) for i in dependent_ids]),
        "Current Plan: " + plan.model_dump_json(),
    ]
    if previous_errors:
        parts.append("The previous attempt was rejected: " + "; ".join(previous_errors))
    return "\n".join(parts)


class ReplanningAgent:
    def __init__(
        self,
        llm: LLMClient,
        repository: Repository,
        clock: Callable[[], datetime] | None = None,
    ):
        self._llm = llm
        self._repo = repository
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # -- public -------------------------------------------------------------

    def replan(self, objective_id: UUID, trigger_task_id: UUID, reason: str = "") -> ReplanResult:
        """Produce, validate and adopt a new Plan_Version for the dependents of a
        blocked or failed Task. Never raises for generation failures: the current
        Plan_Version is kept and ``failure_reason`` is set (Req 11.9)."""
        current = self._repo.get_plan(objective_id)
        if current is None:
            return self._fail(objective_id, None, "No current Plan_Version exists to revise")

        live = self._live_plan(current)
        trigger = next((t for t in live.tasks if t.id == trigger_task_id), None)
        if trigger is None:
            return self._fail(objective_id, current, f"Task {trigger_task_id} is not in the current Plan")
        if trigger.task_status not in TRIGGER_STATUSES:
            return self._fail(
                objective_id,
                current,
                f"Task '{trigger.title}' is {trigger.task_status.value}; replanning needs a blocked or failed Task",
            )

        dependents = dependents_of(live, trigger_task_id, transitive=True)
        dependent_ids = [t.id for t in dependents]
        last_errors: list[str] = []

        def attempt(_n: int) -> Plan:
            nonlocal last_errors
            raw = self._llm.complete(build_prompt(live, trigger, reason, dependent_ids, last_errors))
            draft = parse_structured(raw, ReplanDraft)
            candidate, errors = self._assemble(live, current, draft, set(dependent_ids))
            if errors:
                last_errors = errors
                raise StructuredParseError("Plan", errors)
            return candidate

        try:
            candidate = with_retry(attempt, max_retries=MAX_RETRIES)
        except RetriesExhaustedError as exc:
            errors = exc.failures[-1].errors
            return self._fail(objective_id, current, "; ".join(errors))

        return self._adopt(objective_id, live, current, candidate)

    # -- internals ----------------------------------------------------------

    def _live_plan(self, current: Plan) -> Plan:
        """The current Plan with each Task replaced by its persisted state, which is
        authoritative for status, outputs and verification_record_id."""
        persisted = {t.id: t for t in self._repo.list_tasks(current.objective_id)}
        return current.model_copy(
            update={"tasks": [persisted.get(t.id, t) for t in current.tasks]}
        )

    def _assemble(
        self, live: Plan, current: Plan, draft: ReplanDraft, dependent_ids: set[UUID]
    ) -> tuple[Plan, list[str]]:
        """Merge the draft into the live Plan: protected Tasks are copied unchanged,
        dependents take the draft's version (status preserved), new Tasks must be planned."""
        live_by_id = {t.id: t for t in live.tasks}
        draft_by_id = {t.id: t for t in draft.tasks}
        errors: list[str] = []
        tasks: list[Task] = []

        for t in live.tasks:
            if t.id not in dependent_ids:
                tasks.append(t)  # completed, trigger and unrelated Tasks stay as they are
            elif t.id in draft_by_id:
                tasks.append(draft_by_id[t.id].model_copy(update={
                    "task_status": t.task_status,
                    "error": t.error,
                    "outputs": t.outputs,
                    "verification_record_id": t.verification_record_id,
                }))
            # a dependent absent from the draft is removed
        for t in draft.tasks:
            if t.id in live_by_id:
                continue
            if t.task_status is not TaskStatus.PLANNED:
                errors.append(f"New Task '{t.title}' must have status 'planned'")
            tasks.append(t)

        candidate = Plan(
            objective_id=live.objective_id,
            version=current.version + 1,
            objective_statement=draft.objective_statement or live.objective_statement,
            tasks=tasks,
            created_at=self._clock(),
        )
        errors.extend(e.message for e in validate_plan(candidate, require_initial_status=False))
        return candidate, errors

    def _adopt(self, objective_id: UUID, live: Plan, current: Plan, candidate: Plan) -> ReplanResult:
        # Final gate before adoption (Req 11.6), independent of the assembly check.
        errors = validate_plan(candidate, require_initial_status=False)
        if errors:
            return self._fail(objective_id, current, "; ".join(e.message for e in errors))
        diff = diff_plans(live, candidate)
        summary = summarize_diff(diff)
        self._repo.append_plan_version(candidate)
        objective = self._repo.get_objective(objective_id)
        if objective is not None:
            self._repo.save_objective(
                objective.model_copy(update={"current_plan_version": candidate.version})
            )
        for t in [*diff.added, *diff.modified]:
            self._repo.save_task(objective_id, t)
        self._event(
            objective_id,
            f"Plan_Version {candidate.version} adopted. " + summary.text.replace("\n", "; "),
        )
        return ReplanResult(True, plan=candidate, current_plan=candidate, summary=summary)

    def _fail(self, objective_id: UUID, current: Plan | None, reason: str) -> ReplanResult:
        self._event(
            objective_id,
            "Replanning failed; keeping current Plan_Version"
            + (f" {current.version}" if current else "")
            + f": {reason}",
        )
        return ReplanResult(False, current_plan=current, failure_reason=reason)

    def _event(self, objective_id: UUID, description: str) -> None:
        self._repo.append_event(
            ExecutionEvent(
                id=uuid4(),
                objective_id=objective_id,
                task_id=None,
                source=REPLANNING_SOURCE,
                description=description,
                occurred_at=self._clock(),
            )
        )


# -- Blocker resolution ------------------------------------------------------


@dataclass(frozen=True)
class BlockerResolution:
    resumed: bool
    task: Task | None = None
    still_missing: list[str] = field(default_factory=list)
    resolved_blockers: list[Blocker] = field(default_factory=list)


def _supplied(value: Any) -> bool:
    return value is not None and not (isinstance(value, str) and not value.strip())


def resolve_blocker(
    repository: Repository,
    state_machine: TaskStateMachine,
    objective_id: UUID,
    task_id: UUID,
    supplied: Mapping[str, Any],
    clock: Callable[[], datetime] | None = None,
) -> BlockerResolution:
    """Resume a blocked Task iff ``supplied`` covers every missing item of its
    unresolved Blockers (Req 11.5). On success the information is recorded in the
    Task's inputs, the Blockers are resolved and the Task is set ``planned`` through
    the state machine. Otherwise nothing changes and the remaining items are returned."""
    now = (clock or (lambda: datetime.now(timezone.utc)))()
    task = repository.get_task(task_id)
    blockers = repository.list_blockers(task_id, unresolved_only=True)
    if task is None or task.task_status is not TaskStatus.BLOCKED or not blockers:
        return BlockerResolution(False, task=task)

    needed: list[str] = []
    for b in blockers:
        for name in parse_missing_information(b.missing_information):
            if name not in needed:
                needed.append(name)
    missing = [n for n in needed if not _supplied(supplied.get(n))]
    if missing:
        return BlockerResolution(False, task=task, still_missing=missing)

    recorded = {n: supplied[n] for n in needed}
    repository.save_task(objective_id, task.model_copy(update={"inputs": {**task.inputs, **recorded}}))
    resolved = [b.model_copy(update={"resolved_at": now}) for b in blockers]
    for b in resolved:
        repository.save_blocker(b)
    updated = state_machine.transition(
        objective_id,
        task_id,
        TaskStatus.PLANNED,
        detail="Blocker resolved; information supplied: " + ", ".join(needed),
    )
    return BlockerResolution(True, task=updated, resolved_blockers=resolved)
