"""Intent_Interpreter and Objective creation (Requirements 1.1-1.5)."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from lifeos.llm import LLMClient
from lifeos.models import Objective, StructuredIntent
from lifeos.redaction import redact_prompt
from lifeos.structured import (
    RetriesExhaustedError,
    ValidationFailure,
    parse_structured,
    with_retry,
)

EMPTY_OBJECTIVE_MESSAGE = "An Objective description is required."

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_WD = "|".join(_WEEKDAYS)
_UNIT_DAYS = {"day": 1, "week": 7}
_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}

_REL_RE = re.compile(
    rf"\b(?:(?P<today>today)|(?P<tomorrow>tomorrow)"
    rf"|(?P<mod>next|this)\s+(?P<wd>{_WD})"
    rf"|(?P<nextweek>next\s+week)"
    rf"|in\s+(?P<n>\d+|{'|'.join(_NUM_WORDS)})\s+(?P<unit>day|week)s?"
    rf"|(?:on\s+)?(?P<bare>{_WD}))\b",
    re.IGNORECASE,
)


class EmptyObjectiveError(ValueError):
    def __init__(self) -> None:
        super().__init__(EMPTY_OBJECTIVE_MESSAGE)


def create_objective(text: str, now: datetime | None = None) -> Objective:
    """Req 1.1/1.2: create an Objective with the submitted text and a timestamp."""
    if not isinstance(text, str) or not text.strip():
        raise EmptyObjectiveError()
    return Objective(
        id=uuid4(),
        text=text,
        created_at=now or datetime.now(timezone.utc),
        structured_intent=None,
        current_plan_version=0,
    )


def resolve_relative_date(text: str, now: datetime, time_zone: str) -> date | None:
    """Resolve the first relative date phrase in ``text`` against ``now`` in ``time_zone``.

    Deterministic. "next <weekday>" and bare "<weekday>" mean the first such
    weekday strictly after today; "this <weekday>" is the first on or after today.
    Returns None if no relative date phrase is present.
    """
    today = now.astimezone(ZoneInfo(time_zone)).date()
    m = _REL_RE.search(text)
    if not m:
        return None
    if m.group("today"):
        return today
    if m.group("tomorrow"):
        return today + timedelta(days=1)
    if m.group("nextweek"):
        return today + timedelta(days=7)
    if m.group("n"):
        n = m.group("n").lower()
        count = int(n) if n.isdigit() else _NUM_WORDS[n]
        return today + timedelta(days=count * _UNIT_DAYS[m.group("unit").lower()])
    wd = (m.group("wd") or m.group("bare")).lower()
    delta = (_WEEKDAYS.index(wd) - today.weekday()) % 7
    if (m.group("mod") or "").lower() == "this":
        return today + timedelta(days=delta)
    return today + timedelta(days=delta or 7)


def build_prompt(text: str, now: datetime, time_zone: str) -> str:
    local = now.astimezone(ZoneInfo(time_zone))
    return redact_prompt(
        "Extract a StructuredIntent JSON object with keys goal (string), constraints "
        "(list of strings), deadline (ISO 8601 datetime or null) and missing_information "
        "(list of strings) from the objective below. Respond with JSON only.\n"
        f"Current date: {local.date().isoformat()} ({time_zone})\n"
        f"Objective: {text}"
    )


def _apply_resolved_deadline(
    intent: StructuredIntent, text: str, now: datetime, time_zone: str
) -> StructuredIntent:
    """Req 1.4: override the LLM's date with the server-resolved absolute date."""
    resolved = resolve_relative_date(text, now, time_zone)
    if resolved is None:
        return intent
    tz = ZoneInfo(time_zone)
    tod = intent.deadline.astimezone(tz).timetz().replace(tzinfo=None) if intent.deadline else time(23, 59)
    deadline = datetime.combine(resolved, tod, tzinfo=tz)
    return intent.model_copy(update={"deadline": deadline})


@dataclass
class InterpretResult:
    objective: Objective
    success: bool
    failure_reason: str | None = None
    failures: list[ValidationFailure] = field(default_factory=list)
    editable: bool = True  # Req 1.5: Objective stays editable/resubmittable


class IntentInterpreter:
    def __init__(
        self,
        llm: LLMClient,
        clock: Callable[[], datetime] | None = None,
        max_retries: int = 2,
        on_failure: Callable[[ValidationFailure], None] | None = None,
    ) -> None:
        self._llm = llm
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._max_retries = max_retries
        self._on_failure = on_failure

    def interpret(self, objective: Objective, time_zone: str) -> InterpretResult:
        """Req 1.3-1.5. On failure the Objective is returned unchanged and editable."""
        now = self._clock()
        prompt = build_prompt(objective.text, now, time_zone)
        try:
            intent = with_retry(
                lambda _attempt: parse_structured(self._llm.complete(prompt), StructuredIntent),
                max_retries=self._max_retries,
                on_failure=self._on_failure,
            )
        except RetriesExhaustedError as exc:
            return InterpretResult(objective, False, str(exc), list(exc.failures))
        intent = _apply_resolved_deadline(intent, objective.text, now, time_zone)
        return InterpretResult(
            objective.model_copy(update={"structured_intent": intent}), True, editable=False
        )

    def submit(self, text: str, time_zone: str) -> InterpretResult:
        """Create an Objective (raises EmptyObjectiveError) then interpret it."""
        return self.interpret(create_objective(text, self._clock()), time_zone)

    def resubmit(self, objective: Objective, new_text: str, time_zone: str) -> InterpretResult:
        """Edit the text of a failed Objective and retry, keeping id and created_at."""
        if not new_text.strip():
            raise EmptyObjectiveError()
        return self.interpret(
            objective.model_copy(update={"text": new_text, "structured_intent": None}), time_zone
        )
