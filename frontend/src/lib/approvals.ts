import { ApiError } from "@/lib/api";
import type { ApprovalRequest, RiskTier, Task } from "@/lib/types";

export const APPROVAL_POLL_MS = 1000; // within the 2 s notification bound (Req 9.5)

export interface ApprovalRowFields {
  id: string;
  taskTitle: string;
  actionDescription: string;
  riskTier: RiskTier;
  responsibleAgent: string;
  createdAt: string;
  decision: ApprovalRequest["decision"];
  decidedAt: string | null;
  decisionReason: string | null;
}

export function actionDescription(a: ApprovalRequest["action"]): string {
  return `${a.tool}: ${a.operation}`;
}

/** Pure mapping from a request to every field the list must render (Req 9.1, 9.6). */
export function approvalRowFields(
  req: ApprovalRequest,
  taskTitles: Record<string, string> = {},
): ApprovalRowFields {
  return {
    id: req.id,
    taskTitle: taskTitles[req.task_id] ?? req.task_id,
    actionDescription: actionDescription(req.action),
    riskTier: req.risk_tier,
    responsibleAgent: req.responsible_agent,
    createdAt: req.created_at,
    decision: req.decision,
    decidedAt: req.decided_at,
    decisionReason: req.decision_reason,
  };
}

export interface ApprovalDetailFields {
  tool: string;
  operation: string;
  parametersJson: string;
  taskTitle: string | null;
  taskDescription: string | null;
}

/** Detail fields: Tool, full parameters, Task context (Req 9.2). */
export function approvalDetailFields(req: ApprovalRequest, task: Task | null): ApprovalDetailFields {
  return {
    tool: req.action.tool,
    operation: req.action.operation,
    parametersJson: JSON.stringify(req.action.parameters, null, 2),
    taskTitle: task?.title ?? null,
    taskDescription: task?.description ?? null,
  };
}

export function pendingIds(list: ApprovalRequest[]): Set<string> {
  return new Set(list.filter((r) => r.decision === "pending").map((r) => r.id));
}

/** Ids of pending requests not seen before; drives the notification indicator (Req 9.5). */
export function newPendingIds(prev: Set<string>, list: ApprovalRequest[]): string[] {
  return [...pendingIds(list)].filter((id) => !prev.has(id));
}

/** For a 409 stale decision, returns the current request state from the response body. */
export function staleCurrent(err: unknown): ApprovalRequest | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const candidates = [err.body, err.detail];
  for (const c of candidates) {
    if (c && typeof c === "object") {
      const cur = (c as { current?: unknown }).current;
      if (cur && typeof cur === "object") return cur as ApprovalRequest;
      const d = (c as { detail?: { current?: unknown } }).detail;
      if (d && typeof d === "object" && d.current && typeof d.current === "object")
        return d.current as ApprovalRequest;
    }
  }
  return null;
}

export function staleMessage(current: ApprovalRequest | null): string {
  if (!current) return "This approval request is no longer pending.";
  return `This approval request is no longer pending. Current state: ${current.decision}${
    current.decided_at ? ` at ${current.decided_at}` : ""
  }.`;
}
