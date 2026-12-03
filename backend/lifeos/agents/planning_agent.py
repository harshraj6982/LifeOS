"""Planning_Agent (Requirements 2.1, 2.7, 2.8, 18.5).

Generates a Plan from a StructuredIntent and stored User preferences, validates
it with ``validate_plan``, retries up to 2 times, and stores it as Plan_Version 1.
If every attempt fails, the validation errors are surfaced and nothing is stored.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel

from lifeos.llm import LLMClient
from lifeos.models import Plan, StructuredIntent, Task, UserPreferences
from lifeos.persistence.repository import Repository
from lifeos.plan_validation import ValidationError, validate_plan
from lifeos.structured import (
    RetriesExhaustedError,
    StructuredParseError,
    ValidationFailure,
    parse_structured,
    with_retry,
)

INITIAL_PLAN_VERSION = 1
MAX_RETRIES = 2


class PlanDraft(BaseModel):
    """The LLM's output schema; the agent adds objective_id, version and created_at."""

    objective_statement: str
    tasks: list[Task]


class PlanGenerationError(Exception):
    """All generation attempts failed; ``errors`` are shown to the User (Req 2.7)."""

    def __init__(self, errors: list[str], failures: list[ValidationFailure]):
        self.errors = errors
        self.failures = failures
        super().__init__("Plan generation failed: " + "; ".join(errors))


def build_prompt(
    intent: StructuredIntent,
    preferences: UserPreferences | None,
    previous_errors: list[str] | None = None,
) -> str:
    prefs = (
        {
            "time_zone": preferences.time_zone,
            "working_hours": list(preferences.working_hours),
        }
        if preferences
        else None
    )
    parts = [
        "Generate a Plan as JSON with keys 'objective_statement' and 'tasks'.",
        "Each task needs: id (UUID), title, description, dependencies (ids of tasks in this plan, "
        "no cycles), estimated_effort, priority (int), deadline (ISO datetime or null), "
        "assigned_agent (research_agent|execution_agent|verification_agent|replanning_agent), "
        "task_status ('planned'), expected_output, inputs ({}), outputs ({}), "
        "execution_permissions (list of tool names).",
        "Treat the user's preferences as planning constraints: schedule within working hours "
        "and in the stated time zone.",
        "Intent: " + intent.model_dump_json(),
        "User preferences: " + json.dumps(prefs),
    ]
    if previous_errors:
        parts.append("The previous attempt was rejected: " + "; ".join(previous_errors))
    return "\n".join(parts)


class PlanningAgent:
    def __init__(self, llm: LLMClient, repository: Repository, user_id: str | None = None):
        self._llm = llm
        self._repo = repository
        self._user_id = user_id

    def generate_plan(
        self,
        objective_id: UUID,
        intent: StructuredIntent,
        preferences: UserPreferences | None = None,
    ) -> Plan:
        """Generate, validate and store Plan_Version 1; raise PlanGenerationError on exhaustion."""
        if preferences is None:
            preferences = (
                self._repo.get_preferences(self._user_id)
                if self._user_id
                else self._repo.get_preferences()
            )
        last_errors: list[str] = []

        def attempt(_n: int) -> Plan:
            nonlocal last_errors
            raw = self._llm.complete(build_prompt(intent, preferences, last_errors))
            draft = parse_structured(raw, PlanDraft)
            plan = Plan(
                objective_id=objective_id,
                version=INITIAL_PLAN_VERSION,
                objective_statement=draft.objective_statement,
                tasks=draft.tasks,
                created_at=datetime.now(timezone.utc),
            )
            errors = self._check(plan)
            if errors:
                last_errors = errors
                raise StructuredParseError("Plan", errors)
            return plan

        try:
            plan = with_retry(attempt, max_retries=MAX_RETRIES)
        except RetriesExhaustedError as exc:
            raise PlanGenerationError(exc.failures[-1].errors, exc.failures) from exc

        self._repo.append_plan_version(plan)
        objective = self._repo.get_objective(objective_id)
        if objective is not None:
            objective.current_plan_version = INITIAL_PLAN_VERSION
            self._repo.save_objective(objective)
        return plan

    @staticmethod
    def _check(plan: Plan) -> list[str]:
        errs: list[ValidationError] = validate_plan(plan)
        if not plan.tasks:
            return [*(e.message for e in errs), "Plan must contain at least one Task"]
        return [e.message for e in errs]
