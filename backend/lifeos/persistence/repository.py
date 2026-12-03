"""Repository over a RowStore (Requirements 6.x, 12.5, 12.6, 13.x, 17.1, 18.1, 19.x).

Design notes
------------
* Audit_Records are append-only, yet each Action's record accumulates lifecycle
  data (approval decision, result, verification ref, fallback info; Req
  12.2-12.4). ``append_audit_record`` writes the base record when the Action is
  requested. ``append_audit_entry`` appends a lifecycle entry (a patch of the
  lifecycle fields). ``get_audit_record`` / ``list_audit_records`` merge entries
  onto the base record in ``seq`` order on read, so exactly one Audit_Record
  exists per Action and nothing is ever updated or deleted.
* There are intentionally no update/delete methods for Audit_Records,
  Execution_Events, Plan_Versions, Artifact versions or Verification_Records.
* Secrets are redacted at the audit, event and artifact write boundaries.
* Returned models are always fresh copies; mutating them never changes storage.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from lifeos.models import (
    ARTIFACT_TYPES,
    ApprovalRequest,
    Artifact,
    AuditRecord,
    Blocker,
    ExecutionEvent,
    Objective,
    Plan,
    Task,
    UserPreferences,
    VerificationRecord,
)
from lifeos.persistence.crypto import TokenCipher
from lifeos.persistence.stores import DuplicateKeyError, RowStore
from lifeos.redaction import (
    redact_artifact_content,
    redact_audit_record,
    redact_event_payload,
)

DEFAULT_USER = "default"

# Lifecycle fields that may be appended to an Audit_Record after creation.
AUDIT_LIFECYCLE_FIELDS = frozenset(
    {
        "approval_request_id",
        "result",
        "verification_record_id",
        "used_fallback_data",
        "live_failure_before_fallback",
    }
)


class RepositoryError(Exception):
    pass


class InvalidArtifactTypeError(RepositoryError):
    """Artifact ``type`` is not in the declared set (Req 6.2)."""


class VersionConflictError(RepositoryError):
    """Plan/Artifact version already exists or is not newer than the latest."""


class NotFoundError(RepositoryError):
    pass


class AuditEntry(BaseModel):
    """One append-only lifecycle entry for an Audit_Record."""

    id: UUID = Field(default_factory=uuid4)
    audit_record_id: UUID
    fields: dict[str, Any]
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def _dump(model: BaseModel) -> dict:
    return model.model_dump(mode="json")


class Repository:
    def __init__(self, store: RowStore, token_cipher: TokenCipher | None = None):
        self._s = store
        self._cipher = token_cipher

    # -- Objectives ---------------------------------------------------------

    def save_objective(self, objective: Objective) -> None:
        self._s.upsert(
            "objectives",
            {
                "id": objective.id,
                "created_at": objective.created_at,
                "current_plan_version": objective.current_plan_version,
                "payload": _dump(objective),
            },
        )

    def get_objective(self, objective_id: UUID) -> Objective | None:
        row = self._s.get("objectives", (objective_id,))
        return Objective.model_validate(row["payload"]) if row else None

    def list_objectives(self) -> list[Objective]:
        rows = self._s.select("objectives", order_by=("created_at",))
        return [Objective.model_validate(r["payload"]) for r in rows]

    # -- Plan_Versions (append-only) ----------------------------------------

    def append_plan_version(self, plan: Plan) -> None:
        """Insert a new Plan_Version; its version must exceed all stored ones."""
        latest = self.get_plan(plan.objective_id)
        if latest is not None and plan.version <= latest.version:
            raise VersionConflictError(
                f"plan version {plan.version} is not newer than {latest.version}"
            )
        try:
            self._s.insert(
                "plan_versions",
                {
                    "objective_id": plan.objective_id,
                    "version": plan.version,
                    "created_at": plan.created_at,
                    "payload": _dump(plan),
                },
            )
        except DuplicateKeyError as exc:
            raise VersionConflictError(str(exc)) from exc

    def get_plan(self, objective_id: UUID, version: int | None = None) -> Plan | None:
        """Latest Plan_Version when ``version`` is None (Req 3.5)."""
        if version is not None:
            row = self._s.get("plan_versions", (objective_id, version))
        else:
            rows = self._s.select(
                "plan_versions", {"objective_id": objective_id}, ("version",)
            )
            row = rows[-1] if rows else None
        return Plan.model_validate(row["payload"]) if row else None

    def list_plan_versions(self, objective_id: UUID) -> list[Plan]:
        rows = self._s.select("plan_versions", {"objective_id": objective_id}, ("version",))
        return [Plan.model_validate(r["payload"]) for r in rows]

    # -- Task state ---------------------------------------------------------

    def save_task(self, objective_id: UUID, task: Task) -> None:
        self._s.upsert(
            "tasks",
            {
                "id": task.id,
                "objective_id": objective_id,
                "task_status": task.task_status.value,
                "assigned_agent": task.assigned_agent.value,
                "priority": task.priority,
                "deadline": task.deadline,
                "payload": _dump(task),
            },
        )

    def get_task(self, task_id: UUID) -> Task | None:
        row = self._s.get("tasks", (task_id,))
        return Task.model_validate(row["payload"]) if row else None

    def list_tasks(self, objective_id: UUID) -> list[Task]:
        rows = self._s.select("tasks", {"objective_id": objective_id}, ("priority", "id"))
        return [Task.model_validate(r["payload"]) for r in rows]

    # -- Artifacts (append-only versions) -----------------------------------

    def save_artifact(self, artifact: Artifact) -> Artifact:
        """Append an Artifact version after validating ``type`` (Req 6.2) and
        redacting secrets (Req 13.2). Returns the stored (redacted) Artifact."""
        if artifact.type not in ARTIFACT_TYPES:
            raise InvalidArtifactTypeError(f"invalid artifact type {artifact.type!r}")
        stored = Artifact.model_validate(redact_artifact_content(_dump(artifact)))
        try:
            self._s.insert(
                "artifact_versions",
                {
                    "id": stored.id,
                    "version": stored.version,
                    "objective_id": stored.objective_id,
                    "source_task_id": stored.source_task_id,
                    "type": stored.type,
                    "created_at": stored.created_at,
                    "payload": _dump(stored),
                },
            )
        except DuplicateKeyError as exc:
            raise VersionConflictError(
                f"artifact {stored.id} version {stored.version} already exists"
            ) from exc
        return stored

    def get_artifact(self, artifact_id: UUID, version: int | None = None) -> Artifact | None:
        versions = self.list_artifact_versions(artifact_id)
        if version is None:
            return versions[-1] if versions else None
        return next((a for a in versions if a.version == version), None)

    def list_artifact_versions(self, artifact_id: UUID) -> list[Artifact]:
        rows = self._s.select("artifact_versions", {"id": artifact_id}, ("version",))
        return [Artifact.model_validate(r["payload"]) for r in rows]

    def list_artifacts(self, objective_id: UUID, type: str | None = None) -> list[Artifact]:
        """Latest version of each Artifact of an Objective, optionally by type."""
        where: dict[str, Any] = {"objective_id": objective_id}
        if type is not None:
            where["type"] = type
        rows = self._s.select("artifact_versions", where, ("created_at", "id", "version"))
        latest: dict[UUID, Artifact] = {}
        for r in rows:  # ascending version per id, so later rows win
            art = Artifact.model_validate(r["payload"])
            if art.id not in latest or art.version > latest[art.id].version:
                latest[art.id] = art
        return list(latest.values())

    def count_artifacts(self, objective_id: UUID) -> int:
        """Number of distinct Artifacts of an Objective (Req 18.1)."""
        return len(self.list_artifacts(objective_id))

    # -- Approval_Requests --------------------------------------------------

    def save_approval_request(self, request: ApprovalRequest) -> None:
        self._s.upsert(
            "approval_requests",
            {
                "id": request.id,
                "task_id": request.task_id,
                "action_hash": request.action_hash,
                "risk_tier": request.risk_tier.value,
                "decision": request.decision,
                "created_at": request.created_at,
                "payload": _dump(request),
            },
        )

    def get_approval_request(self, request_id: UUID) -> ApprovalRequest | None:
        row = self._s.get("approval_requests", (request_id,))
        return ApprovalRequest.model_validate(row["payload"]) if row else None

    def list_approval_requests(
        self, task_id: UUID | None = None, decision: str | None = None
    ) -> list[ApprovalRequest]:
        where = {k: v for k, v in (("task_id", task_id), ("decision", decision)) if v is not None}
        rows = self._s.select("approval_requests", where, ("created_at", "id"))
        return [ApprovalRequest.model_validate(r["payload"]) for r in rows]

    # -- Audit_Records (append-only; lifecycle entries merged on read) ------

    def append_audit_record(self, record: AuditRecord) -> AuditRecord:
        """Create the single Audit_Record for an Action (Req 12.1)."""
        stored = AuditRecord.model_validate(redact_audit_record(_dump(record)))
        try:
            self._s.insert(
                "audit_records",
                {
                    "id": stored.id,
                    "task_id": stored.task_id,
                    "created_at": stored.created_at,
                    "payload": _dump(stored),
                },
            )
        except DuplicateKeyError as exc:
            raise VersionConflictError(f"audit record {stored.id} already exists") from exc
        return stored

    def append_audit_entry(self, audit_record_id: UUID, **fields: Any) -> AuditEntry:
        """Append lifecycle data (approval decision, result, verification ref,
        fallback info) to an existing Audit_Record without creating a second
        record (Req 12.2-12.4)."""
        unknown = set(fields) - AUDIT_LIFECYCLE_FIELDS
        if unknown:
            raise RepositoryError(f"not lifecycle fields: {sorted(unknown)}")
        if not fields:
            raise RepositoryError("no lifecycle fields given")
        base = self._s.get("audit_records", (audit_record_id,))
        if base is None:
            raise NotFoundError(f"audit record {audit_record_id}")
        plain = {k: _json_value(v) for k, v in fields.items()}
        entry = AuditEntry(audit_record_id=audit_record_id, fields=redact_audit_record(plain))
        # Fail early if the merged record would be invalid.
        AuditRecord.model_validate({**base["payload"], **entry.fields})
        self._s.insert(
            "audit_record_entries",
            {
                "id": entry.id,
                "audit_record_id": audit_record_id,
                "task_id": base["task_id"],
                "created_at": entry.created_at,
                "payload": _dump(entry),
            },
        )
        return entry

    def get_audit_record(self, audit_record_id: UUID) -> AuditRecord | None:
        base = self._s.get("audit_records", (audit_record_id,))
        if base is None:
            return None
        entries = self._s.select(
            "audit_record_entries", {"audit_record_id": audit_record_id}, ("seq",)
        )
        return _merge_audit(base, entries)

    def list_audit_records(self, task_id: UUID) -> list[AuditRecord]:
        """Merged Audit_Records for a Task, oldest first (Req 12.6)."""
        bases = self._s.select("audit_records", {"task_id": task_id}, ("created_at", "id"))
        entries = self._s.select("audit_record_entries", {"task_id": task_id}, ("seq",))
        by_record: dict[UUID, list] = {}
        for e in entries:
            by_record.setdefault(e["audit_record_id"], []).append(e)
        return [_merge_audit(b, by_record.get(b["id"], [])) for b in bases]

    # -- Verification_Records (append-only) ---------------------------------

    def add_verification_record(self, record: VerificationRecord) -> None:
        try:
            self._s.insert(
                "verification_records",
                {
                    "id": record.id,
                    "task_id": record.task_id,
                    "outcome": record.outcome,
                    "created_at": record.created_at,
                    "payload": _dump(record),
                },
            )
        except DuplicateKeyError as exc:
            raise VersionConflictError(str(exc)) from exc

    def get_verification_record(self, record_id: UUID) -> VerificationRecord | None:
        row = self._s.get("verification_records", (record_id,))
        return VerificationRecord.model_validate(row["payload"]) if row else None

    def list_verification_records(self, task_id: UUID) -> list[VerificationRecord]:
        rows = self._s.select("verification_records", {"task_id": task_id}, ("created_at", "id"))
        return [VerificationRecord.model_validate(r["payload"]) for r in rows]

    # -- Blockers -----------------------------------------------------------

    def save_blocker(self, blocker: Blocker) -> None:
        self._s.upsert(
            "blockers",
            {
                "id": blocker.id,
                "task_id": blocker.task_id,
                "created_at": blocker.created_at,
                "resolved_at": blocker.resolved_at,
                "payload": _dump(blocker),
            },
        )

    def list_blockers(self, task_id: UUID, unresolved_only: bool = False) -> list[Blocker]:
        where: dict[str, Any] = {"task_id": task_id}
        if unresolved_only:
            where["resolved_at"] = None
        rows = self._s.select("blockers", where, ("created_at", "id"))
        return [Blocker.model_validate(r["payload"]) for r in rows]

    # -- Execution_Events (append-only) -------------------------------------

    def append_event(self, event: ExecutionEvent) -> ExecutionEvent:
        stored = ExecutionEvent.model_validate(redact_event_payload(_dump(event)))
        try:
            self._s.insert(
                "execution_events",
                {
                    "id": stored.id,
                    "objective_id": stored.objective_id,
                    "task_id": stored.task_id,
                    "occurred_at": stored.occurred_at,
                    "payload": _dump(stored),
                },
            )
        except DuplicateKeyError as exc:
            raise VersionConflictError(f"event {stored.id} already exists") from exc
        return stored

    def list_events(
        self, objective_id: UUID, after_event_id: UUID | None = None
    ) -> list[ExecutionEvent]:
        """Events in insertion order; with ``after_event_id`` only later ones
        (backfill after SSE reconnect, Req 16.5)."""
        rows = self._s.select("execution_events", {"objective_id": objective_id}, ("seq",))
        if after_event_id is not None:
            idx = next((i for i, r in enumerate(rows) if r["id"] == after_event_id), None)
            if idx is None:
                raise NotFoundError(f"event {after_event_id}")
            rows = rows[idx + 1 :]
        return [ExecutionEvent.model_validate(r["payload"]) for r in rows]

    # -- User preferences ---------------------------------------------------

    def save_preferences(self, prefs: UserPreferences, user_id: str = DEFAULT_USER) -> None:
        self._s.upsert("user_preferences", {"user_id": user_id, "payload": _dump(prefs)})

    def get_preferences(self, user_id: str = DEFAULT_USER) -> UserPreferences | None:
        row = self._s.get("user_preferences", (user_id,))
        return UserPreferences.model_validate(row["payload"]) if row else None

    # -- OAuth tokens (encrypted, separate table) ---------------------------

    def _require_cipher(self) -> TokenCipher:
        if self._cipher is None:
            raise RepositoryError("no TokenCipher configured; cannot store OAuth tokens")
        return self._cipher

    def save_oauth_token(
        self, provider: str, token: dict[str, Any], user_id: str = DEFAULT_USER
    ) -> None:
        self._s.upsert(
            "oauth_tokens",
            {
                "user_id": user_id,
                "provider": provider,
                "ciphertext": self._require_cipher().encrypt(token),
                "updated_at": datetime.now(timezone.utc),
            },
        )

    def get_oauth_token(self, provider: str, user_id: str = DEFAULT_USER) -> dict[str, Any] | None:
        row = self._s.get("oauth_tokens", (user_id, provider))
        return self._require_cipher().decrypt(row["ciphertext"]) if row else None


def _json_value(value: Any) -> Any:
    """Convert a lifecycle field value to a JSON-compatible value."""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, BaseModel):
        return _dump(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _merge_audit(base: dict, entries: list[dict]) -> AuditRecord:
    merged = dict(base["payload"])
    for e in sorted(entries, key=lambda r: r["seq"]):
        merged.update(e["payload"]["fields"])
    return AuditRecord.model_validate(merged)


def in_memory_repository(token_cipher: TokenCipher | None = None) -> Repository:
    from lifeos.persistence.stores import InMemoryRowStore

    return Repository(InMemoryRowStore(), token_cipher)


def postgres_repository(dsn: str | None = None, token_cipher: TokenCipher | None = None) -> Repository:
    """Repository on PostgreSQL. ``dsn`` defaults to LIFEOS_DATABASE_URL."""
    from lifeos.config import get_settings
    from lifeos.persistence.stores import PostgresRowStore

    store = PostgresRowStore.connect(dsn or get_settings().database_url)
    return Repository(store, token_cipher)
