# Design Document

## Overview

LifeOS converts a natural-language Objective into a verified real-world outcome through a closed loop: **plan, execute, verify, adapt**. The system is organized around a single long-lived backend process (the Orchestrator) that holds structured state for every Objective, Plan, and Task, and drives a set of agent roles (Intent_Interpreter, Planning_Agent, Research_Agent, Execution_Agent, Approval_Manager, Verification_Agent, Replanning_Agent) through a graph-based state machine. A React/Next.js frontend renders six screens (Command_Center, Objective_Workspace, Live_Execution_View, Approval_Center, Artifact_Workspace, Memory_History_View) against this state and streams Execution_Events in near-real time.

The design treats two properties as non-negotiable, because they are the thesis of the product:

1. **No action is "done" without independent verification.** A Task reaches `completed` only when a Verification_Record with outcome `pass` exists, and that record must be produced by re-reading the real system (Google Calendar, Gmail Drafts, Document_Store) rather than trusting the Execution_Agent's own report.
2. **No medium/high-risk action executes without a matching recorded approval for its exact parameters.** Any parameter change invalidates a prior approval.

Everything else in the architecture exists to make those two guarantees cheap to enforce: a single orchestrator owns all state transitions, all Tool calls go through one Execution_Agent code path that records Audit_Records, and all LLM-produced structured data is schema-validated before it can affect state.

### Technology Stack (Assumptions)

The requirements document technology-neutral; the Open Questions section lists the stack as undecided. For this design, the following stack is **assumed** so that the design can be concrete. These are assumptions, not final requirements, and can be swapped without changing the behavioral design:

| Layer | Assumption |
|---|---|
| Frontend | Next.js + React + TypeScript, Tailwind CSS, shadcn/ui, Framer Motion |
| Backend | Python + FastAPI, Pydantic v2 for schema validation |
| Orchestration | A graph-based state machine (e.g. LangGraph-style explicit node/edge graph) implemented in-process, backed by durable persistence rather than a managed workflow service, to keep the MVP deployable as a single service within hackathon time constraints |
| Database | PostgreSQL with JSONB columns for Plan/Task/Artifact documents, plus normalized columns for fields that need indexing/querying (status, timestamps, ids) |
| LLM provider | Any provider with native structured/JSON-mode output (e.g. OpenAI, Anthropic, Google); the design depends only on "an LLM that can be made to emit JSON conforming to a schema, with retry on failure," not on a specific vendor |
| Web search | Any Web_Search provider with a programmatic API; abstracted behind a `WebSearchTool` interface so the provider is swappable |
| Hosting | A single public HTTPS deployment (frontend + backend processes, managed Postgres); exact platform (Vercel/Render/Fly/Railway) is left open and does not affect this design |
| Auth | No-login or shared demo access code for the public judge-facing deployment, consistent with Requirement 22.3 (single User, no personal Google account required in Demo_Mode) |
| Realtime transport | Server-Sent Events (SSE) or WebSocket for streaming Execution_Events to Live_Execution_View; SSE is assumed as the default because it is simpler to implement and sufficient for one-way event streaming |

Where the remaining Open Questions (retry limits, timeout defaults, latency targets) are used as concrete numbers below, they follow the values already stated as initial targets in requirements.md (2 retries, 2-second UI update targets, 180-second demo budget).

## Architecture

### High-Level Components

```mermaid
graph TB
    subgraph Frontend["Frontend (Next.js)"]
        CC[Command_Center]
        OW[Objective_Workspace]
        LEV[Live_Execution_View]
        AC[Approval_Center]
        AW[Artifact_Workspace]
        MHV[Memory_History_View]
    end

    subgraph Backend["Backend (FastAPI)"]
        API[REST API Layer]
        SSE[Event Stream Endpoint]
        ORCH[Orchestrator<br/>graph-based state machine]
        II[Intent_Interpreter]
        PA[Planning_Agent]
        RA[Research_Agent]
        EA[Execution_Agent]
        AM[Approval_Manager]
        VA[Verification_Agent]
        RPA[Replanning_Agent]
        PP[Pretty_Printer /<br/>Schema Validator]
    end

    subgraph External["External Systems"]
        LLM[LLM Provider]
        WS[Web_Search Tool]
        GC[Google_Calendar Tool]
        GD[Gmail_Drafts Tool]
    end

    subgraph Storage["Persistence (PostgreSQL)"]
        DB_OBJ[(Objectives)]
        DB_PLAN[(Plan_Versions)]
        DB_TASK[(Task State)]
        DB_ART[(Artifacts / Document_Store)]
        DB_APR[(Approval_Requests)]
        DB_AUD[(Audit_Records)]
        DB_VER[(Verification_Records)]
        DB_PREF[(User Preferences)]
    end

    CC -->|submit Objective| API
    OW -->|edit/start Plan| API
    AC -->|approve/reject| API
    AW --> API
    MHV --> API
    LEV -.stream.-> SSE

    API --> ORCH
    ORCH --> II --> LLM
    ORCH --> PA --> LLM
    ORCH --> RA --> WS
    ORCH --> EA --> GC
    EA --> GD
    ORCH --> AM
    ORCH --> VA
    VA -.independent re-fetch.-> GC
    VA -.independent re-fetch.-> GD
    VA -.independent re-read.-> DB_ART
    ORCH --> RPA --> LLM

    II --> PP
    PA --> PP
    VA --> PP

    ORCH --> DB_OBJ
    ORCH --> DB_PLAN
    ORCH --> DB_TASK
    EA --> DB_AUD
    AM --> DB_APR
    AM --> DB_AUD
    VA --> DB_VER
    RA --> DB_ART
    ORCH -.emit.-> SSE
```

### Orchestrator as the Single Source of Truth

The Orchestrator is the only component permitted to change Task_Status. Agents (Planning_Agent, Research_Agent, Execution_Agent, Approval_Manager, Verification_Agent, Replanning_Agent) are invoked by the Orchestrator, perform their work, and return a result; the Orchestrator interprets that result against the allowed Task_Status transition table (Requirement 4.2) and persists the new state before taking any further action. This centralization is what makes Requirement 4.7 ("persist and emit an Execution_Event before starting any other Task") straightforward to guarantee: there is exactly one place where state transitions happen, and it is written as a strict state machine rather than scattered ad hoc updates.

Scheduling (Requirement 4.6) is a pure function: given the current Task graph, return a task eligible-set ordered by priority descending, deadline ascending. The Orchestrator calls this function, dispatches the highest eligible Task(s), and waits for results; eligibility itself (4.3, 4.4) is also a pure function over Dependency Task_Statuses.

### Process and Persistence Model

A single backend process hosts the Orchestrator loop. All durable state (Objectives, Plan_Versions, Task state, Approval_Requests, Audit_Records, Verification_Records, Artifacts, User preferences) lives in PostgreSQL (Requirement 19.1). On restart, the Orchestrator rehydrates each in-flight Objective from the database and resumes scheduling; because every Action's result is recorded in its Audit_Record before the Task is advanced, resume logic can check "does this Action already have a recorded result?" before re-issuing it, satisfying Requirement 4.11 without a separate idempotency subsystem.

### Demo Mode

Demo_Mode is a per-deployment (or per-session, for the public judge URL) boolean flag stored with User preferences. Each Tool adapter (Web_Search, Google_Calendar, Gmail_Drafts) is wrapped by a `ToolAdapter` interface with two implementations: a live implementation that calls the real API, and a `FallbackToolAdapter` that returns pre-recorded Fallback_Data. When Demo_Mode is enabled, the Execution_Agent/Research_Agent resolve the adapter from a registry keyed by (tool, demo_mode) rather than branching inline, so the agent logic itself is identical in both modes except for the label attached to the resulting Evidence/Audit_Record (Requirements 5.7, 7.7). If a live call fails and Fallback_Data exists, the failure is recorded first, then the fallback is used (Requirement 7.8) — implemented as a single `call_with_fallback()` helper used by both Tools.

## Components and Interfaces

### Intent_Interpreter

- **Input:** raw Objective text, User time zone.
- **Output:** `StructuredIntent { goal: str, constraints: list[str], deadline: datetime | None, missing_information: list[str] }`.
- **Behavior:** Sends a prompt to the LLM requesting a `StructuredIntent` JSON object; relative dates ("next Thursday") are resolved server-side against the User's configured time zone before being accepted, not left to the LLM's own date arithmetic, to make Requirement 1.4 deterministic and testable.
- **Failure:** on schema validation failure, delegates to the shared retry-then-fail path described under Pretty_Printer/Schema Validator below (Requirement 1.5, 20.2, 20.3).

### Planning_Agent

- **Input:** `StructuredIntent`, stored User preferences.
- **Output:** `Plan { objective_statement: str, tasks: list[Task] }`, where `Task` carries title, description, dependencies (list of Task ids within the same Plan), estimated_effort, priority, deadline, assigned_agent (one of Research_Agent/Execution_Agent/Verification_Agent/Replanning_Agent), task_status (always `planned` at creation), expected_output.
- **Validation:** every generated Plan is run through `validate_plan(plan) -> list[ValidationError]`, a pure function checking (a) JSON-schema conformance, (b) every dependency id exists in the same plan, (c) the dependency graph is acyclic (topological sort). On failure, the agent retries generation up to 2 times (Requirement 2.7); if all retries fail, the errors are surfaced to the User and the Plan is not stored.
- **Output storage:** a successfully validated Plan is stored as `Plan_Version = 1` (Requirement 2.8).

### Replanning_Agent

- Invoked when a Task becomes `blocked` or `failed`. Produces a new `Plan_Version` that revises only Tasks depending (transitively) on the affected Task, while copying every `completed` Task verbatim, including its outputs and Verification_Record reference (Requirement 11.4).
- Runs the same `validate_plan` function as Planning_Agent before the Orchestrator adopts the new version (Requirement 11.6).
- Produces a diff summary (`added: list[Task]`, `removed: list[TaskId]`, `modified: list[Task]`) for the Objective_Workspace to render (Requirement 11.7).

### Research_Agent

- **Input:** Task inputs (topic/query), Demo_Mode flag.
- **Behavior:** calls `WebSearchTool.search(query) -> list[SearchResult]` via the adapter registry described above; for each factual claim drafted into the research result, attaches at least one `Evidence { source_url, source_title, retrieved_at, excerpt }`; claims without supporting Evidence are omitted or explicitly labeled unsupported and excluded from factual sections (Requirement 5.4).
- **Output:** `ResearchResult { sections: list[Section], evidence: list[Evidence], open_questions: list[str] }`, persisted as an Artifact of type "research document".
- **Failure:** a Web_Search error or empty result set is reported to the Orchestrator, which sets Task_Status to `failed` (5.6); the agent itself does not swallow the error.

### Execution_Agent

- **Input:** approved Action (Tool name, operation, parameters) for medium/high-risk Actions; any Action for low-risk operations (no approval gate).
- **Behavior:** a single `execute_action(action) -> ToolResult` entry point used for all Tools. Before calling a Tool, it checks with Approval_Manager whether approval is required and present for this *exact* parameter set (8.7); for Google_Calendar it calls `create_event(title, start, end, timezone)`; for Gmail_Drafts it calls `create_draft(...)` (no send operation exists anywhere in the Gmail_Drafts adapter, by construction — Requirement 7.3).
- **Output:** records the Tool response (including any external id such as `event_id`/`draft_id`) into Task outputs and into a new Audit_Record.
- **Failure handling:** Tool errors are reported to the Orchestrator (→ `failed`); missing/expired credentials produce an authorization error that the Orchestrator turns into `blocked` with a Blocker asking the User to reconnect the Tool (7.5, 7.6).

### Approval_Manager

- **Classification:** `classify_risk(action) -> RiskTier` is a pure function implementing the fixed rule table in Requirement 8.2–8.5: web search / document generation / internal task creation / draft preparation → low; calendar create/modify, personal record modification → medium; send email / purchase / delete / share-private / financial → high; anything unmatched → high (default-deny).
- **Approval identity:** an approval is keyed on a hash of (action type, Tool, full parameter set). If parameters change after approval, the stored approval no longer matches the new hash, so it is treated as invalidated and a new Approval_Request is created automatically (8.8) — this is enforced structurally rather than via a separate "has it changed" check.
- **Gating:** medium/high actions create an `Approval_Request` and the Orchestrator sets Task_Status to `awaiting_approval` (8.6); the Execution_Agent is physically unable to call `execute_action` for such an Action without first calling `Approval_Manager.get_approval(action_hash)` and receiving a non-null, matching, approved record.
- **Non-blocking:** other Tasks not depending on the awaiting Task continue to be scheduled by the Orchestrator's normal eligibility rules (8.10) — no special case needed beyond normal Dependency-based eligibility.
- **MVP exclusions:** Actions classified as "send email," "purchase," or "financial transaction" are rejected by the Execution_Agent at the entry point regardless of approval state (8.11, 11-13 of Glossary's out-of-scope list) — enforced as a static denylist checked before Risk_Tier classification even runs.

### Verification_Agent

- **Principle:** every verification method re-fetches ground truth independently of whatever the Execution_Agent/Research_Agent reported, never trusting the in-memory result of the producing step (10.7).
- **Calendar verification:** re-fetch the event from Google_Calendar by `event_id`; compare title/start/end against the approved Action parameters (10.3).
- **Artifact verification:** re-read the Artifact from the Document_Store by id; compare stored content against the content that was supposed to be written (10.4); for research Artifacts specifically, additionally confirm all expected sections are present and each factual claim has ≥1 Evidence entry (10.5).
- **Email draft verification:** re-fetch the draft from Gmail_Drafts by `draft_id`; compare recipient/subject/body (10.6).
- **Outcome:** always produces exactly one `Verification_Record { method, observed_result, outcome: pass|fail, discrepancy?, suggested_alternative? }`; on `fail`, the Orchestrator sets Task_Status to `failed` (10.8); a Verification_Record id is stored on the Task once `completed` (10.9). If the verification step itself cannot run due to a Tool error, that is a distinct failure path that also sets Task_Status to `failed`, with the verification error (not a fail-outcome Verification_Record) recorded (10.11).

### Pretty_Printer / Schema Validator

- A shared module used by every agent producing LLM output: `parse_structured(raw_llm_output, schema) -> T | ValidationError`, and `print_structured(obj: T) -> str` producing the canonical serialized form.
- Shared retry wrapper: `with_retry(parse_fn, max_retries=2)` used uniformly for StructuredIntent, Plan, and Verification_Record parsing (1.5, 2.7, 20.2, 20.3) so the retry-then-fail behavior is implemented once, not per-agent.
- `print_structured` and `parse_structured` are mutual inverses by construction (Pydantic model → JSON → Pydantic model), which is what Requirement 20.5's round-trip property tests directly.

### Frontend Screens

Each screen is a thin view over backend REST endpoints plus, for Live_Execution_View, an SSE subscription:

| Screen | Primary data | Key behaviors |
|---|---|---|
| Command_Center | Objective list + progress, pending-approval count, blocked-task count | submit Objective (14.1), navigate to Objective_Workspace (14.4) / Approval_Center (14.5) |
| Objective_Workspace | Execution graph, Task list, Blockers, timeline, Audit_Records | render graph/list (15.1–15.4), poll or subscribe for ≤2s status updates (15.5), status shown with icon+text not color-only (15.7) |
| Live_Execution_View | Execution_Event stream | chronological render (16.1), ≤2s display latency (16.3), Fallback_Data labeling (16.4), reconnect + backfill on disconnect (16.5) |
| Approval_Center | Pending + decided Approval_Requests | list/detail (9.1–9.2), approve/reject with Audit_Record write (9.3–9.4), notification ≤2s (9.5), stale-decision rejection (9.7) |
| Artifact_Workspace | Artifacts grouped by Objective | content + Evidence render (17.2), Verification_Record outcome badge (17.3), copy/download (17.4–17.5) |
| Memory_History_View | Past Objectives, preferences | read-only Objective_Workspace reuse (18.2), preference edit form (18.4) |

## Data Models

```python
class TaskStatus(str, Enum):
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    AWAITING_APPROVAL = "awaiting_approval"

ALLOWED_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.PLANNED: {TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED},
    TaskStatus.IN_PROGRESS: {TaskStatus.AWAITING_APPROVAL, TaskStatus.COMPLETED,
                             TaskStatus.FAILED, TaskStatus.BLOCKED},
    TaskStatus.AWAITING_APPROVAL: {TaskStatus.IN_PROGRESS, TaskStatus.FAILED,
                                   TaskStatus.BLOCKED},
    TaskStatus.BLOCKED: {TaskStatus.PLANNED},
    TaskStatus.FAILED: {TaskStatus.PLANNED},
    TaskStatus.COMPLETED: set(),
}

class AgentRole(str, Enum):
    RESEARCH_AGENT = "research_agent"
    EXECUTION_AGENT = "execution_agent"
    VERIFICATION_AGENT = "verification_agent"
    REPLANNING_AGENT = "replanning_agent"

class RiskTier(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

class Task(BaseModel):
    id: UUID
    title: str
    description: str
    dependencies: list[UUID]
    estimated_effort: str
    priority: int
    deadline: datetime | None
    assigned_agent: AgentRole
    task_status: TaskStatus
    expected_output: str
    inputs: dict
    outputs: dict
    execution_permissions: list[str]
    error: TaskError | None = None
    verification_record_id: UUID | None = None

class TaskError(BaseModel):
    error_type: str
    error_message: str
    failing_agent: AgentRole
    occurred_at: datetime
    history: list["TaskError"] = []   # retained across retries (Req 4.10)

class Plan(BaseModel):
    objective_id: UUID
    version: int
    objective_statement: str
    tasks: list[Task]
    created_at: datetime

class Objective(BaseModel):
    id: UUID
    text: str
    created_at: datetime
    structured_intent: StructuredIntent | None
    current_plan_version: int

class StructuredIntent(BaseModel):
    goal: str
    constraints: list[str]
    deadline: datetime | None
    missing_information: list[str]

class Evidence(BaseModel):
    source_url: str
    source_title: str
    retrieved_at: datetime
    excerpt: str
    is_fallback_data: bool = False

class Artifact(BaseModel):
    id: UUID
    objective_id: UUID
    source_task_id: UUID
    type: Literal["research_document", "preparation_guide", "checklist",
                  "schedule", "email_draft", "agenda", "task_summary"]
    title: str
    content: str
    evidence: list[Evidence] = []
    version: int
    created_at: datetime
    verification_record_id: UUID | None = None

class ApprovalRequest(BaseModel):
    id: UUID
    task_id: UUID
    action_hash: str
    action: ActionDescription
    risk_tier: RiskTier
    responsible_agent: AgentRole
    created_at: datetime
    decision: Literal["pending", "approved", "rejected"] = "pending"
    decided_at: datetime | None = None
    decision_reason: str | None = None

class ActionDescription(BaseModel):
    tool: Literal["google_calendar", "gmail_drafts", "web_search", "document_store"]
    operation: str
    parameters: dict

class AuditRecord(BaseModel):
    id: UUID
    task_id: UUID
    requested_action: ActionDescription
    responsible_agent: AgentRole
    approval_request_id: UUID | None
    result: dict | None
    verification_record_id: UUID | None
    used_fallback_data: bool = False
    live_failure_before_fallback: dict | None = None
    created_at: datetime

class VerificationRecord(BaseModel):
    id: UUID
    task_id: UUID
    method: str
    observed_result: dict
    outcome: Literal["pass", "fail"]
    discrepancy: str | None = None
    suggested_alternative: str | None = None
    used_fallback_data: bool = False
    created_at: datetime

class Blocker(BaseModel):
    id: UUID
    task_id: UUID
    missing_information: str
    created_at: datetime
    resolved_at: datetime | None = None

class ExecutionEvent(BaseModel):
    id: UUID
    objective_id: UUID
    task_id: UUID | None
    source: str
    description: str
    is_fallback_data: bool = False
    occurred_at: datetime

class UserPreferences(BaseModel):
    time_zone: str
    working_hours: tuple[str, str]
    demo_mode_enabled: bool = False
```

### Persistence Mapping

Each top-level model above maps to one PostgreSQL table with a JSONB `payload` column holding the full document plus normalized columns for fields used in `WHERE`/`ORDER BY` clauses (`objective_id`, `task_status`, `risk_tier`, `created_at`, `priority`, `deadline`). Plan_Versions are append-only rows keyed by `(objective_id, version)`; Audit_Records and Execution_Events are append-only by table-level convention (no `UPDATE`/`DELETE` grants on those tables at the database role level, enforcing Requirement 12.5 structurally rather than only in application code).

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

The properties below were derived from an acceptance-criteria-by-acceptance-criteria review of requirements.md. Many criteria describe the same underlying pure function exercised from different requirement clauses (for example, Plan-edit validation, dependency-cycle rejection, and replanning validation all route through one `validate_plan` function); those have been consolidated into a single property with multiple "Validates" references rather than duplicated. Criteria that describe UI aesthetics, infrastructure configuration, timing against a live system, or a single scripted end-to-end scenario are intentionally left as unit/integration/smoke tests in the Testing Strategy section instead of properties here.

### Property 1: Objective creation preserves submitted text

For any non-empty, non-whitespace-only string submitted as Objective text, creating an Objective SHALL produce an Objective whose stored text equals the submitted text and whose creation timestamp is set.

**Validates: Requirements 1.1**

### Property 2: Whitespace-only submissions are always rejected

For any string composed entirely of whitespace characters (including the empty string), submitting it as an Objective SHALL be rejected and SHALL NOT create an Objective.

**Validates: Requirements 1.2**

### Property 3: Structured intent parsing round-trips valid LLM output

For any JSON object conforming to the StructuredIntent schema, parsing it SHALL produce a StructuredIntent whose goal, constraints, deadline, and missing_information fields equal the corresponding input fields.

**Validates: Requirements 1.3**

### Property 4: Relative date resolution is timezone-consistent

For any supported relative-date expression and any IANA time zone, resolving the expression against that time zone SHALL produce an absolute datetime whose local calendar date and weekday, when converted back to that time zone, match the intended weekday of the expression.

**Validates: Requirements 1.4**

### Property 5: Accepted Plans always satisfy structural validity

For any candidate Plan object, `validate_plan` SHALL accept the Plan if and only if (a) every Task's `dependencies` list refers only to Task ids present in the same Plan, and (b) the dependency graph is acyclic. This holds identically whether the Plan originates from initial generation, a User edit, or the Replanning_Agent.

**Validates: Requirements 2.4, 2.6, 3.2, 3.4, 3.6, 11.6**

### Property 6: Every Task in an accepted Plan has required fields populated

For any Plan accepted by `validate_plan`, every Task in it SHALL have a non-empty title, description, estimated_effort, priority, expected_output, an assigned_agent that is one of Research_Agent/Execution_Agent/Verification_Agent/Replanning_Agent, and a task_status of `planned`.

**Validates: Requirements 2.1, 2.2, 2.3, 2.5**

### Property 7: Plan_Version history is monotonic and immutable

For any sequence of valid edits applied to a Plan and saved, the stored Plan_Version numbers SHALL be strictly increasing with each save, and every previously stored Plan_Version SHALL remain retrievable with its original content unchanged after later versions are saved.

**Validates: Requirements 3.3, 6.6**

### Property 8: Execution always targets the latest Plan_Version

For any Objective with one or more stored Plan_Versions, starting execution SHALL operate on the Plan_Version with the highest version number among those stored for that Objective.

**Validates: Requirements 3.5**

### Property 9: Task_Status transitions follow only the allowed table

For any current Task_Status and any attempted next Task_Status, the transition SHALL be permitted if and only if the pair appears in the allowed-transition table (Requirement 4.2), regardless of what Task data accompanies the attempt.

**Validates: Requirements 4.2**

### Property 10: Task eligibility and scheduling order are determined solely by dependency and priority state

For any Task graph with an arbitrary dependency structure and an arbitrary assignment of Task_Status to each Task: (a) a Task is eligible for execution if and only if every Task in its `dependencies` list has Task_Status `completed`; (b) among the currently eligible Tasks, the scheduler SHALL start them in descending priority order, breaking ties by ascending deadline; (c) a Task whose dependencies are unaffected by another Task's `blocked` or `awaiting_approval` status remains eligible according to rule (a) regardless of that other Task's status.

**Validates: Requirements 4.3, 4.4, 4.6, 8.10, 11.8**

### Property 11: A started Task receives exactly its declared inputs and permissions

For any Task definition with a declared `inputs` object and `execution_permissions` list, when the Task is dispatched to an agent, the object and list delivered to the agent SHALL be deep-equal to the declared ones, with no additional or missing keys.

**Validates: Requirements 4.5**

### Property 12: Failure capture records complete error information

For any exception or timeout raised during Task execution, the resulting TaskError SHALL have a non-empty error_type, error_message, failing_agent, and occurred_at timestamp matching the raised condition.

**Validates: Requirements 4.9**

### Property 13: Error history is cumulative across retries

For any sequence of Task failures interleaved with resets to `planned`, the Task's error history SHALL contain every prior TaskError in the order it occurred, and no earlier TaskError SHALL be dropped by a later failure or reset.

**Validates: Requirements 4.10**

### Property 14: Resume-after-restart never repeats an Action with a recorded result

For any set of Audit_Records for a Task's Actions, the resume decision SHALL re-issue an Action if and only if no Audit_Record for that exact Action has a non-null `result`.

**Validates: Requirements 4.11**

### Property 15: Every factual research claim carries valid Evidence, and unsupported claims are excluded

For any set of drafted claims and an available Evidence pool, after claim/evidence attachment: every claim placed in a factual section SHALL have at least one associated Evidence entry with a non-empty source_url, source_title, retrieved_at, and excerpt; any claim with no available Evidence SHALL either be omitted or be labeled unsupported and SHALL NOT appear in a factual section.

**Validates: Requirements 5.2, 5.3, 5.4**

### Property 16: Demo_Mode consistently labels fallback-derived data

For any Research_Agent or Execution_Agent operation performed with Demo_Mode enabled and Fallback_Data available for that operation, every resulting Evidence entry or Audit_Record produced SHALL be labeled `is_fallback_data` / `used_fallback_data` equal to true; the same operation performed with Demo_Mode disabled using a live response SHALL be labeled false.

**Validates: Requirements 5.7, 7.7, 10.10**

### Property 17: A live Tool failure is recorded before its fallback is used

For any Tool operation where the live call fails and Fallback_Data exists for that operation, the resulting Audit_Record SHALL contain the live failure details, and the fallback result SHALL only be recorded after the live failure is recorded.

**Validates: Requirements 7.8**

### Property 18: Artifact type validation accepts only declared types

For any value supplied as an Artifact's `type`, storage SHALL accept it if and only if it is one of research document, preparation guide, checklist, schedule, email draft, agenda, or task summary.

**Validates: Requirements 6.2**

### Property 19: Artifact and Plan storage round-trips preserve all fields

For any valid Plan object, serializing it to its stored form and deserializing that stored form SHALL produce a Plan equivalent to the original in every field (including nested Task fields). For any valid Artifact object, including one derived from research with Evidence entries, storing it and reading it back SHALL produce an Artifact equivalent to the original in every field, including its Evidence list.

**Validates: Requirements 6.1, 6.3, 19.3, 19.4, 19.5**

### Property 20: Filtering artifacts, objectives, and audit records by key returns exactly the matching subset

For any set of Artifacts across multiple Objectives and types, filtering by a given objective_id SHALL return exactly the Artifacts with that objective_id, and further filtering by type SHALL return exactly those also matching that type. The same subset-correctness property holds for grouping Artifacts by Objective in the Artifact_Workspace, for retrieving Audit_Records by task_id, and for aggregating an Objective's Artifact count in the Memory_History_View.

**Validates: Requirements 6.5, 12.6, 17.1, 18.1**

### Property 21: Tool call parameters and results are recorded in Task outputs verbatim

For any Tool response, including one with no external identifier and one with an external identifier, the Task outputs recorded after the call SHALL include the response data, and SHALL include the external identifier field exactly when the response contains one.

**Validates: Requirements 7.4**

### Property 22: Risk classification follows the fixed rule table, defaulting to high

For any Action, `classify_risk` SHALL return low if the Action is web search, document generation, internal Task creation, or draft preparation; medium if it is calendar event creation/modification or personal record modification; high if it is send email, purchase, data deletion, sharing private information, or a financial transaction; and high for any Action that does not match one of those categories.

**Validates: Requirements 8.2, 8.3, 8.4, 8.5**

### Property 23: Medium/high-risk Actions always require an Approval_Request, low-risk Actions never do

For any Action, if `classify_risk` returns medium or high, proposing the Action SHALL create exactly one Approval_Request and set the Task_Status to `awaiting_approval`; if it returns low, no Approval_Request SHALL be created.

**Validates: Requirements 8.6**

### Property 24: Execution of a medium/high-risk Action requires an approval matching its exact current parameters

For any medium- or high-risk Action, `execute_action` SHALL proceed if and only if an approved Approval_Request exists whose stored parameter set is identical to the Action's current parameter set; if any parameter differs from what was approved (including after a post-approval change), the prior approval SHALL NOT satisfy this check and a new Approval_Request SHALL be required.

**Validates: Requirements 8.7, 8.8**

### Property 25: Excluded Action kinds are never executable regardless of approval

For any Action classified as sending email, a purchase, or a financial transaction, `execute_action` SHALL refuse to execute it even if a matching approved Approval_Request exists.

**Validates: Requirements 8.11**

### Property 26: Rejecting an Approval_Request always sets failure with the recorded reason

For any pending Approval_Request that the User rejects, with or without a supplied reason, the associated Task_Status SHALL become `failed` and the Audit_Record SHALL store the rejection as the failure reason exactly as supplied (or a default rejection reason when none is supplied).

**Validates: Requirements 8.9, 9.4**

### Property 27: Approval_Center renders all required fields for any request set

For any set of Approval_Requests, pending or already decided, rendering the Approval_Center list SHALL include, for each request, the Task title, Action description, Risk_Tier, responsible agent, creation timestamp, and (for decided requests) the recorded decision.

**Validates: Requirements 9.1, 9.6**

### Property 28: Approval decisions are recorded with timestamp and request identity

For any approve or reject decision applied to a pending Approval_Request, the Audit_Record SHALL store the decision, the decision timestamp, and the Approval_Request identifier.

**Validates: Requirements 9.3**

### Property 29: Deciding a non-pending Approval_Request is always rejected

For any Approval_Request whose decision state is not `pending`, attempting to record a new decision on it SHALL be rejected and SHALL leave its stored state unchanged.

**Validates: Requirements 9.7**

### Property 30: A Task reaches completed if and only if a passing Verification_Record exists for it

For any Task, the Orchestrator SHALL set its Task_Status to `completed` if and only if a Verification_Record with outcome `pass` exists for that Task, and upon doing so SHALL store that Verification_Record's identifier on the Task.

**Validates: Requirements 10.1, 10.2, 10.9**

### Property 31: Verification comparisons produce pass only on exact field match, with populated failure detail otherwise

For any approved calendar Action and any independently re-fetched event, the Verification_Record outcome SHALL be `pass` if and only if title, start time, and end time match exactly; otherwise it SHALL be `fail` with a non-empty discrepancy and suggested_alternative. The same match-or-fail-with-detail property holds for Artifact content comparison (generated vs. stored) and for email draft comparison (recipient, subject, body against the independently re-fetched draft).

**Validates: Requirements 10.3, 10.4, 10.6, 10.8**

### Property 32: Research Artifact verification checks every expected section and per-claim evidence

For any research Artifact, verification SHALL produce outcome `pass` if and only if every expected section is present and every factual claim has at least one associated Evidence entry; a missing section or an unsupported claim SHALL produce outcome `fail`.

**Validates: Requirements 10.5**

### Property 33: Missing required Task input always produces a Blocker naming the gap

For any Task whose declared required inputs are not all present in its actual inputs, the Orchestrator SHALL set Task_Status to `blocked` and create a Blocker whose missing_information lists exactly the missing required fields.

**Validates: Requirements 11.1**

### Property 34: Replanning leaves completed Tasks byte-for-byte unchanged and only alters dependents of the triggering Task

For any Plan with an arbitrary mix of completed, blocked, failed, and planned Tasks and an arbitrary dependency structure, producing a new Plan_Version in response to a blocked or failed Task SHALL leave every Task with Task_Status `completed` unchanged in every field, including outputs and verification_record_id, and SHALL only modify or remove Tasks that transitively depend on the triggering Task.

**Validates: Requirements 11.3, 11.4**

### Property 35: Supplying Blocker information resumes the Task if and only if it satisfies the Blocker

For any Blocker and any supplied information, the blocked Task SHALL transition to `planned` if and only if the supplied information satisfies the Blocker's stated missing_information requirement.

**Validates: Requirements 11.5**

### Property 36: Plan diff summaries correctly classify every Task as added, removed, modified, or unchanged

For any pair of Plan_Versions (old, new), the diff function SHALL classify a Task id as added if and only if it exists only in new, removed if and only if it exists only in old, modified if and only if it exists in both with at least one differing field, and unchanged otherwise — matching a reference set-comparison implementation.

**Validates: Requirements 11.7**

### Property 37: Audit_Record accumulates lifecycle data onto a single record per Action without duplication

For any Action's lifecycle (request, optional approval decision, result, verification), each piece of data SHALL be appended to the one Audit_Record created for that Action's request; no second Audit_Record SHALL be created for the same Action.

**Validates: Requirements 12.1, 12.2, 12.3, 12.4**

### Property 38: Audit_Records reject mutation after creation

For any stored Audit_Record, any attempted update or delete operation against it SHALL be rejected, and the stored record's content SHALL remain unchanged after the attempt.

**Validates: Requirements 12.5**

### Property 39: Secret-shaped values never survive into prompts, logs, events, audit records, or artifacts

For any context object, Tool parameter set, or Tool response containing one or more values matching the Secret pattern — at any depth within a nested structure — the corresponding prompt text, log entry, Execution_Event, Audit_Record, or Artifact produced from it SHALL NOT contain the raw secret value, and SHALL contain the redaction marker in its place.

**Validates: Requirements 13.1, 13.2, 13.4**

### Property 40: Objective progress equals completed-over-total Task count

For any set of Tasks belonging to an Objective with arbitrary Task_Status values, the displayed progress SHALL equal the count of Tasks with status `completed` divided by the total Task count.

**Validates: Requirements 14.2**

### Property 41: Execution graph construction mirrors the Task/Dependency structure

For any Task list with an arbitrary dependency structure, constructing the execution graph SHALL produce exactly one node per Task (showing its current Task_Status) and exactly one edge per Dependency relation, with no extra or missing nodes/edges.

**Validates: Requirements 15.1**

### Property 42: Execution_Event rendering preserves chronological order

For any set of generated Execution_Events with arbitrary occurred_at timestamps, rendering them in the Live_Execution_View SHALL produce a sequence ordered non-decreasingly by occurred_at, matching a reference chronological sort.

**Validates: Requirements 16.1**

### Property 43: Artifact download content is faithful to stored content

For any Artifact, downloading it as a Markdown file SHALL produce file content equal to the Artifact's stored content, and the displayed Verification_Record outcome badge, when present, SHALL equal that Artifact's verification record's outcome field.

**Validates: Requirements 17.3, 17.5**

### Property 44: Parse-print-parse round trip is identity for LLM-facing structured types

For any valid StructuredIntent, Plan, or Verification_Record, printing it to its canonical serialized form, parsing that form, and printing again SHALL yield the same canonical string as the first printing (equivalently, `parse(print(x))` is equivalent to `x`).

**Validates: Requirements 20.1, 20.4, 20.5**

## Property Reflection

The prework above initially identified more granular candidates per acceptance criterion; the following consolidations were made before finalizing the list to avoid redundant tests of the same underlying mechanism:

- **Dependency/cycle validation** (2.4, 2.6, 3.2, 3.4, 3.6, 11.6) is one function, `validate_plan`, invoked identically at generation, edit, and replanning time → **Property 5**.
- **Field-population and agent-role-assignment** (2.1, 2.2, 2.3, 2.5) describe one invariant over any Plan that passes validation → **Property 6**.
- **Version retention** for Plans (3.3) and Artifacts (6.6) follow the identical "later saves never erase earlier versions" shape → **Property 7**.
- **Task eligibility independent of unrelated Tasks' status** (4.3, 4.4, 8.10, 11.8) is one property about the eligibility function, not three → **Property 10**.
- **Fallback-data labeling** across Research (5.7), Execution (7.7), and Verification (10.10) uses the same adapter-selection/labeling mechanism, tested once per producing component within one property statement → **Property 16**.
- **Verification comparison logic** for calendar (10.3), artifact (10.4), and draft (10.6), plus the fail-detail requirement (10.8), share the same match-or-fail-with-detail shape and are stated as one property with three instantiations → **Property 31**.
- **Approval parameter-identity and invalidation-on-change** (8.7, 8.8) are the same hash-based lookup mechanism; a parameter change is just a special case of "parameters don't match" → **Property 24**.
- **Subset/filter correctness** for Artifacts-by-objective-and-type (6.5), Audit_Records-by-task (12.6), Artifact grouping (17.1), and Objective Artifact-count aggregation (18.1) are the same "returns exactly the matching subset/count" shape → **Property 20**.
- **Round-trip storage fidelity** for Plans and Artifacts (6.1, 6.3, 19.3, 19.4, 19.5) is one serialize/deserialize round-trip property applied to two types → **Property 19**.
- **Parse/print round trip** for StructuredIntent, Plan, and Verification_Record (20.1, 20.4, 20.5) is one property applied to three types rather than three separate properties.

No property was found to be strictly implied by another without also narrowing its scope, so no further merges were made beyond what is listed above.

## Error Handling

Error handling in LifeOS follows one rule throughout: **a failure is a Task_Status transition, not an exception that escapes the Orchestrator.** Every agent call is wrapped by the Orchestrator in a handler that catches agent-level exceptions and Tool-level errors and converts them into one of the defined transitions (`failed`, `blocked`, or a retry), so no failure mode can leave a Task in an undefined or stale state.

| Failure | Detection | Resulting state | Recorded detail |
|---|---|---|---|
| Empty/whitespace Objective text | Input validation in Command_Center/API layer | Submission rejected, no Objective created | User-facing message; no persistence |
| Intent_Interpreter produces invalid/unparseable output | Schema validation via Pretty_Printer | Retry up to 2 times, then Objective kept editable | Validation errors shown to User (Req 1.5) |
| Plan fails schema/dependency validation | `validate_plan` | Retry generation up to 2 times (Planning_Agent) or reject edit immediately (User edit) | Validation errors (Req 2.7, 3.4) |
| Task exceeds configured timeout or raises an exception | Orchestrator wraps every agent invocation | `failed` | error_type, error_message, failing_agent, timestamp (Req 4.8, 4.9), appended to error history (4.10) |
| Required Task input missing | Orchestrator checks declared required inputs before dispatch | `blocked` | Blocker with missing_information (Req 11.1) |
| Web_Search error or empty result | Research_Agent catches adapter error | `failed` | error reported to Orchestrator (Req 5.6) |
| Document_Store save failure | Artifact save call | producing Task `failed` | error information stored (Req 6.7) |
| Tool call error (Calendar/Gmail) | Execution_Agent catches adapter error | `failed` | error reported to Orchestrator (Req 7.5) |
| Missing/expired Tool credential | Execution_Agent detects auth error | `blocked` | Blocker asking User to reconnect Tool (Req 7.6) |
| Live Tool call fails but Fallback_Data exists | `call_with_fallback()` helper | Task proceeds using Fallback_Data | live failure recorded in Audit_Record before fallback result (Req 7.8) |
| Approval_Request rejected by User | Approval_Manager records decision | `failed` | rejection reason recorded; Replanning_Agent proposes an alternative (Req 8.9) |
| Verification comparison mismatch | Verification_Agent comparison function | `failed` | Verification_Record outcome `fail` with discrepancy + suggested_alternative (Req 10.8) |
| Verification step itself cannot run (Tool error during verification) | Verification_Agent catches adapter error | `failed` | verification error recorded (distinct from a fail-outcome record) (Req 10.11) |
| Replanning cannot produce a valid Plan_Version | `validate_plan` rejects every candidate | Current Plan_Version retained | failure reason displayed to User (Req 11.9) |
| Decision submitted for a non-pending Approval_Request | Approval_Manager state check | Decision rejected | current Approval_Request state returned to caller (Req 9.7) |
| Process restart mid-execution | Orchestrator startup rehydration | In-flight Tasks resume from persisted state | Actions with a recorded Audit_Record result are not re-issued (Req 4.11) |
| SSE/event stream disconnects | Frontend client | Disconnected indicator shown | missed Execution_Events reloaded on reconnect (Req 16.5) |

All error paths funnel through the same two primitives: `TaskError` (for `failed`) and `Blocker` (for `blocked`), both of which are first-class, persisted data — never log-only or in-memory-only state — so that the Objective_Workspace and Audit_Records can always show the User why a Task is in its current state.

## Testing Strategy

### Unit and Integration Tests

Unit tests cover specific examples, edge cases, and error-path scenarios identified in the Error Handling table above, including:

- Objective submission with empty/whitespace text rejected with the correct message (1.2).
- Intent_Interpreter / Planning_Agent retry-then-surface-errors behavior after exhausting 2 retries (1.5, 2.7).
- First Plan stored as `Plan_Version = 1` (2.8).
- Plan display withholds execution until the User explicitly starts it (3.1).
- Persisted state transition ordering: new state persisted and Execution_Event emitted before any other Task starts (4.7).
- Gmail_Drafts adapter contract test confirming no send-capable method exists on the class (7.3).
- Demo scenario end-to-end smoke test: the exact "job interview next Thursday" Objective produces the five expected Tasks, the portfolio review Task becomes blocked, replanning revises dependents, supplying portfolio links resumes it, and the whole run completes within the 180-second budget excluding think time (21.1–21.8).
- Public deployment smoke tests: HTTPS reachability, Command_Center loads within 5 seconds, demo scenario runnable without a personal Google account (22.1–22.3).
- Config/infrastructure checks: OAuth tokens encrypted at rest and stored separately from Objective/Artifact data (13.3); Secrets excluded from the repository via CI secret-scanning (13.5); exact minimum OAuth scopes requested (13.6); CloudWatch-style notification latency for Approval_Center (≤2s) and Live_Execution_View (≤2s) measured against a running instance (9.5, 16.3); Objective_Workspace status update latency (≤2s) (15.5).
- UI wiring tests: Command_Center navigation to Objective_Workspace/Approval_Center (14.4, 14.5); Task detail panel shows inputs/outputs/error/Verification_Record/Audit_Records on selection (15.6); visual distinction between `completed` and `in_progress` uses an icon/text label in addition to color (15.7); Live_Execution_View reconnect-and-backfill behavior (16.5); Memory_History_View read-only mode and preference-edit persistence (18.2, 18.4).

Unit tests are kept deliberately few relative to property tests: they exist for concrete scenarios and control-flow/retry-count behavior that property tests are not well suited to, not to re-cover input variation that the properties already handle.

### Property-Based Tests

Property-based tests implement the 44 properties in the Correctness Properties section. A Python property-based testing library (**Hypothesis**) is assumed, consistent with the assumed Python/FastAPI backend; each property is implemented as a single Hypothesis test configured for a minimum of 100 examples (`@settings(max_examples=100)`), with custom strategies for domain types (Task, Plan, Action, Evidence, Artifact, etc.) built as Hypothesis `@composite` strategies derived directly from the Pydantic models in Data Models, so that generated values are always schema-valid by construction except where a test deliberately generates invalid structure (e.g., Property 5's cycle/dangling-reference cases, which use a dedicated "possibly-invalid Plan" strategy).

Each test is tagged with a comment referencing its design property, for example:

```python
# Feature: lifeos-core-platform, Property 5: Accepted Plans always satisfy structural validity
@settings(max_examples=100)
@given(plan=possibly_invalid_plan_strategy())
def test_validate_plan_accepts_iff_acyclic_and_resolvable(plan):
    ...
```

External Tools (Google_Calendar, Gmail_Drafts, Web_Search) are mocked for every property test that exercises Execution_Agent or Research_Agent logic (Properties 16, 17, 21, 24, 25, 31), so that 100+ iterations remain fast and free; a small number of integration tests (1–3 examples each, not property-based) separately confirm the real adapters satisfy the same contracts against sandboxed/test accounts where available, or are skipped in favor of Fallback_Data-only verification in the public demo deployment (consistent with Requirement 22.3).

### Why PBT Applies Here

Most of LifeOS's core guarantees — Plan validity, Task_Status transitions, approval-to-execution gating, verification pass/fail determination, serialization round-trips, and filtering/aggregation logic — are pure or near-pure functions over structured data with a large input space (arbitrary Task graphs, arbitrary parameter sets, arbitrary Evidence/claim combinations). These are exactly the conditions where property-based testing finds edge cases that example-based tests would miss. Areas excluded from PBT (UI aesthetics, infrastructure configuration, fixed scripted scenarios, timing against a live system) are called out explicitly in the Property Reflection and Error Handling sections and are covered by unit, integration, or to smoke tests instead.
