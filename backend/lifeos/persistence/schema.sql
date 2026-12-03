-- LifeOS PostgreSQL schema (Requirements 6.x, 12.5, 13.3, 19.x).
-- Idempotent: safe to run repeatedly.
-- Run as the table OWNER / migration role, not as the application role:
--   psql "$LIFEOS_DATABASE_URL" -f schema.sql
-- The application connects as role `lifeos_app`, which only receives the grants
-- at the bottom. Append-only tables get SELECT + INSERT only.

CREATE TABLE IF NOT EXISTS objectives (
    id                    uuid PRIMARY KEY,
    created_at            timestamptz NOT NULL,
    current_plan_version  integer NOT NULL,
    payload               jsonb NOT NULL
);

-- Append-only, keyed by (objective_id, version) (Req 3.3, 6.6).
CREATE TABLE IF NOT EXISTS plan_versions (
    objective_id  uuid NOT NULL,
    version       integer NOT NULL CHECK (version >= 1),
    created_at    timestamptz NOT NULL,
    payload       jsonb NOT NULL,
    PRIMARY KEY (objective_id, version)
);

CREATE TABLE IF NOT EXISTS tasks (
    id              uuid PRIMARY KEY,
    objective_id    uuid NOT NULL,
    task_status     text NOT NULL,
    assigned_agent  text NOT NULL,
    priority        integer NOT NULL,
    deadline        timestamptz,
    payload         jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_objective_idx ON tasks (objective_id);
CREATE INDEX IF NOT EXISTS tasks_status_idx ON tasks (task_status);

-- Append-only: every Artifact version is its own row (Req 6.1, 6.6).
CREATE TABLE IF NOT EXISTS artifact_versions (
    id              uuid NOT NULL,
    version         integer NOT NULL CHECK (version >= 1),
    objective_id    uuid NOT NULL,
    source_task_id  uuid NOT NULL,
    type            text NOT NULL CHECK (type IN (
        'research_document', 'preparation_guide', 'checklist', 'schedule',
        'email_draft', 'agenda', 'task_summary')),
    created_at      timestamptz NOT NULL,
    payload         jsonb NOT NULL,
    PRIMARY KEY (id, version)
);
CREATE INDEX IF NOT EXISTS artifact_versions_objective_type_idx
    ON artifact_versions (objective_id, type);

CREATE TABLE IF NOT EXISTS approval_requests (
    id           uuid PRIMARY KEY,
    task_id      uuid NOT NULL,
    action_hash  text NOT NULL,
    risk_tier    text NOT NULL,
    decision     text NOT NULL,
    created_at   timestamptz NOT NULL,
    payload      jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS approval_requests_task_idx ON approval_requests (task_id);
CREATE INDEX IF NOT EXISTS approval_requests_decision_idx ON approval_requests (decision);

-- Append-only: the row written when the Action is requested (Req 12.1, 12.5).
CREATE TABLE IF NOT EXISTS audit_records (
    id          uuid PRIMARY KEY,
    task_id     uuid NOT NULL,
    created_at  timestamptz NOT NULL,
    payload     jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_records_task_idx ON audit_records (task_id);

-- Append-only lifecycle entries (approval, result, verification ref, fallback
-- info). Merged onto the audit_records row on read, so one Audit_Record exists
-- per Action while nothing is ever updated (Req 12.2-12.5).
CREATE TABLE IF NOT EXISTS audit_record_entries (
    seq              bigserial UNIQUE,
    id               uuid PRIMARY KEY,
    audit_record_id  uuid NOT NULL REFERENCES audit_records (id),
    task_id          uuid NOT NULL,
    created_at       timestamptz NOT NULL,
    payload          jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_record_entries_record_idx
    ON audit_record_entries (audit_record_id, seq);
CREATE INDEX IF NOT EXISTS audit_record_entries_task_idx ON audit_record_entries (task_id);

CREATE TABLE IF NOT EXISTS verification_records (
    id          uuid PRIMARY KEY,
    task_id     uuid NOT NULL,
    outcome     text NOT NULL,
    created_at  timestamptz NOT NULL,
    payload     jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS verification_records_task_idx ON verification_records (task_id);

CREATE TABLE IF NOT EXISTS blockers (
    id           uuid PRIMARY KEY,
    task_id      uuid NOT NULL,
    created_at   timestamptz NOT NULL,
    resolved_at  timestamptz,
    payload      jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS blockers_task_idx ON blockers (task_id);

-- Append-only; ``seq`` supports resume-from-last-event-id (Req 16.5).
CREATE TABLE IF NOT EXISTS execution_events (
    seq           bigserial UNIQUE,
    id            uuid PRIMARY KEY,
    objective_id  uuid NOT NULL,
    task_id       uuid,
    occurred_at   timestamptz NOT NULL,
    payload       jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS execution_events_objective_idx
    ON execution_events (objective_id, seq);

CREATE TABLE IF NOT EXISTS user_preferences (
    user_id  text PRIMARY KEY,
    payload  jsonb NOT NULL
);

-- OAuth tokens: Fernet ciphertext only, separate from Objective/Artifact data
-- (Req 13.3).
CREATE TABLE IF NOT EXISTS oauth_tokens (
    user_id     text NOT NULL,
    provider    text NOT NULL,
    ciphertext  text NOT NULL,
    updated_at  timestamptz NOT NULL,
    PRIMARY KEY (user_id, provider)
);

-- Defense in depth: reject UPDATE/DELETE/TRUNCATE on append-only tables even
-- for the owner role.
CREATE OR REPLACE FUNCTION lifeos_reject_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % rejected', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'plan_versions', 'artifact_versions', 'audit_records',
        'audit_record_entries', 'verification_records', 'execution_events']
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_trigger
            WHERE tgname = t || '_append_only' AND tgrelid = t::regclass
        ) THEN
            EXECUTE format(
                'CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I
                 FOR EACH ROW EXECUTE FUNCTION lifeos_reject_mutation()',
                t || '_append_only', t);
            EXECUTE format(
                'CREATE TRIGGER %I BEFORE TRUNCATE ON %I
                 FOR EACH STATEMENT EXECUTE FUNCTION lifeos_reject_mutation()',
                t || '_no_truncate', t);
        END IF;
    END LOOP;
END $$;

-- Application role: set a password out of band (never in this file).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lifeos_app') THEN
        CREATE ROLE lifeos_app LOGIN;
    END IF;
END $$;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM lifeos_app;

-- Append-only tables: no UPDATE, DELETE or TRUNCATE grants.
GRANT SELECT, INSERT ON
    plan_versions, artifact_versions, audit_records, audit_record_entries,
    verification_records, execution_events
TO lifeos_app;

-- Mutable state tables (no DELETE).
GRANT SELECT, INSERT, UPDATE ON
    objectives, tasks, approval_requests, blockers, user_preferences,
    oauth_tokens
TO lifeos_app;

GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO lifeos_app;
