# Requirements Document

## Introduction

LifeOS is an agentic AI personal assistant that turns a natural-language intention into a structured plan and then into verified real-world outcomes. LifeOS coordinates specialized agents, external tools and human approvals through a closed loop: plan, execute, verify, adapt. The product targets students and working professionals and is built for the Kiroween 2026 hackathon (Frankenstein category) by a team of two.

The MVP covers five capabilities: Intent-to-Plan, Autonomous Research, Workspace and Artifact Generation, External Tool Execution, and Closed-Loop Verification. A task counts as completed only when independent evidence confirms the outcome. An attempted action is never treated as a completed action.

The primary demo scenario is "I'm attending a job interview next Thursday. Help me prepare everything." The scenario includes company research, a preparation document, a calendar preparation schedule (with approval), a blocked portfolio review caused by missing links, verification, and a final dashboard. The scenario must run reliably within 3 minutes.

Out of scope for the MVP: autonomous purchasing, unrestricted browser automation, OS control, autonomous email sending, WhatsApp, voice, multi-user collaboration, a mobile app, integrations beyond those listed here, an agent marketplace, and fully autonomous life management.

Decisions that are not finalized (technology stack, LLM provider, hosting, authentication approach) are recorded in the "Assumptions and Open Questions" section at the end of this document. They are not treated as final requirements.

## Glossary

- **LifeOS**: The complete system described in this document, including frontend, backend, orchestration and persistence.
- **User**: The single person who submits Objectives and approves or rejects Actions.
- **Objective**: A goal expressed by the User in natural language, for example "Help me prepare for my job interview."
- **Plan**: A structured, versioned set of Tasks derived from one Objective.
- **Plan_Version**: One immutable revision of a Plan, created on initial generation, User edit, or replanning.
- **Task**: A unit of work in a Plan with the fields title, description, dependencies, estimated effort, priority, deadline, assigned agent, status, expected output, inputs, outputs, and execution permissions.
- **Task_Status**: One of planned, in_progress, completed, failed, blocked, or awaiting_approval.
- **Dependency**: A relation stating that one Task requires another Task to be completed before the first Task starts.
- **Orchestrator**: The graph-based state machine that holds structured state, schedules Tasks, and enforces Task lifecycle rules.
- **Intent_Interpreter**: The agent role that converts an Objective into a structured intent (goal, constraints, deadline, missing information).
- **Planning_Agent**: The agent role that converts a structured intent into a Plan.
- **Research_Agent**: The agent role that gathers information and produces research results with Evidence.
- **Execution_Agent**: The agent role that performs Actions through Tools.
- **Approval_Manager**: The agent role that assigns Risk_Tiers, creates Approval_Requests, and records User decisions.
- **Verification_Agent**: The agent role that independently confirms whether a Task outcome exists in the real world or in LifeOS storage.
- **Replanning_Agent**: The agent role that revises a Plan when a Task fails or becomes blocked.
- **Tool**: An integration through which LifeOS acts. The MVP Tools are Google_Calendar, Gmail_Drafts, Web_Search, and Document_Store.
- **Google_Calendar**: The Tool that creates and reads Google Calendar events.
- **Gmail_Drafts**: The Tool that creates and reads Gmail draft messages. This Tool cannot send email.
- **Web_Search**: The Tool that retrieves web search results and page content.
- **Document_Store**: The internal LifeOS storage for Artifacts.
- **Action**: A single invocation of a Tool with specific parameters.
- **Risk_Tier**: A classification of an Action as low, medium, or high.
- **Approval_Request**: A record asking the User to approve or reject one Action, containing the Action details, Risk_Tier, and responsible agent.
- **Artifact**: A generated document stored in the Document_Store, such as a research document, preparation guide, checklist, schedule, email draft, agenda, or task summary.
- **Evidence**: A source reference (URL, title, retrieval timestamp, and supporting excerpt) that supports a factual claim.
- **Verification_Record**: A record of the check performed by the Verification_Agent, including the method, the observed result, and a pass or fail outcome.
- **Audit_Record**: An immutable log entry for an Action containing the requested action, responsible agent, Tool, parameters, approval, result, and Verification_Record reference.
- **Blocker**: A condition that prevents a Task from proceeding, together with the information the User must supply to remove the condition.
- **Execution_Event**: A real event emitted by the Orchestrator or an agent when something actually happens, such as a status change, Tool call, or verification result.
- **Fallback_Data**: Pre-recorded data used in place of a live Tool response when a live Tool call fails or demo mode is enabled.
- **Demo_Mode**: A configuration in which LifeOS uses Fallback_Data for network operations that are unreliable.
- **Command_Center**: The home screen where the User submits Objectives and sees a summary of activity.
- **Objective_Workspace**: The screen showing the execution graph, Task list, Blockers, and timeline for one Objective.
- **Live_Execution_View**: The screen showing Execution_Events as they occur.
- **Artifact_Workspace**: The screen for browsing and reading Artifacts.
- **Approval_Center**: The screen for reviewing and deciding Approval_Requests.
- **Memory_History_View**: The simplified screen showing past Objectives, Artifacts, and User preferences.
- **Secret**: A password, API key, or OAuth token.

## Requirements

### Requirement 1: Objective Submission

**User Story:** As a user, I want to submit a goal in natural language, so that LifeOS can start working on it without me writing structured instructions.

#### Acceptance Criteria

1. WHEN the User submits non-empty text in the Command_Center, THE LifeOS SHALL create an Objective containing the submitted text and a creation timestamp.
2. IF the User submits empty or whitespace-only text, THEN THE Command_Center SHALL reject the submission and display a message stating that an Objective description is required.
3. WHEN an Objective is created, THE Intent_Interpreter SHALL produce a structured intent containing the goal, constraints, deadline (when stated), and a list of missing information.
4. WHEN the structured intent states a relative date such as "next Thursday", THE Intent_Interpreter SHALL resolve the date to an absolute calendar date using the User's configured time zone.
5. IF the Intent_Interpreter cannot produce a valid structured intent, THEN THE LifeOS SHALL display the failure reason and keep the Objective in a state that allows the User to edit the text and resubmit.

### Requirement 2: Plan Generation

**User Story:** As a user, I want my goal converted into a structured plan, so that I can see exactly what work will be done.

#### Acceptance Criteria

1. WHEN a structured intent is available, THE Planning_Agent SHALL generate a Plan containing an objective statement and at least one Task.
2. THE Planning_Agent SHALL populate every Task with title, description, Dependencies, estimated effort, priority, deadline, assigned agent, Task_Status, and expected output.
3. THE Planning_Agent SHALL set the Task_Status of every newly generated Task to planned.
4. THE Planning_Agent SHALL generate Plans in which each Dependency refers to an existing Task in the same Plan and the Dependency graph contains no cycles.
5. THE Planning_Agent SHALL assign each Task to exactly one agent role from the set Research_Agent, Execution_Agent, Verification_Agent, and Replanning_Agent.
6. THE LifeOS SHALL validate each generated Plan against a defined Plan schema before storing the Plan.
7. IF a generated Plan fails schema validation or contains a Dependency cycle, THEN THE Planning_Agent SHALL retry generation up to 2 times and, if all retries fail, THE LifeOS SHALL display the validation errors to the User.
8. THE LifeOS SHALL store each Plan as Plan_Version 1 on first generation.

### Requirement 3: Plan Review and Editing

**User Story:** As a user, I want to review and edit the plan before anything runs, so that I stay in control of what LifeOS does.

#### Acceptance Criteria

1. WHEN a Plan is generated, THE Objective_Workspace SHALL display the Plan and withhold execution until the User starts execution.
2. WHEN the User edits a Task field, adds a Task, removes a Task, or changes a Dependency, THE LifeOS SHALL validate the edited Plan against the Plan schema.
3. WHEN the User saves a valid edited Plan, THE LifeOS SHALL store the Plan as a new Plan_Version and retain all earlier Plan_Versions.
4. IF an edit creates a Dependency cycle or refers to a nonexistent Task, THEN THE LifeOS SHALL reject the edit and display the reason.
5. WHEN the User starts execution, THE Orchestrator SHALL begin executing the latest Plan_Version.
6. IF the User removes a Task that another Task depends on, THEN THE LifeOS SHALL display the dependent Tasks and require the User to resolve the Dependencies before saving.

### Requirement 4: Orchestration and Task Lifecycle

**User Story:** As a user, I want tasks to run in the right order and under strict rules, so that the system behaves predictably.

#### Acceptance Criteria

1. THE Orchestrator SHALL maintain structured state for every Task containing Task_Status, inputs, outputs, Dependencies, and execution permissions.
2. THE Orchestrator SHALL restrict Task_Status transitions to the following set: planned to in_progress, planned to blocked, in_progress to awaiting_approval, in_progress to completed, in_progress to failed, in_progress to blocked, awaiting_approval to in_progress, awaiting_approval to failed, awaiting_approval to blocked, blocked to planned, and failed to planned.
3. WHEN all Dependencies of a Task have Task_Status completed, THE Orchestrator SHALL make the Task eligible for execution.
4. THE Orchestrator SHALL start a Task only after every Dependency of the Task has Task_Status completed.
5. WHEN a Task enters in_progress, THE Orchestrator SHALL pass to the Task only the inputs and execution permissions declared for the Task.
6. WHEN two or more Tasks are eligible at the same time, THE Orchestrator SHALL start the Tasks in descending priority order, breaking ties by earliest deadline.
7. WHEN a Task_Status changes, THE Orchestrator SHALL persist the new state and emit an Execution_Event before starting any other Task.
8. IF a Task throws an error or exceeds its configured timeout, THEN THE Orchestrator SHALL set the Task_Status to failed.
9. WHEN a Task is set to failed, THE Orchestrator SHALL store the error type, error message, failing agent, and timestamp with the Task.
10. WHERE a failed Task is reset to planned for retry, THE Orchestrator SHALL retain the stored error information from every earlier failure of the Task.
11. IF the process restarts during execution, THEN THE Orchestrator SHALL restore each Task state from persisted storage and resume execution without repeating any Action whose Audit_Record shows a result.

### Requirement 5: Autonomous Research

**User Story:** As a user, I want researched information that I can trust, so that I can rely on facts and check where they came from.

#### Acceptance Criteria

1. WHEN a research Task starts, THE Research_Agent SHALL query the Web_Search Tool and retrieve source content relevant to the Task.
2. THE Research_Agent SHALL attach at least one Evidence entry to every factual claim in a research result.
3. THE Research_Agent SHALL store, for each Evidence entry, the source URL, source title, retrieval timestamp, and supporting excerpt.
4. IF the Research_Agent cannot find Evidence for a claim, THEN THE Research_Agent SHALL omit the claim or label the claim as unsupported and exclude the claim from the factual sections of the research result.
5. THE Research_Agent SHALL produce research results in a structured format with defined sections, a list of Evidence entries, and a list of open questions.
6. IF Web_Search returns an error or no results, THEN THE Research_Agent SHALL report the failure to the Orchestrator and the Orchestrator SHALL set the Task_Status to failed.
7. WHILE Demo_Mode is enabled, THE Research_Agent SHALL use Fallback_Data for Web_Search results and THE LifeOS SHALL label the resulting Evidence entries as Fallback_Data.

### Requirement 6: Artifact Generation and Storage

**User Story:** As a user, I want useful documents produced for me, so that I have ready-to-use materials for my goal.

#### Acceptance Criteria

1. WHEN a Task produces an Artifact, THE Document_Store SHALL save the Artifact with an identifier, type, title, content, source Task identifier, Objective identifier, and creation timestamp.
2. THE LifeOS SHALL support the Artifact types research document, preparation guide, checklist, schedule, email draft, agenda, and task summary.
3. WHEN the Document_Store saves an Artifact derived from research, THE LifeOS SHALL include the associated Evidence entries in the Artifact.
4. WHEN the User opens an Artifact in the Artifact_Workspace, THE Artifact_Workspace SHALL render the Artifact content in a readable format with a visible list of source references.
5. THE Artifact_Workspace SHALL list all Artifacts for an Objective and allow filtering by Artifact type.
6. WHEN an Artifact is regenerated, THE Document_Store SHALL retain the earlier version of the Artifact.
7. IF the Document_Store fails to save an Artifact, THEN THE Orchestrator SHALL set the producing Task to failed and store the error information.

### Requirement 7: External Tool Execution

**User Story:** As a user, I want LifeOS to act in my real tools, so that results exist outside the app.

#### Acceptance Criteria

1. WHEN a Task requires a calendar change and the Action is approved, THE Execution_Agent SHALL create the event through the Google_Calendar Tool with the title, start time, end time, and time zone specified in the Task inputs.
2. WHEN a Task requires an email draft, THE Execution_Agent SHALL create the draft through the Gmail_Drafts Tool without requesting approval.
3. THE Gmail_Drafts Tool SHALL expose create-draft and read-draft operations and SHALL expose no operation that sends email.
4. WHEN a Tool call returns, THE Execution_Agent SHALL record the Tool response, including any external identifier such as an event identifier or draft identifier, in the Task outputs.
5. IF a Tool call returns an error, THEN THE Execution_Agent SHALL report the error to the Orchestrator and the Orchestrator SHALL set the Task_Status to failed.
6. IF a Tool credential is missing or expired, THEN THE Execution_Agent SHALL report an authorization error and THE Orchestrator SHALL set the Task_Status to blocked with a Blocker asking the User to reconnect the Tool.
7. WHILE Demo_Mode is enabled, THE Execution_Agent SHALL use Fallback_Data for Tool operations configured as unreliable and THE LifeOS SHALL label the corresponding Audit_Record as using Fallback_Data.
8. IF a live Tool call fails and Fallback_Data exists for the operation, THEN THE Execution_Agent SHALL record the live failure in the Audit_Record before using the Fallback_Data.

### Requirement 8: Risk Classification and Approval

**User Story:** As a user, I want to approve sensitive actions myself, so that LifeOS never does anything risky without my consent.

#### Acceptance Criteria

1. THE Approval_Manager SHALL assign a Risk_Tier to every Action before the Action executes.
2. THE Approval_Manager SHALL classify web search, document generation, internal Task creation, and draft preparation as low risk.
3. THE Approval_Manager SHALL classify calendar event creation and modification of personal records as medium risk.
4. THE Approval_Manager SHALL classify sending email, purchases, data deletion, sharing private information, and financial transactions as high risk.
5. IF an Action does not match any defined classification rule, THEN THE Approval_Manager SHALL classify the Action as high risk.
6. WHEN an Action with Risk_Tier medium or high is proposed, THE Approval_Manager SHALL create an Approval_Request and THE Orchestrator SHALL set the Task_Status to awaiting_approval.
7. THE Execution_Agent SHALL execute an Action with Risk_Tier medium or high only after the Approval_Manager records an approval for that exact Action and parameter set.
8. IF the parameters of an approved Action change after approval, THEN THE Approval_Manager SHALL invalidate the approval and create a new Approval_Request.
9. WHEN the User rejects an Approval_Request, THE Orchestrator SHALL set the Task_Status to failed with the rejection recorded as the reason and THE Replanning_Agent SHALL propose an alternative.
10. WHILE an Approval_Request is pending, THE Orchestrator SHALL continue executing Tasks that do not depend on the awaiting Task.
11. THE LifeOS SHALL exclude autonomous email sending, purchases, and financial transactions from the executable Action set in the MVP and SHALL treat any Action of those kinds as unexecutable.

### Requirement 9: Approval Center

**User Story:** As a user, I want one place to review what LifeOS wants to do, so that I can decide quickly with full information.

#### Acceptance Criteria

1. THE Approval_Center SHALL list all pending Approval_Requests with Task title, Action description, Risk_Tier, responsible agent, and creation timestamp.
2. WHEN the User selects an Approval_Request, THE Approval_Center SHALL display the Tool, the full Action parameters, and the Task context.
3. WHEN the User approves an Approval_Request, THE Approval_Manager SHALL record the decision, the decision timestamp, and the Approval_Request identifier in the Audit_Record.
4. WHEN the User rejects an Approval_Request, THE Approval_Manager SHALL record the decision and an optional User-supplied reason in the Audit_Record.
5. WHEN an Approval_Request is created, THE Approval_Center SHALL display a notification indicator within 2 seconds.
6. THE Approval_Center SHALL display previously decided Approval_Requests with their decisions.
7. IF the User decides an Approval_Request that is no longer pending, THEN THE Approval_Center SHALL reject the decision and display the current state of the Approval_Request.

### Requirement 10: Closed-Loop Verification

**User Story:** As a user, I want proof that things actually happened, so that I never mistake an attempt for a result.

#### Acceptance Criteria

1. WHEN a Task finishes its Action or generation step, THE Orchestrator SHALL assign a verification step to the Verification_Agent before setting the Task_Status to completed.
2. THE Orchestrator SHALL set a Task_Status to completed only when a Verification_Record with outcome pass exists for the Task.
3. WHEN verifying a calendar event, THE Verification_Agent SHALL re-fetch the event from Google_Calendar by its external identifier and compare title, start time, and end time with the approved Action parameters.
4. WHEN verifying an Artifact save, THE Verification_Agent SHALL read the Artifact from the Document_Store and confirm that the stored content matches the generated content.
5. WHEN verifying a research Artifact, THE Verification_Agent SHALL confirm that the Artifact contains every expected section and at least one Evidence entry for each factual claim.
6. WHEN verifying an email draft, THE Verification_Agent SHALL read the draft from Gmail_Drafts by its external identifier and confirm that recipient, subject, and body match the generated draft.
7. THE Verification_Agent SHALL determine its outcome from data it retrieves independently of the Execution_Agent output.
8. IF a verification check fails, THEN THE Verification_Agent SHALL record a Verification_Record with outcome fail, the observed discrepancy, and at least one suggested alternative, and THE Orchestrator SHALL set the Task_Status to failed.
9. WHEN a Task is completed, THE LifeOS SHALL store the Verification_Record identifier with the Task.
10. WHILE Demo_Mode uses Fallback_Data for an operation, THE Verification_Agent SHALL label the Verification_Record as based on Fallback_Data.
11. IF the verification step itself cannot run because of a Tool error, THEN THE Orchestrator SHALL set the Task_Status to failed with the verification error recorded.

### Requirement 11: Blocked Tasks and Replanning

**User Story:** As a user, I want LifeOS to tell me when it is stuck and adjust the plan, so that progress continues without starting over.

#### Acceptance Criteria

1. IF a Task lacks required input information, THEN THE Orchestrator SHALL set the Task_Status to blocked and create a Blocker describing the missing information.
2. WHEN a Blocker is created, THE LifeOS SHALL notify the User and request the missing information through the Objective_Workspace.
3. WHEN a Task becomes blocked or failed, THE Replanning_Agent SHALL produce a new Plan_Version that revises the Tasks that depend on the blocked or failed Task.
4. THE Replanning_Agent SHALL retain in the new Plan_Version every Task whose Task_Status is completed, with its outputs and Verification_Record unchanged.
5. WHEN the User supplies the missing information for a Blocker, THE Orchestrator SHALL record the information, set the blocked Task_Status to planned, and resume execution.
6. THE Replanning_Agent SHALL validate each new Plan_Version against the Plan schema and the Dependency rules of Requirement 2 before the Orchestrator adopts the new Plan_Version.
7. WHEN the Replanning_Agent produces a new Plan_Version, THE Objective_Workspace SHALL display a summary of added, removed, and modified Tasks.
8. WHILE a Task is blocked, THE Orchestrator SHALL continue executing Tasks that do not depend on the blocked Task.
9. IF the Replanning_Agent cannot produce a valid Plan_Version, THEN THE LifeOS SHALL keep the current Plan_Version and display the failure reason to the User.

### Requirement 12: Audit Trail

**User Story:** As a user, I want a trustworthy record of everything LifeOS did, so that I can review and trust its actions.

#### Acceptance Criteria

1. WHEN an Action is requested, THE LifeOS SHALL create an Audit_Record containing the requested action, responsible agent, Tool, and parameters.
2. WHEN an Approval_Request is decided, THE LifeOS SHALL add the approval decision to the corresponding Audit_Record.
3. WHEN an Action returns a result, THE LifeOS SHALL add the result to the corresponding Audit_Record.
4. WHEN a Verification_Record is created for an Action, THE LifeOS SHALL add the Verification_Record reference to the corresponding Audit_Record.
5. THE LifeOS SHALL store Audit_Records as append-only entries that support no update or delete operation.
6. THE Objective_Workspace SHALL allow the User to view the Audit_Records associated with each Task.

### Requirement 13: Secret Protection

**User Story:** As a user, I want my credentials kept private, so that connecting my accounts does not put them at risk.

#### Acceptance Criteria

1. THE LifeOS SHALL exclude Secrets from every prompt sent to an LLM.
2. THE LifeOS SHALL exclude Secrets from every log entry, Execution_Event, Audit_Record, and Artifact.
3. THE LifeOS SHALL store OAuth tokens in encrypted form at rest, separate from Objective and Artifact data.
4. WHEN a Tool call parameter set or Tool response contains a value matching a Secret pattern, THE LifeOS SHALL replace the value with a redaction marker before storing or displaying the data.
5. THE LifeOS SHALL load Secrets from environment configuration or a secret store and SHALL exclude Secrets from the source repository.
6. THE LifeOS SHALL request only the minimum Google OAuth scopes needed for calendar event creation and reading, and Gmail draft creation and reading.

### Requirement 14: Command Center Screen

**User Story:** As a user, I want a home screen that shows what matters, so that I can start new work and see the status of existing work.

#### Acceptance Criteria

1. THE Command_Center SHALL provide a text input for submitting an Objective.
2. THE Command_Center SHALL display the list of Objectives with each Objective's title and progress, expressed as the count of completed Tasks out of total Tasks.
3. THE Command_Center SHALL display the count of pending Approval_Requests and the count of blocked Tasks across all Objectives.
4. WHEN the User selects an Objective, THE LifeOS SHALL open the Objective_Workspace for that Objective.
5. WHEN the User selects the pending Approval_Request count, THE LifeOS SHALL open the Approval_Center.

### Requirement 15: Objective Workspace Screen

**User Story:** As a user, I want to see the plan, its progress and its problems in one place, so that I understand the state of my objective.

#### Acceptance Criteria

1. THE Objective_Workspace SHALL display an execution graph showing each Task as a node and each Dependency as an edge, with each node showing its Task_Status.
2. THE Objective_Workspace SHALL display a Task list with title, assigned agent, priority, deadline, and Task_Status for each Task.
3. THE Objective_Workspace SHALL display all open Blockers with the information requested from the User.
4. THE Objective_Workspace SHALL display a timeline of Task start and finish times.
5. WHEN a Task_Status changes, THE Objective_Workspace SHALL update the display of the Task within 2 seconds.
6. WHEN the User selects a Task, THE Objective_Workspace SHALL display the Task inputs, outputs, error information, Verification_Record, and Audit_Records.
7. THE Objective_Workspace SHALL display a visual distinction between Task_Status completed and Task_Status in_progress that does not rely on color alone.

### Requirement 16: Live Execution Screen

**User Story:** As a user, I want to watch genuine activity, so that I can trust the dashboard reflects reality.

#### Acceptance Criteria

1. THE Live_Execution_View SHALL display Execution_Events in chronological order with timestamp, source agent, and event description.
2. THE LifeOS SHALL emit an Execution_Event only in response to an actual occurrence in the Orchestrator, an agent, or a Tool.
3. WHEN an Execution_Event is emitted, THE Live_Execution_View SHALL display the Execution_Event within 2 seconds.
4. THE Live_Execution_View SHALL display Execution_Events that originate from Fallback_Data with a Fallback_Data label.
5. IF the connection used to stream Execution_Events is interrupted, THEN THE Live_Execution_View SHALL display a disconnected indicator and reload missed Execution_Events upon reconnection.

### Requirement 17: Artifact Workspace Screen

**User Story:** As a user, I want a dedicated place to read and reuse the documents LifeOS produced, so that I can use them in real life.

#### Acceptance Criteria

1. THE Artifact_Workspace SHALL display Artifacts grouped by Objective.
2. WHEN the User selects an Artifact, THE Artifact_Workspace SHALL display the full Artifact content and its Evidence list.
3. WHERE an Artifact has a Verification_Record, THE Artifact_Workspace SHALL display the Verification_Record outcome next to the Artifact.
4. THE Artifact_Workspace SHALL allow the User to copy the Artifact content to the clipboard.
5. THE Artifact_Workspace SHALL allow the User to download the Artifact as a Markdown file.

### Requirement 18: Memory and History Screen

**User Story:** As a user, I want to look back at past work and saved preferences, so that LifeOS can reuse context and I can review what happened.

#### Acceptance Criteria

1. THE Memory_History_View SHALL list past Objectives with title, creation date, final status, and Artifact count.
2. WHEN the User selects a past Objective, THE Memory_History_View SHALL open the Objective_Workspace for the past Objective in read-only form.
3. THE Memory_History_View SHALL display the User preferences stored by LifeOS, including time zone and working hours.
4. WHEN the User edits a preference and saves the edit, THE LifeOS SHALL persist the preference and apply the preference to Plans created afterward.
5. WHEN the Planning_Agent generates a Plan, THE Planning_Agent SHALL use stored User preferences as planning constraints.

### Requirement 19: Persistence

**User Story:** As a user, I want my objectives and results to survive restarts, so that work is never lost.

#### Acceptance Criteria

1. THE LifeOS SHALL persist Objectives, Plan_Versions, Task state, Approval_Requests, Audit_Records, Verification_Records, Artifacts, and User preferences in a database.
2. WHEN the LifeOS restarts, THE LifeOS SHALL present all previously persisted Objectives and their state.
3. THE LifeOS SHALL store Plan_Versions and Task inputs and outputs as structured documents that preserve all fields without loss.
4. FOR ALL valid Plan objects, serializing a Plan to its stored form and deserializing the stored form SHALL produce an equivalent Plan (round-trip property).
5. FOR ALL valid Artifact objects, storing an Artifact and reading the Artifact back SHALL produce an equivalent Artifact (round-trip property).

### Requirement 20: Structured LLM Output Parsing

**User Story:** As a developer, I want model responses validated against schemas, so that malformed model output never corrupts system state.

#### Acceptance Criteria

1. WHEN an agent requests a structured response from an LLM, THE LifeOS SHALL parse the response into the schema defined for the requesting agent.
2. IF an LLM response does not conform to the expected schema, THEN THE LifeOS SHALL reject the response, record the validation error in an Execution_Event, and retry up to 2 times.
3. IF all retries produce nonconforming responses, THEN THE Orchestrator SHALL set the requesting Task_Status to failed with the validation errors recorded.
4. THE Pretty_Printer SHALL format a structured intent, Plan, and Verification_Record into their canonical serialized form.
5. FOR ALL valid structured intents, Plans, and Verification_Records, parsing then printing then parsing SHALL produce an equivalent object (round-trip property).

### Requirement 21: Demo Scenario Support

**User Story:** As a hackathon presenter, I want the interview-preparation scenario to run reliably in 3 minutes, so that judges see the full closed loop.

#### Acceptance Criteria

1. WHEN the User submits "I'm attending a job interview next Thursday. Help me prepare everything.", THE LifeOS SHALL generate a Plan containing Tasks for company research, a preparation document, a calendar preparation schedule, a portfolio review, and verification of each produced outcome.
2. WHILE Demo_Mode is enabled, THE LifeOS SHALL complete the demo scenario from Objective submission to final dashboard within 180 seconds, excluding User think time at Approval_Requests and Blocker responses.
3. WHEN the demo scenario runs, THE Orchestrator SHALL set the portfolio review Task to blocked because portfolio links are missing and THE Replanning_Agent SHALL revise dependent Tasks.
4. WHEN the User supplies portfolio links for the blocked Task, THE Orchestrator SHALL resume the portfolio review Task and complete the dependent Tasks.
5. WHEN the demo scenario creates the calendar preparation schedule, THE Approval_Manager SHALL create an Approval_Request before the Execution_Agent creates the calendar event.
6. WHEN the demo scenario completes, THE Command_Center SHALL display the final dashboard with completed Task count, Artifact count, Verification_Record count, and the list of Blockers resolved during execution.
7. THE LifeOS SHALL provide a setting that enables or disables Demo_Mode.
8. WHERE Demo_Mode is enabled, THE LifeOS SHALL display a persistent Demo_Mode indicator on every screen.

### Requirement 22: Public Accessibility

**User Story:** As a hackathon judge, I want to open LifeOS from a public URL, so that I can evaluate the product without local setup.

#### Acceptance Criteria

1. THE LifeOS SHALL be reachable over HTTPS at a publicly accessible URL.
2. WHEN a visitor opens the public URL, THE LifeOS SHALL display the Command_Center within 5 seconds on a broadband connection.
3. THE LifeOS SHALL make the demo scenario runnable from the public deployment using Demo_Mode without requiring the visitor to connect a personal Google account.

## Correctness Properties Candidates

The following invariants are intended for property-based testing in the design phase.

1. A Task never has Task_Status completed without a Verification_Record with outcome pass (Requirements 4, 10).
2. An Action with Risk_Tier medium or high never executes without a matching recorded approval (Requirement 8).
3. A Task never enters in_progress before all of its Dependencies have Task_Status completed (Requirement 4).
4. A failed Task always retains its error information, including after retry (Requirement 4).
5. Replanning never removes or alters a completed Task (Requirement 11).
6. Every generated or edited Plan is acyclic and every Dependency references an existing Task (Requirements 2, 3).
7. Task_Status transitions follow only the allowed set (Requirement 4).
8. Audit_Records are append-only (Requirement 12).
9. No Secret pattern appears in persisted logs, events, or Artifacts (Requirement 13).
10. Round-trip equivalence for Plan, Artifact, structured intent, and Verification_Record serialization (Requirements 19, 20).

## Assumptions and Open Questions

### Assumptions

1. The MVP serves a single User, so no multi-user collaboration or role management is required.
2. The proposed stack (Next.js, React, TypeScript, Tailwind, shadcn, Framer Motion on the frontend; Python, FastAPI, Pydantic with graph-based orchestration on the backend; PostgreSQL with JSONB) is a working proposal and not final. Requirements are written to be technology-neutral.
3. The 2-second display latency in Requirements 9, 15 and 16, the 5-second load time in Requirement 22, and the 180-second demo duration in Requirement 21 are initial targets to be confirmed during design.
4. The retry limit of 2 for Plan generation and LLM output parsing is an initial value to be confirmed during design.
5. Fallback_Data exists for web search results, the calendar event creation and fetch, and the Gmail draft creation and fetch used in the demo scenario.

### Open Questions

1. Which LLM provider and model will be used, and does the provider support structured outputs natively?
2. What is the hosting platform for the frontend, backend and database, and what is the public URL?
3. What authentication approach protects the public deployment (no login, a shared demo access code, or Google sign-in)?
4. For the public demo, does the visitor's session use a shared demo Google account, or does the demo run entirely on Fallback_Data?
5. Which Web_Search provider will be used, and what are its rate limits?
6. Which tasks, if any, are executed by deterministic functions rather than LLM calls (for example Risk_Tier classification and Dependency validation)? The goal is to maximize deterministic logic, and the final split is to be decided in design.
7. What is the default per-Task timeout value?
8. How are the User's time zone and working hours initially collected (onboarding prompt or defaults)?
