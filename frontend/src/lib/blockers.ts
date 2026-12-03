import type { Blocker, Uuid } from "@/lib/types";

/** Mirrors backend MISSING_SEPARATOR / parse_missing_information (orchestrator/scheduler.py). */
export const MISSING_SEPARATOR = ", ";

export function parseMissingInformation(text: string): string[] {
  return text.split(MISSING_SEPARATOR).filter((p) => p);
}

export interface BlockerGroup {
  taskId: Uuid;
  blockers: Blocker[];
  /** Distinct field names the backend needs before it resumes the Task. */
  fields: string[];
}

/** Groups open Blockers by Task; the backend resolves all of a Task's Blockers at once. */
export function groupOpenBlockers(blockers: Blocker[]): BlockerGroup[] {
  const groups = new Map<Uuid, BlockerGroup>();
  for (const b of blockers) {
    if (b.resolved_at) continue;
    const g = groups.get(b.task_id) ?? { taskId: b.task_id, blockers: [], fields: [] };
    g.blockers.push(b);
    for (const f of parseMissingInformation(b.missing_information)) {
      if (!g.fields.includes(f)) g.fields.push(f);
    }
    groups.set(b.task_id, g);
  }
  return [...groups.values()];
}

/** Builds the `information` payload: one trimmed entry per field name. */
export function buildBlockerInformation(
  fields: string[],
  values: Record<string, string>,
): Record<string, string> {
  const out: Record<string, string> = {};
  for (const f of fields) {
    const v = (values[f] ?? "").trim();
    if (v) out[f] = v;
  }
  return out;
}
