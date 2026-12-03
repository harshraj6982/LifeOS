import type { Objective, Task, TaskStatus, Uuid } from "@/lib/types";

export type ObjectiveStatus = "not_started" | "in_progress" | "awaiting_approval" | "blocked" | "failed" | "completed";

export interface HistoryRow {
  id: Uuid;
  title: string;
  createdAt: string;
  status: ObjectiveStatus;
  artifactCount: number;
}

export const OBJECTIVE_STATUS_LABEL: Record<ObjectiveStatus, string> = {
  not_started: "Not started",
  in_progress: "In progress",
  awaiting_approval: "Awaiting approval",
  blocked: "Blocked",
  failed: "Failed",
  completed: "Completed",
};

/** Overall status of an Objective derived from the statuses of its Tasks. */
export function deriveObjectiveStatus(tasks: Pick<Task, "task_status">[]): ObjectiveStatus {
  if (tasks.length === 0) return "not_started";
  const has = (s: TaskStatus) => tasks.some((t) => t.task_status === s);
  if (tasks.every((t) => t.task_status === "completed")) return "completed";
  if (has("failed")) return "failed";
  if (has("blocked")) return "blocked";
  if (has("awaiting_approval")) return "awaiting_approval";
  if (has("in_progress") || has("completed")) return "in_progress";
  return "not_started";
}

export function objectiveTitle(o: Pick<Objective, "text" | "structured_intent">): string {
  const goal = o.structured_intent?.goal?.trim();
  return goal || o.text.trim() || "Untitled objective";
}

export function buildHistoryRow(o: Objective, tasks: Task[], artifactCount: number): HistoryRow {
  return {
    id: o.id,
    title: objectiveTitle(o),
    createdAt: o.created_at,
    status: deriveObjectiveStatus(tasks),
    artifactCount,
  };
}

/** Newest first. */
export function sortHistory(rows: HistoryRow[]): HistoryRow[] {
  return [...rows].sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt));
}

/** Link to the read-only Objective_Workspace. */
export function readOnlyObjectiveHref(id: Uuid): string {
  return `/objectives/${encodeURIComponent(id)}?readOnly=1`;
}

const HHMM = /^([01]\d|2[0-3]):([0-5]\d)$/;

export function isValidTimeZone(tz: string): boolean {
  if (!tz.trim()) return false;
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: tz });
    return true;
  } catch {
    return false;
  }
}

/** Returns an error message, or null when the preferences can be saved. */
export function validatePreferences(timeZone: string, start: string, end: string): string | null {
  if (!isValidTimeZone(timeZone)) return "Enter a valid IANA time zone, for example Europe/Berlin.";
  if (!HHMM.test(start) || !HHMM.test(end)) return "Working hours must be HH:MM values.";
  if (start >= end) return "Working hours start must be before the end.";
  return null;
}
