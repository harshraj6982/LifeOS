"""Pretty_Printer and structured parser shared by every agent producing LLM output.

Requirements 20.1-20.4: canonical printing, schema-validated parsing, and a
single retry-then-fail wrapper.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError

from lifeos.models import ExecutionEvent

T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")

_FENCE_RE = re.compile(r"^\s*```[a-zA-Z0-9_-]*\s*\n(.*?)\n\s*```\s*$", re.DOTALL)


@dataclass(frozen=True)
class ValidationFailure:
    """One rejected LLM response, suitable for recording as an Execution_Event payload."""

    attempt: int
    schema_name: str
    errors: list[str]
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def payload(self) -> dict:
        return {
            "kind": "validation_failure",
            "attempt": self.attempt,
            "schema": self.schema_name,
            "errors": list(self.errors),
            "occurred_at": self.occurred_at.isoformat(),
        }

    def to_event(
        self, objective_id: UUID, task_id: UUID | None = None, source: str = "Pretty_Printer"
    ) -> ExecutionEvent:
        return ExecutionEvent(
            id=uuid4(),
            objective_id=objective_id,
            task_id=task_id,
            source=source,
            description=json.dumps(self.payload(), sort_keys=True),
            occurred_at=self.occurred_at,
        )


class StructuredParseError(ValueError):
    """A single LLM response did not conform to the expected schema."""

    def __init__(self, schema_name: str, errors: list[str]):
        self.schema_name = schema_name
        self.errors = errors
        super().__init__(f"{schema_name} validation failed: " + "; ".join(errors))


class RetriesExhaustedError(Exception):
    """All attempts produced nonconforming output (Requirement 20.3).

    The caller (Orchestrator) sets the requesting Task to ``failed`` with ``failures``.
    """

    def __init__(self, failures: list[ValidationFailure]):
        self.failures = failures
        last = failures[-1].errors if failures else []
        super().__init__(
            f"Structured output invalid after {len(failures)} attempts: " + "; ".join(last)
        )


def print_structured(obj: BaseModel) -> str:
    """Canonical serialized form: JSON with sorted keys and 2-space indent."""
    return json.dumps(obj.model_dump(mode="json"), sort_keys=True, indent=2, ensure_ascii=False)


def parse_structured(raw_llm_output: str, schema: type[T]) -> T:
    """Parse raw LLM text into ``schema``; raise StructuredParseError on any mismatch."""
    text = raw_llm_output.strip()
    match = _FENCE_RE.match(text)
    if match:
        text = match.group(1)
    try:
        return schema.model_validate_json(text)
    except ValidationError as exc:
        errors = [
            f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}" for e in exc.errors()
        ]
        raise StructuredParseError(schema.__name__, errors) from exc


def with_retry(
    parse_fn: Callable[[int], R],
    max_retries: int = 2,
    on_failure: Callable[[ValidationFailure], None] | None = None,
) -> R:
    """Call ``parse_fn(attempt)`` up to ``1 + max_retries`` times.

    ``parse_fn`` obtains a fresh LLM response and parses it, raising
    StructuredParseError on nonconforming output. Each failure is passed to
    ``on_failure`` (to record as an Execution_Event). If every attempt fails,
    RetriesExhaustedError is raised carrying all failures.
    """
    failures: list[ValidationFailure] = []
    for attempt in range(max_retries + 1):
        try:
            return parse_fn(attempt)
        except StructuredParseError as exc:
            failure = ValidationFailure(attempt, exc.schema_name, exc.errors)
            failures.append(failure)
            if on_failure is not None:
                on_failure(failure)
    raise RetriesExhaustedError(failures)
