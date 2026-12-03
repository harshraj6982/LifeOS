"""Verification_Agent: independent re-fetch and comparison.

Requirements: 10.3-10.8, 10.10, 10.11.

Every ``verify_*`` method retrieves ground truth itself (Google_Calendar,
Gmail_Drafts, Document_Store) and never trusts the producing step's in-memory
result (10.7). Each call produces exactly one persisted VerificationRecord with
outcome ``pass`` or ``fail``. A ``fail`` always carries a discrepancy and at least
one suggested alternative (10.8).

If the verification step itself cannot run because of a Tool/store error,
``VerificationToolError`` is raised and NO record is written. That is a distinct
path from a ``fail`` outcome: the Orchestrator sets the Task ``failed`` with the
verification error recorded (10.11), using ``verification_task_error``.
The agent never changes Task_Status.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID, uuid4

from pydantic import ValidationError

from lifeos.agents.research_agent import ResearchResult
from lifeos.models import AgentRole, Artifact, TaskError, VerificationRecord
from lifeos.persistence.repository import NotFoundError, Repository
from lifeos.tools import (
    GMAIL_DRAFTS,
    GOOGLE_CALENDAR,
    ToolAuthorizationError,
    ToolError,
    ToolRegistry,
    call_with_fallback,
)

METHOD_CALENDAR = "calendar_event_refetch"
METHOD_ARTIFACT = "document_store_reread"
METHOD_RESEARCH = "research_artifact_structure"
METHOD_EMAIL_DRAFT = "email_draft_refetch"


class VerificationToolError(Exception):
    """The verification step could not run (Tool/store error). Not a ``fail`` outcome (10.11)."""

    def __init__(self, message: str, method: str, cause: BaseException | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.method = method
        self.cause = cause


def verification_task_error(
    err: VerificationToolError, now: datetime | None = None
) -> TaskError:
    """TaskError the Orchestrator stores when verification could not run (10.11)."""
    return TaskError(
        error_type="VerificationToolError",
        error_message=f"[{err.method}] {err.message}",
        failing_agent=AgentRole.VERIFICATION_AGENT,
        occurred_at=now or datetime.now(timezone.utc),
    )


def _norm_time(value: Any) -> Any:
    """Parse ISO-8601 strings so equivalent instants compare equal; fall back to raw value."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    return value


def _equal(expected: Any, observed: Any, is_time: bool = False) -> bool:
    if is_time:
        a, b = _norm_time(expected), _norm_time(observed)
        if isinstance(a, datetime) and isinstance(b, datetime):
            if (a.tzinfo is None) != (b.tzinfo is None):
                return False
            return a == b
        return a == b
    return expected == observed


class VerificationAgent:
    def __init__(
        self,
        repo: Repository,
        registry: ToolRegistry,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._registry = registry
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # -- calendar (10.3) ------------------------------------------------------

    def verify_calendar_event(
        self,
        task_id: UUID,
        event_id: str,
        expected: dict,
        demo_mode: bool = False,
    ) -> VerificationRecord:
        """Re-fetch the event by ``event_id``; compare title, start, end to ``expected``
        (the approved Action parameters)."""
        fetched, fallback = self._fetch(
            GOOGLE_CALENDAR, "get_event", {"event_id": event_id}, demo_mode, METHOD_CALENDAR
        )
        observed = {k: fetched.get(k) for k in ("event_id", "title", "start", "end")}
        diffs = []
        for field, is_time in (("title", False), ("start", True), ("end", True)):
            if not _equal(expected.get(field), fetched.get(field), is_time):
                diffs.append(
                    f"{field}: expected {expected.get(field)!r}, observed {fetched.get(field)!r}"
                )
        return self._record(
            task_id, METHOD_CALENDAR, observed, diffs, fallback,
            "Recreate the calendar event with the approved title, start and end "
            "(this requires a new approval), or ask the User to adjust the event manually.",
        )

    # -- Artifact save (10.4) -------------------------------------------------

    def verify_artifact_save(
        self,
        task_id: UUID,
        artifact_id: UUID,
        expected_content: str,
        version: int | None = None,
        used_fallback_data: bool = False,
    ) -> VerificationRecord:
        """Read the Artifact from the Document_Store; confirm stored content equals the
        generated content. ``used_fallback_data`` labels the record when the content
        was derived from Fallback_Data."""
        stored = self._read_artifact(artifact_id, version, METHOD_ARTIFACT)
        if stored is None:
            return self._record(
                task_id, METHOD_ARTIFACT,
                {"artifact_id": str(artifact_id), "found": False},
                [f"artifact {artifact_id} was not found in the Document_Store"],
                used_fallback_data,
                "Regenerate and save the Artifact again.",
            )
        observed = {
            "artifact_id": str(stored.id),
            "version": stored.version,
            "content": stored.content,
        }
        diffs = []
        if stored.content != expected_content:
            diffs.append(
                f"stored content differs from generated content "
                f"(stored {len(stored.content)} chars, expected {len(expected_content)} chars)"
            )
        fb = used_fallback_data or any(e.is_fallback_data for e in stored.evidence)
        return self._record(
            task_id, METHOD_ARTIFACT, observed, diffs, fb,
            "Regenerate the Artifact and save it again as a new version.",
        )

    # -- research Artifact (10.5) --------------------------------------------

    def verify_research_artifact(
        self,
        task_id: UUID,
        artifact_id: UUID,
        expected_sections: list[str],
        version: int | None = None,
        used_fallback_data: bool = False,
    ) -> VerificationRecord:
        """Confirm every expected section is present and every factual claim has at
        least one Evidence entry."""
        stored = self._read_artifact(artifact_id, version, METHOD_RESEARCH)
        if stored is None:
            return self._record(
                task_id, METHOD_RESEARCH,
                {"artifact_id": str(artifact_id), "found": False},
                [f"research artifact {artifact_id} was not found in the Document_Store"],
                used_fallback_data,
                "Rerun the research step and save the research Artifact again.",
            )
        try:
            result = ResearchResult.model_validate_json(stored.content)
        except (ValidationError, ValueError) as exc:
            return self._record(
                task_id, METHOD_RESEARCH,
                {"artifact_id": str(stored.id), "version": stored.version, "parsed": False},
                [f"artifact content is not a valid research result: {exc}"],
                used_fallback_data or any(e.is_fallback_data for e in stored.evidence),
                "Rerun the research step to regenerate a structured research Artifact.",
            )

        headings = [s.heading for s in result.sections]
        missing = [h for h in expected_sections if h not in headings]
        unevidenced = [
            c.text for s in result.sections for c in s.claims if not c.evidence
        ]
        diffs = []
        if missing:
            diffs.append(f"missing expected sections: {missing}")
        if unevidenced:
            diffs.append(f"factual claims without Evidence: {unevidenced}")
        observed = {
            "artifact_id": str(stored.id),
            "version": stored.version,
            "sections": headings,
            "claim_count": sum(len(s.claims) for s in result.sections),
            "missing_sections": missing,
            "claims_without_evidence": unevidenced,
        }
        fb = (
            used_fallback_data
            or any(e.is_fallback_data for e in stored.evidence)
            or any(e.is_fallback_data for e in result.evidence)
        )
        return self._record(
            task_id, METHOD_RESEARCH, observed, diffs, fb,
            "Rerun research for the missing sections, and remove or find Evidence for "
            "unsupported claims.",
        )

    # -- email draft (10.6) ---------------------------------------------------

    def verify_email_draft(
        self,
        task_id: UUID,
        draft_id: str,
        expected: dict,
        demo_mode: bool = False,
    ) -> VerificationRecord:
        """Re-fetch the draft by ``draft_id``; compare recipient, subject, body.
        Recipient is read from ``to`` (or ``recipient``)."""
        fetched, fallback = self._fetch(
            GMAIL_DRAFTS, "read_draft", {"draft_id": draft_id}, demo_mode, METHOD_EMAIL_DRAFT
        )
        exp_to = expected.get("to", expected.get("recipient"))
        obs_to = fetched.get("to", fetched.get("recipient"))
        observed = {
            "draft_id": fetched.get("draft_id", draft_id),
            "to": obs_to,
            "subject": fetched.get("subject"),
            "body": fetched.get("body"),
        }
        diffs = []
        for name, exp, obs in (
            ("recipient", exp_to, obs_to),
            ("subject", expected.get("subject"), fetched.get("subject")),
            ("body", expected.get("body"), fetched.get("body")),
        ):
            if exp != obs:
                diffs.append(f"{name}: expected {exp!r}, observed {obs!r}")
        return self._record(
            task_id, METHOD_EMAIL_DRAFT, observed, diffs, fallback,
            "Create the email draft again with the intended recipient, subject and body.",
        )

    # -- helpers --------------------------------------------------------------

    def _fetch(
        self, tool: str, operation: str, params: dict, demo_mode: bool, method: str
    ) -> tuple[dict, bool]:
        try:
            outcome = call_with_fallback(self._registry, tool, operation, params, demo_mode)
        except (ToolError, ToolAuthorizationError) as exc:
            raise VerificationToolError(
                f"{tool}.{operation} failed: {exc}", method, exc
            ) from exc
        except Exception as exc:  # noqa: BLE001 - any adapter error means verification could not run
            raise VerificationToolError(
                f"{tool}.{operation} failed: {exc}", method, exc
            ) from exc
        return outcome.result, outcome.used_fallback_data

    def _read_artifact(
        self, artifact_id: UUID, version: int | None, method: str
    ) -> Artifact | None:
        """None means the store answered and the Artifact is absent (a ``fail``);
        a store error means verification could not run."""
        try:
            return self._repo.get_artifact(artifact_id, version)
        except NotFoundError:
            return None
        except Exception as exc:  # noqa: BLE001
            raise VerificationToolError(
                f"Document_Store read failed: {exc}", method, exc
            ) from exc

    def _record(
        self,
        task_id: UUID,
        method: str,
        observed: dict,
        diffs: list[str],
        used_fallback_data: bool,
        suggestion: str,
    ) -> VerificationRecord:
        failed = bool(diffs)
        record = VerificationRecord(
            id=uuid4(),
            task_id=task_id,
            method=method,
            observed_result=observed,
            outcome="fail" if failed else "pass",
            discrepancy="; ".join(diffs) if failed else None,
            suggested_alternative=suggestion if failed else None,
            used_fallback_data=used_fallback_data,
            created_at=self._clock(),
        )
        try:
            self._repo.add_verification_record(record)
        except Exception as exc:  # noqa: BLE001
            raise VerificationToolError(
                f"could not persist Verification_Record: {exc}", method, exc
            ) from exc
        return record
