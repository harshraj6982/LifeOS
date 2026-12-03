"""Plan validation and diffing (design.md, Planning_Agent / Replanning_Agent).

``validate_plan`` is the single pure validator used for initial generation,
User edits and replanning. ``diff_plans`` and ``dependents_of`` support the
plan diff summary and the Task-removal flow.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

from lifeos.models import AgentRole, Plan, Task, TaskStatus


@dataclass(frozen=True)
class ValidationError:
    """A single plan validation failure."""

    code: str
    message: str
    task_id: UUID | None = None


@dataclass(frozen=True)
class PlanDiff:
    added: list[Task] = field(default_factory=list)
    removed: list[Task] = field(default_factory=list)
    modified: list[Task] = field(default_factory=list)


_REQUIRED_TEXT_FIELDS = ("title", "description", "estimated_effort", "expected_output")


def _schema_errors(exc: PydanticValidationError) -> list[ValidationError]:
    return [
        ValidationError(
            code="schema",
            message=f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}",
        )
        for e in exc.errors()
    ]


def _find_cycle(tasks: list[Task]) -> list[UUID]:
    """Kahn topological sort over known dependency ids.

    Returns the ids of tasks that could not be ordered (members of, or
    downstream of, a cycle). Empty when the graph is acyclic.
    """
    ids = {t.id for t in tasks}
    indegree = {t.id: 0 for t in tasks}
    children: dict[UUID, list[UUID]] = {t.id: [] for t in tasks}
    for t in tasks:
        for dep in set(t.dependencies):
            if dep in ids:
                indegree[t.id] += 1
                children[dep].append(t.id)
    ready = [i for i, d in indegree.items() if d == 0]
    visited = 0
    while ready:
        node = ready.pop()
        visited += 1
        for child in children[node]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if visited == len(tasks):
        return []
    return [i for i, d in indegree.items() if d > 0]


def validate_plan(
    plan: Plan | dict[str, Any],
    *,
    require_initial_status: bool = True,
) -> list[ValidationError]:
    """Validate a candidate Plan. Returns an empty list when the Plan is valid.

    Checks: schema conformance, unique task ids, required fields, valid
    agent roles, dependency references exist (and no self-dependency),
    acyclicity, and (unless ``require_initial_status`` is False, as when
    replanning copies completed Tasks) initial status ``planned``.
    """
    if isinstance(plan, dict):
        try:
            plan = Plan.model_validate(plan)
        except PydanticValidationError as exc:
            return _schema_errors(exc)
    else:
        # Re-validate instances built with model_construct or mutated after creation.
        try:
            plan = Plan.model_validate(plan.model_dump())
        except PydanticValidationError as exc:
            return _schema_errors(exc)

    errors: list[ValidationError] = []
    tasks = plan.tasks

    seen: set[UUID] = set()
    for t in tasks:
        if t.id in seen:
            errors.append(ValidationError("duplicate_id", f"Duplicate task id {t.id}", t.id))
        seen.add(t.id)

    all_ids = seen
    for t in tasks:
        for name in _REQUIRED_TEXT_FIELDS:
            if not getattr(t, name).strip():
                errors.append(
                    ValidationError("missing_field", f"Task '{t.title}': {name} must not be empty", t.id)
                )
        if not isinstance(t.assigned_agent, AgentRole):
            errors.append(ValidationError("invalid_agent", f"Invalid agent role {t.assigned_agent!r}", t.id))
        if require_initial_status and t.task_status != TaskStatus.PLANNED:
            errors.append(
                ValidationError(
                    "invalid_status",
                    f"Task '{t.title}': initial status must be 'planned', got '{t.task_status.value}'",
                    t.id,
                )
            )
        for dep in t.dependencies:
            if dep == t.id:
                errors.append(ValidationError("self_dependency", f"Task '{t.title}' depends on itself", t.id))
            elif dep not in all_ids:
                errors.append(
                    ValidationError(
                        "missing_dependency",
                        f"Task '{t.title}' depends on nonexistent task {dep}",
                        t.id,
                    )
                )

    cyclic = _find_cycle(tasks)
    if cyclic:
        titles = {t.id: t.title for t in tasks}
        names = ", ".join(titles[i] for i in cyclic)
        errors.append(ValidationError("cycle", f"Dependency cycle involving tasks: {names}"))

    return errors


def diff_plans(old: Plan, new: Plan) -> PlanDiff:
    """Classify Tasks by id: added (only in new), removed (only in old, returned
    as the old Task), modified (in both with any differing field)."""
    old_by_id = {t.id: t for t in old.tasks}
    new_by_id = {t.id: t for t in new.tasks}
    added = [t for t in new.tasks if t.id not in old_by_id]
    removed = [t for t in old.tasks if t.id not in new_by_id]
    modified = [t for t in new.tasks if t.id in old_by_id and t != old_by_id[t.id]]
    return PlanDiff(added=added, removed=removed, modified=modified)


def dependents_of(plan: Plan, task_id: UUID, *, transitive: bool = False) -> list[Task]:
    """Tasks in ``plan`` that depend on ``task_id`` (directly, or transitively).

    Used when the User removes a Task: the dependents must be shown and their
    Dependencies resolved before saving (Requirement 3.6).
    """
    found: dict[UUID, Task] = {}
    frontier = {task_id}
    while frontier:
        nxt: set[UUID] = set()
        for t in plan.tasks:
            if t.id not in found and t.id != task_id and frontier & set(t.dependencies):
                found[t.id] = t
                nxt.add(t.id)
        frontier = nxt if transitive else set()
    return [t for t in plan.tasks if t.id in found]
