/** Wire types mirroring backend/lifeos/models.py and api/routes.py. */
export type Uuid = string;
export type IsoDateTime = string;

export const TASK_STATUSES = [
  "planned",
  "in_progress",
  "completed",
  "failed",
  "blocked",
  "awaiting_approval",
] as const;
export type TaskStatus = (typeof TASK_STATUSES)[number];

export type AgentRole =
  | "research_agent"
  | "execution_agent"
  | "verification_agent"
  | "replanning_agent";
export type RiskTier = "low" | "medium" | "high";
export type ToolName = "google_calendar" | "gmail_drafts" | "web_search" | "document_store";
export type ArtifactType =
  | "research_document"
  | "preparation_guide"
  | "checklist"
  | "schedule"
  | "email_draft"
  | "agenda"
  | "task_summary";
export type ApprovalDecisionValue = "pending" | "approved" | "rejected";

export interface TaskError {
  error_type: string;
  error_message: string;
  failing_agent: AgentRole;
  occurred_at: IsoDateTime;
  history: TaskError[];
}

export interface Task {
  id: Uuid;
  title: string;
  description: string;
  dependencies: Uuid[];
  estimated_effort: string;
  priority: number;
  deadline: IsoDateTime | null;
  assigned_agent: AgentRole;
  task_status: TaskStatus;
  expected_output: string;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  execution_permissions: string[];
  error: TaskError | null;
  verification_record_id: Uuid | null;
}

export interface Plan {
  objective_id: Uuid;
  version: number;
  objective_statement: string;
  tasks: Task[];
  created_at: IsoDateTime;
}

export interface StructuredIntent {
  goal: string;
  constraints: string[];
  deadline: IsoDateTime | null;
  missing_information: string[];
}

export interface Objective {
  id: Uuid;
  text: string;
  created_at: IsoDateTime;
  structured_intent: StructuredIntent | null;
  current_plan_version: number;
}

export interface Evidence {
  source_url: string;
  source_title: string;
  retrieved_at: IsoDateTime;
  excerpt: string;
  is_fallback_data: boolean;
}

export interface Artifact {
  id: Uuid;
  objective_id: Uuid;
  source_task_id: Uuid;
  type: ArtifactType;
  title: string;
  content: string;
  evidence: Evidence[];
  version: number;
  created_at: IsoDateTime;
  verification_record_id: Uuid | null;
}

export interface ActionDescription {
  tool: ToolName;
  operation: string;
  parameters: Record<string, unknown>;
}

export interface ApprovalRequest {
  id: Uuid;
  task_id: Uuid;
  action_hash: string;
  action: ActionDescription;
  risk_tier: RiskTier;
  responsible_agent: AgentRole;
  created_at: IsoDateTime;
  decision: ApprovalDecisionValue;
  decided_at: IsoDateTime | null;
  decision_reason: string | null;
}

export interface AuditRecord {
  id: Uuid;
  task_id: Uuid;
  requested_action: ActionDescription;
  responsible_agent: AgentRole;
  approval_request_id: Uuid | null;
  result: Record<string, unknown> | null;
  verification_record_id: Uuid | null;
  used_fallback_data: boolean;
  live_failure_before_fallback: Record<string, unknown> | null;
  created_at: IsoDateTime;
}

export interface VerificationRecord {
  id: Uuid;
  task_id: Uuid;
  method: string;
  observed_result: Record<string, unknown>;
  outcome: "pass" | "fail";
  discrepancy: string | null;
  suggested_alternative: string | null;
  used_fallback_data: boolean;
  created_at: IsoDateTime;
}

export interface Blocker {
  id: Uuid;
  task_id: Uuid;
  missing_information: string;
  created_at: IsoDateTime;
  resolved_at: IsoDateTime | null;
}

export interface ExecutionEvent {
  id: Uuid;
  objective_id: Uuid;
  task_id: Uuid | null;
  source: string;
  description: string;
  is_fallback_data: boolean;
  occurred_at: IsoDateTime;
}

export interface UserPreferences {
  time_zone: string;
  working_hours: [string, string];
  demo_mode_enabled: boolean;
}

export interface ObjectiveCreated {
  objective: Objective;
  plan: Plan | null;
  error: string | null;
}

export interface PlanEdit {
  objective_statement?: string | null;
  tasks: Task[];
}

export interface PlanStarted {
  objective_id: Uuid;
  plan_version: number;
  tasks: Task[];
}

export interface BlockerResolution {
  resumed: boolean;
  still_missing: string[];
  task: Task | null;
}

export interface Dashboard {
  completed_task_count: number;
  artifact_count: number;
  verification_record_count: number;
  resolved_blockers: Blocker[];
  pending_approval_count: number;
  blocked_task_count: number;
  demo_mode: boolean;
}
