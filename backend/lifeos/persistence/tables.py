"""Table catalogue shared by the in-memory and PostgreSQL row stores.

Each persisted model maps to one table with a JSONB ``payload`` column holding
the full document plus normalized columns used in WHERE / ORDER BY clauses
(design.md, Persistence Mapping). ``schema.sql`` must declare the same tables
and columns; a test checks the two stay in sync.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TableSpec:
    name: str
    primary_key: tuple[str, ...]
    columns: tuple[str, ...]  # every column the application writes (excl. seq)
    append_only: bool = False  # INSERT/SELECT only; no UPDATE or DELETE ever
    has_seq: bool = False  # database-assigned, monotonically increasing ``seq``
    has_payload: bool = True


TABLES: dict[str, TableSpec] = {
    t.name: t
    for t in (
        TableSpec(
            "objectives",
            ("id",),
            ("id", "created_at", "current_plan_version", "payload"),
        ),
        TableSpec(
            "plan_versions",
            ("objective_id", "version"),
            ("objective_id", "version", "created_at", "payload"),
            append_only=True,
        ),
        TableSpec(
            "tasks",
            ("id",),
            (
                "id",
                "objective_id",
                "task_status",
                "assigned_agent",
                "priority",
                "deadline",
                "payload",
            ),
        ),
        TableSpec(
            "artifact_versions",
            ("id", "version"),
            (
                "id",
                "version",
                "objective_id",
                "source_task_id",
                "type",
                "created_at",
                "payload",
            ),
            append_only=True,
        ),
        TableSpec(
            "approval_requests",
            ("id",),
            (
                "id",
                "task_id",
                "action_hash",
                "risk_tier",
                "decision",
                "created_at",
                "payload",
            ),
        ),
        TableSpec(
            "audit_records",
            ("id",),
            ("id", "task_id", "created_at", "payload"),
            append_only=True,
        ),
        TableSpec(
            "audit_record_entries",
            ("id",),
            ("id", "audit_record_id", "task_id", "created_at", "payload"),
            append_only=True,
            has_seq=True,
        ),
        TableSpec(
            "verification_records",
            ("id",),
            ("id", "task_id", "outcome", "created_at", "payload"),
            append_only=True,
        ),
        TableSpec(
            "blockers",
            ("id",),
            ("id", "task_id", "created_at", "resolved_at", "payload"),
        ),
        TableSpec(
            "execution_events",
            ("id",),
            ("id", "objective_id", "task_id", "occurred_at", "payload"),
            append_only=True,
            has_seq=True,
        ),
        TableSpec(
            "user_preferences",
            ("user_id",),
            ("user_id", "payload"),
        ),
        # Encrypted OAuth tokens live in their own table, never alongside
        # Objective or Artifact data (Req 13.3).
        TableSpec(
            "oauth_tokens",
            ("user_id", "provider"),
            ("user_id", "provider", "ciphertext", "updated_at"),
            has_payload=False,
        ),
    )
}
