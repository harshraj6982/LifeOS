# Implementation Plan: LifeOS Core Platform

## Overview

The design uses concrete Python (Pydantic models, FastAPI, Hypothesis) for the backend and Next.js/TypeScript for the frontend, so no language selection is needed. Work proceeds bottom-up: data models and pure logic first (validation, redaction, parsing), then persistence, the Orchestrator, Tool adapters, the Approval_Manager, agents, the API and event stream, the six frontend screens, and finally deployment and demo wiring. Property-based tests sit next to the code they check. Frontend property tests use fast-check.

## Tasks

- [x] 1. Set up project structure and core data models
  - [x] 1.1 Scaffold backend and frontend projects
    - Create a FastAPI backend package with Pydantic v2, pytest and Hypothesis configured
    - Create a Next.js + TypeScript + Tailwind + shadcn/ui frontend with Vitest and fast-check configured
    - Add environment-based configuration loading (no secrets in the repo) and a `.env.example`
    - _Requirements: 13.5, 19.1_

  - [x] 1.2 Implement shared data models and enums
    - Implement TaskStatus, AgentRole, RiskTier, ALLOWED_TRANSITIONS, Task, TaskError, Plan, Objective, StructuredIntent, Evidence, Artifact, ApprovalRequest, ActionDescription, AuditRecord, VerificationRecord, Blocker, ExecutionEvent, UserPreferences
    - Add Hypothesis `@composite` strategies derived from these models in a shared test-support module
    - _Requirements: 2.2, 4.1, 4.2, 6.1, 6.2, 19.3_

- [x] 2. Implement schema validation, structured parsing and secret redaction
  - [x] 2.1 Implement Pretty_Printer and structured parser
    - Implement `print_structured`, `parse_structured`, and the shared `with_retry(max_retries=2)` wrapper
    - Record each validation failure as an Execution_Event payload and surface the final failure to the caller
    - _Requirements: 20.1, 20.2, 20.3, 20.4_

  - [ ]* 2.2 Write property test for parse-print round trip
    - **Property 44: Parse-print-parse round trip is identity for LLM-facing structured types**
    - **Validates: Requirements 20.1, 20.4, 20.5**

  - [x] 2.3 Implement secret redaction
    - Implement a recursive redactor for nested dicts, lists and strings that replaces Secret patterns with a redaction marker
    - Apply it at the prompt-building, logging, event, audit and artifact write boundaries
    - _Requirements: 13.1, 13.2, 13.4_

  - [ ]* 2.4 Write property test for secret redaction
    - **Property 39: Secret-shaped values never survive into prompts, logs, events, audit records, or artifacts**
    - **Validates: Requirements 13.1, 13.2, 13.4**

- [x] 3. Implement plan validation and diffing
  - [x] 3.1 Implement `validate_plan` and plan diff
    - Check schema conformance, dependency references exist, acyclicity (topological sort), required fields, valid agent roles, initial status `planned`
    - Implement `diff_plans(old, new)` returning added, removed, modified Tasks
    - Implement dependent-task lookup for the Task-removal case
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.2, 3.4, 3.6, 11.6, 11.7_

  - [ ]* 3.2 Write property test for plan structural validity
    - **Property 5: Accepted Plans always satisfy structural validity**
    - **Validates: Requirements 2.4, 2.6, 3.2, 3.4, 3.6, 11.6**

  - [ ]* 3.3 Write property test for required Task fields
    - **Property 6: Every Task in an accepted Plan has required fields populated**
    - **Validates: Requirements 2.1, 2.2, 2.3, 2.5**

  - [ ]* 3.4 Write property test for plan diff
    - **Property 36: Plan diff summaries correctly classify every Task**
    - **Validates: Requirements 11.7**

- [x] 4. Implement persistence layer
  - [x] 4.1 Create PostgreSQL schema and repositories
    - Create tables with JSONB `payload` plus indexed columns for all persisted models
    - Make Plan_Versions and Artifact versions append-only keyed by version
    - Make Audit_Records and Execution_Events append-only with no UPDATE/DELETE grants and no update/delete repository methods
    - Validate Artifact `type` against the declared set on save
    - Store OAuth tokens encrypted in a separate table
    - Add query helpers: artifacts by objective/type, audit records by task, objective Artifact count
    - _Requirements: 6.1, 6.2, 6.3, 6.5, 6.6, 12.5, 12.6, 13.3, 17.1, 18.1, 19.1, 19.2, 19.3_

  - [ ]* 4.2 Write property test for storage round trips
    - **Property 19: Artifact and Plan storage round-trips preserve all fields**
    - **Validates: Requirements 6.1, 6.3, 19.3, 19.4, 19.5**

  - [ ]* 4.3 Write property test for version history
    - **Property 7: Plan_Version history is monotonic and immutable**
    - **Validates: Requirements 3.3, 6.6**

  - [ ]* 4.4 Write property test for audit immutability
    - **Property 38: Audit_Records reject mutation after creation**
    - **Validates: Requirements 12.5**

  - [ ]* 4.5 Write property test for filtering and grouping
    - **Property 20: Filtering artifacts, objectives, and audit records by key returns exactly the matching subset**
    - **Validates: Requirements 6.5, 12.6, 17.1, 18.1**

  - [ ]* 4.6 Write property test for Artifact type validation
    - **Property 18: Artifact type validation accepts only declared types**
    - **Validates: Requirements 6.2**

- [x] 5. Implement the Orchestrator
  - [x] 5.1 Implement the Task state machine and failure capture
    - Enforce ALLOWED_TRANSITIONS as the only way to change Task_Status
    - Persist new state and emit an Execution_Event before any other Task starts
    - On error or timeout set `failed` with TaskError, and retain prior errors in `history` on reset to `planned`
    - _Requirements: 4.1, 4.2, 4.7, 4.8, 4.9, 4.10_

  - [ ]* 5.2 Write property test for allowed transitions
    - **Property 9: Task_Status transitions follow only the allowed table**
    - **Validates: Requirements 4.2**

  - [ ]* 5.3 Write property test for failure capture
    - **Property 12: Failure capture records complete error information**
    - **Validates: Requirements 4.9**

  - [ ]* 5.4 Write property test for error history
    - **Property 13: Error history is cumulative across retries**
    - **Validates: Requirements 4.10**

  - [x] 5.5 Implement scheduler, dispatch and Blocker creation
    - Pure eligibility function (all dependencies `completed`) and priority/deadline ordering
    - Dispatch passes only declared inputs and execution permissions
    - Missing required inputs set `blocked` and create a Blocker listing the missing fields
    - Continue scheduling tasks independent of blocked or awaiting_approval Tasks
    - _Requirements: 4.3, 4.4, 4.5, 4.6, 8.10, 11.1, 11.2, 11.8_

  - [ ]* 5.6 Write property test for eligibility and ordering
    - **Property 10: Task eligibility and scheduling order are determined solely by dependency and priority state**
    - **Validates: Requirements 4.3, 4.4, 4.6, 8.10, 11.8**

  - [ ]* 5.7 Write property test for declared inputs
    - **Property 11: A started Task receives exactly its declared inputs and permissions**
    - **Validates: Requirements 4.5**

  - [ ]* 5.8 Write property test for Blocker creation
    - **Property 33: Missing required Task input always produces a Blocker naming the gap**
    - **Validates: Requirements 11.1**

  - [x] 5.9 Implement restart rehydration and resume
    - Rehydrate in-flight Objectives from the database at startup
    - Re-issue an Action only if no Audit_Record for it has a recorded result
    - _Requirements: 4.11, 19.2_

  - [ ]* 5.10 Write property test for resume behavior
    - **Property 14: Resume-after-restart never repeats an Action with a recorded result**
    - **Validates: Requirements 4.11**

- [x] 6. Implement Tool adapters and Demo_Mode
  - [x] 6.1 Implement adapters, registry and fallback helper
    - Define `ToolAdapter` interface with live and `FallbackToolAdapter` implementations for Web_Search, Google_Calendar, Gmail_Drafts
    - Gmail_Drafts adapter exposes create-draft and read-draft only
    - Registry keyed by (tool, demo_mode); `call_with_fallback()` records the live failure in the Audit_Record before using Fallback_Data and labels results
    - Authorization errors raise a distinct error type used to create Blockers
    - Add Fallback_Data fixtures for search, calendar create/fetch, and Gmail draft create/fetch
    - _Requirements: 5.7, 7.3, 7.6, 7.7, 7.8, 13.6, 21.7_

  - [ ]* 6.2 Write property test for fallback ordering
    - **Property 17: A live Tool failure is recorded before its fallback is used**
    - **Validates: Requirements 7.8**

  - [ ]* 6.3 Write unit test for Gmail_Drafts contract
    - Assert no send-capable method exists on the adapter class
    - _Requirements: 7.3_

- [x] 7. Implement the Approval_Manager
  - [x] 7.1 Implement risk classification and approval workflow
    - `classify_risk` fixed rule table with default high
    - Static denylist for send email, purchase and financial transaction checked before classification
    - Approval identity hash over (action type, Tool, full parameters); creation, decision recording, stale-decision rejection
    - Rejection sets the Task `failed` with the reason and triggers replanning
    - Write decisions to the Audit_Record
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.11, 9.3, 9.4, 9.7_

  - [ ]* 7.2 Write property test for risk classification
    - **Property 22: Risk classification follows the fixed rule table, defaulting to high**
    - **Validates: Requirements 8.2, 8.3, 8.4, 8.5**

  - [ ]* 7.3 Write property test for approval requirement
    - **Property 23: Medium/high-risk Actions always require an Approval_Request, low-risk Actions never do**
    - **Validates: Requirements 8.6**

  - [ ]* 7.4 Write property test for exact-parameter approval
    - **Property 24: Execution of a medium/high-risk Action requires an approval matching its exact current parameters**
    - **Validates: Requirements 8.7, 8.8**

  - [ ]* 7.5 Write property test for excluded Actions
    - **Property 25: Excluded Action kinds are never executable regardless of approval**
    - **Validates: Requirements 8.11**

  - [ ]* 7.6 Write property test for rejection handling
    - **Property 26: Rejecting an Approval_Request always sets failure with the recorded reason**
    - **Validates: Requirements 8.9, 9.4**

  - [ ]* 7.7 Write property test for decision recording
    - **Property 28: Approval decisions are recorded with timestamp and request identity**
    - **Validates: Requirements 9.3**

  - [ ]* 7.8 Write property test for non-pending decisions
    - **Property 29: Deciding a non-pending Approval_Request is always rejected**
    - **Validates: Requirements 9.7**

- [x] 8. Implement agents
  - [x] 8.1 Implement Intent_Interpreter and Objective creation
    - Reject empty or whitespace-only text; create Objective with timestamp
    - Resolve relative dates deterministically server-side in the User's time zone
    - Failure keeps the Objective editable and resubmittable
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5_

  - [ ]* 8.2 Write property test for Objective creation
    - **Property 1: Objective creation preserves submitted text**
    - **Validates: Requirements 1.1**

  - [ ]* 8.3 Write property test for whitespace rejection
    - **Property 2: Whitespace-only submissions are always rejected**
    - **Validates: Requirements 1.2**

  - [ ]* 8.4 Write property test for structured intent parsing
    - **Property 3: Structured intent parsing round-trips valid LLM output**
    - **Validates: Requirements 1.3**

  - [ ]* 8.5 Write property test for date resolution
    - **Property 4: Relative date resolution is timezone-consistent**
    - **Validates: Requirements 1.4**

  - [x] 8.6 Implement Planning_Agent
    - Generate Plans from StructuredIntent and stored User preferences
    - Validate with `validate_plan`, retry up to 2 times, store as Plan_Version 1, surface errors on exhaustion
    - _Requirements: 2.1, 2.7, 2.8, 18.5_

  - [x] 8.7 Implement Research_Agent
    - Query Web_Search through the adapter registry, attach Evidence per claim, omit or label unsupported claims
    - Produce structured ResearchResult stored as a research Artifact; report search errors to the Orchestrator
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 6.3, 6.7_

  - [ ]* 8.8 Write property test for evidence attachment
    - **Property 15: Every factual research claim carries valid Evidence, and unsupported claims are excluded**
    - **Validates: Requirements 5.2, 5.3, 5.4**

  - [x] 8.9 Implement Execution_Agent
    - Single `execute_action` entry point: denylist check, risk/approval gate, adapter call, Audit_Record creation and update, Task output recording with external ids
    - Map Tool errors to `failed` and authorization errors to `blocked` with a reconnect Blocker
    - _Requirements: 7.1, 7.2, 7.4, 7.5, 7.6, 7.7, 8.7, 12.1, 12.2, 12.3_

  - [ ]* 8.10 Write property test for fallback labeling
    - **Property 16: Demo_Mode consistently labels fallback-derived data**
    - **Validates: Requirements 5.7, 7.7, 10.10**

  - [ ]* 8.11 Write property test for Tool output recording
    - **Property 21: Tool call parameters and results are recorded in Task outputs verbatim**
    - **Validates: Requirements 7.4**

  - [ ]* 8.12 Write property test for audit accumulation
    - **Property 37: Audit_Record accumulates lifecycle data onto a single record per Action without duplication**
    - **Validates: Requirements 12.1, 12.2, 12.3, 12.4**

  - [x] 8.13 Implement Verification_Agent
    - Independent re-fetch and comparison for calendar events, Artifact saves, research Artifacts and email drafts
    - Produce VerificationRecord with discrepancy and suggested alternative on failure; label fallback-based records
    - Distinguish verification Tool errors from fail outcomes
    - _Requirements: 10.3, 10.4, 10.5, 10.6, 10.7, 10.8, 10.10, 10.11_

  - [ ]* 8.14 Write property test for verification comparison
    - **Property 31: Verification comparisons produce pass only on exact field match, with populated failure detail otherwise**
    - **Validates: Requirements 10.3, 10.4, 10.6, 10.8**

  - [ ]* 8.15 Write property test for research verification
    - **Property 32: Research Artifact verification checks every expected section and per-claim evidence**
    - **Validates: Requirements 10.5**

  - [x] 8.16 Wire the verification gate into the Orchestrator
    - After an Action or generation step, assign verification; set `completed` only with a passing record and store its id on the Task
    - Add the verification record reference to the Audit_Record
    - _Requirements: 10.1, 10.2, 10.8, 10.9, 10.11, 12.4_

  - [ ]* 8.17 Write property test for the completion gate
    - **Property 30: A Task reaches completed if and only if a passing Verification_Record exists for it**
    - **Validates: Requirements 10.1, 10.2, 10.9**

  - [x] 8.18 Implement Replanning_Agent and Blocker resolution
    - Produce a new Plan_Version for dependents of a blocked or failed Task, copy completed Tasks unchanged, validate before adoption, keep the current version on failure
    - Resume the blocked Task when supplied information satisfies the Blocker
    - _Requirements: 8.9, 11.3, 11.4, 11.5, 11.6, 11.7, 11.9_

  - [ ]* 8.19 Write property test for replanning
    - **Property 34: Replanning leaves completed Tasks unchanged and only alters dependents of the triggering Task**
    - **Validates: Requirements 11.3, 11.4**

  - [ ]* 8.20 Write property test for Blocker resolution
    - **Property 35: Supplying Blocker information resumes the Task if and only if it satisfies the Blocker**
    - **Validates: Requirements 11.5**

- [x] 9. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 10. Implement API, event stream and end-to-end wiring
  - [x] 10.1 Implement REST API
    - Endpoints for Objectives, Plans (view, edit, start), Tasks, Blockers, Approvals (list, decide), Artifacts, Audit_Records, preferences and the Demo_Mode setting
    - Plan edits validated and saved as new Plan_Versions; execution starts on the latest version only after an explicit start call
    - _Requirements: 1.1, 1.2, 3.1, 3.2, 3.3, 3.5, 9.1, 9.2, 9.6, 18.3, 18.4, 21.7_

  - [ ]* 10.2 Write property test for latest-version execution
    - **Property 8: Execution always targets the latest Plan_Version**
    - **Validates: Requirements 3.5**

  - [x] 10.3 Implement SSE Execution_Event stream
    - Emit events only from real Orchestrator, agent or Tool occurrences, with Fallback_Data labels
    - Support resume from last event id for backfill after reconnect
    - _Requirements: 9.5, 15.5, 16.2, 16.3, 16.4, 16.5_

  - [x] 10.4 Wire the Orchestrator, agents and demo scenario
    - Connect Intent_Interpreter, Planning_Agent, scheduler, agents, Approval_Manager and Verification_Agent into one runnable loop
    - Make the interview-preparation scenario produce research, preparation document, calendar schedule (with approval), blocked portfolio review (missing links), replanning, resumption and verification
    - _Requirements: 21.1, 21.2, 21.3, 21.4, 21.5, 21.6_

  - [ ]* 10.5 Write integration tests for the demo scenario and API flows
    - Cover the full scenario in Demo_Mode within the 180 second budget excluding think time
    - Cover persisted-before-emit ordering, retry exhaustion, and Document_Store failure handling
    - _Requirements: 2.7, 2.8, 3.1, 4.7, 6.7, 21.1, 21.2, 21.3, 21.4, 21.5_

- [x] 11. Implement frontend screens
  - [x] 11.1 Build app shell, API client and Demo_Mode indicator
    - Typed API client, SSE hook with disconnect detection, persistent Demo_Mode indicator on every screen, status component using icon plus text
    - _Requirements: 15.7, 16.5, 21.8_

  - [x] 11.2 Build Command_Center
    - Objective input with empty-text error, Objective list with progress, pending-approval and blocked counts, navigation, final dashboard summary
    - _Requirements: 1.2, 14.1, 14.2, 14.3, 14.4, 14.5, 21.6_

  - [ ]* 11.3 Write property test for progress calculation
    - **Property 40: Objective progress equals completed-over-total Task count**
    - **Validates: Requirements 14.2**

  - [x] 11.4 Build Objective_Workspace
    - Plan review and edit, start-execution control, execution graph, Task list, Blockers with input form, timeline, Task detail panel with Audit_Records, plan diff summary
    - _Requirements: 3.1, 3.2, 3.4, 3.6, 11.2, 11.7, 12.6, 15.1, 15.2, 15.3, 15.4, 15.5, 15.6, 15.7_

  - [ ]* 11.5 Write property test for execution graph construction
    - **Property 41: Execution graph construction mirrors the Task/Dependency structure**
    - **Validates: Requirements 15.1**

  - [x] 11.6 Build Live_Execution_View
    - Chronological event list with source agent, Fallback_Data labels, disconnected indicator and backfill
    - _Requirements: 16.1, 16.3, 16.4, 16.5_

  - [ ]* 11.7 Write property test for event ordering
    - **Property 42: Execution_Event rendering preserves chronological order**
    - **Validates: Requirements 16.1**

  - [x] 11.8 Build Approval_Center
    - Pending and decided lists, detail view with full parameters, approve and reject with optional reason, stale-decision message, notification indicator
    - _Requirements: 9.1, 9.2, 9.5, 9.6, 9.7_

  - [ ]* 11.9 Write property test for Approval_Center rendering
    - **Property 27: Approval_Center renders all required fields for any request set**
    - **Validates: Requirements 9.1, 9.6**

  - [x] 11.10 Build Artifact_Workspace
    - Grouping by Objective, type filter, content and Evidence rendering, Verification_Record outcome badge, copy to clipboard, Markdown download
    - _Requirements: 6.4, 6.5, 17.1, 17.2, 17.3, 17.4, 17.5_

  - [ ]* 11.11 Write property test for download and badge
    - **Property 43: Artifact download content is faithful to stored content**
    - **Validates: Requirements 17.3, 17.5**

  - [x] 11.12 Build Memory_History_View
    - Past Objectives with Artifact count, read-only Objective_Workspace, preference editing
    - _Requirements: 18.1, 18.2, 18.3, 18.4_

  - [ ]* 11.13 Write UI wiring tests
    - Navigation, Task detail panel contents, status distinction without color, reconnect backfill, read-only history, preference persistence
    - _Requirements: 14.4, 14.5, 15.6, 15.7, 16.5, 18.2, 18.4_

- [x] 12. Configure deployment and security checks
  - [x] 12.1 Add deployment configuration and security controls
    - HTTPS deployment config for frontend, backend and managed Postgres, Demo_Mode default for the public URL, demo access approach without a personal Google account
    - Minimum Google OAuth scopes (calendar create/read, Gmail draft create/read) and secret scanning in CI
    - _Requirements: 13.3, 13.5, 13.6, 22.1, 22.2, 22.3_

  - [ ]* 12.2 Write smoke tests
    - Check HTTPS reachability, Command_Center load, demo run without Google account, requested OAuth scopes
    - _Requirements: 13.6, 22.1, 22.2, 22.3_

- [x] 13. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties (Hypothesis on the backend, fast-check on the frontend); each runs at least 100 examples
- External Tools are mocked in property tests
- The stack in design.md is an assumption; task wording stays valid if parts are swapped

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1", "2.3", "3.1"] },
    { "id": 3, "tasks": ["2.2", "2.4", "3.2", "3.3", "3.4", "4.1"] },
    { "id": 4, "tasks": ["4.2", "4.3", "4.4", "4.5", "4.6", "5.1", "6.1", "7.1"] },
    { "id": 5, "tasks": ["5.2", "5.3", "5.4", "5.5", "6.2", "6.3", "7.2", "7.3", "7.4", "7.5", "7.6", "7.7", "7.8", "8.1", "8.6", "8.7", "8.9", "8.13", "8.18"] },
    { "id": 6, "tasks": ["5.6", "5.7", "5.8", "5.9", "8.2", "8.3", "8.4", "8.5", "8.8", "8.10", "8.11", "8.12", "8.14", "8.15", "8.19", "8.20"] },
    { "id": 7, "tasks": ["5.10", "8.16"] },
    { "id": 8, "tasks": ["8.17"] },
    { "id": 9, "tasks": ["9"] },
    { "id": 10, "tasks": ["10.1"] },
    { "id": 11, "tasks": ["10.2", "10.3"] },
    { "id": 12, "tasks": ["10.4"] },
    { "id": 13, "tasks": ["10.5", "11.1"] },
    { "id": 14, "tasks": ["11.2", "11.4", "11.6", "11.8", "11.10", "11.12"] },
    { "id": 15, "tasks": ["11.3", "11.5", "11.7", "11.9", "11.11", "11.13"] },
    { "id": 16, "tasks": ["12.1"] },
    { "id": 17, "tasks": ["12.2"] },
    { "id": 18, "tasks": ["13"] }
  ]
}
```
