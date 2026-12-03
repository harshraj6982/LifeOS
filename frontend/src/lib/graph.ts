import type { ExecutionEvent, Task, TaskStatus, Uuid } from "@/lib/types";

/** Pure helpers for the Objective_Workspace: execution graph, plan validation, plan diff, timeline. */

export const NODE_WIDTH = 168;
export const NODE_HEIGHT = 48;
export const LAYER_GAP = 72;
export const ROW_GAP = 20;

export interface GraphNode {
  id: Uuid;
  title: string;
  status: TaskStatus;
  /** Dependency depth: 0 for Tasks without dependencies. */
  layer: number;
  /** Position within the layer. */
  row: number;
  x: number;
  y: number;
}

export interface GraphEdge {
  /** The Task that is depended upon. */
  from: Uuid;
  /** The dependent Task. */
  to: Uuid;
}

export interface ExecutionGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  width: number;
  height: number;
}

/**
 * Map Tasks to a graph: one node per Task, one edge per (distinct) Dependency whose target is
 * a Task in the plan. Dangling dependencies cannot be drawn and are omitted (Req 15.1).
 */
export function buildExecutionGraph(tasks: readonly Task[]): ExecutionGraph {
  const byId = new Map(tasks.map((t) => [t.id, t]));
  const edges: GraphEdge[] = [];
  for (const t of tasks) {
    for (const dep of new Set(t.dependencies)) {
      if (byId.has(dep)) edges.push({ from: dep, to: t.id });
    }
  }

  const layerOf = new Map<Uuid, number>();
  const visiting = new Set<Uuid>();
  const layer = (id: Uuid): number => {
    const known = layerOf.get(id);
    if (known !== undefined) return known;
    if (visiting.has(id)) return 0; // cycle guard; invalid plans are rejected elsewhere
    visiting.add(id);
    let depth = 0;
    for (const dep of byId.get(id)!.dependencies) {
      if (byId.has(dep)) depth = Math.max(depth, layer(dep) + 1);
    }
    visiting.delete(id);
    layerOf.set(id, depth);
    return depth;
  };

  const rowCounts = new Map<number, number>();
  const nodes: GraphNode[] = tasks.map((t) => {
    const l = layer(t.id);
    const row = rowCounts.get(l) ?? 0;
    rowCounts.set(l, row + 1);
    return {
      id: t.id,
      title: t.title,
      status: t.task_status,
      layer: l,
      row,
      x: l * (NODE_WIDTH + LAYER_GAP),
      y: row * (NODE_HEIGHT + ROW_GAP),
    };
  });

  const layers = nodes.length ? Math.max(...nodes.map((n) => n.layer)) + 1 : 0;
  const maxRows = rowCounts.size ? Math.max(...rowCounts.values()) : 0;
  return {
    nodes,
    edges,
    width: layers ? layers * NODE_WIDTH + (layers - 1) * LAYER_GAP : 0,
    height: maxRows ? maxRows * NODE_HEIGHT + (maxRows - 1) * ROW_GAP : 0,
  };
}

export interface PlanValidation {
  /** Human-readable reasons the edit cannot be saved. */
  errors: string[];
  /** Tasks whose dependencies refer to a Task that no longer exists, keyed by removed Task id. */
  danglingByRemoved: Map<Uuid, Uuid[]>;
}

/**
 * Client-side pre-check of an edited plan (Req 3.2, 3.4, 3.6). The backend remains authoritative.
 * `previous` is the saved Plan, used to tell removed Tasks from never-existing references.
 */
export function validatePlanEdit(edited: readonly Task[], previous: readonly Task[]): PlanValidation {
  const errors: string[] = [];
  const ids = new Set(edited.map((t) => t.id));
  const prevIds = new Set(previous.map((t) => t.id));
  const title = (id: Uuid) =>
    edited.find((t) => t.id === id)?.title || previous.find((t) => t.id === id)?.title || id;
  const danglingByRemoved = new Map<Uuid, Uuid[]>();

  for (const t of edited) {
    if (!t.title.trim()) errors.push("Every Task needs a title.");
    for (const dep of t.dependencies) {
      if (dep === t.id) {
        errors.push(`"${title(t.id)}" depends on itself.`);
      } else if (!ids.has(dep)) {
        if (prevIds.has(dep)) {
          danglingByRemoved.set(dep, [...(danglingByRemoved.get(dep) ?? []), t.id]);
        } else {
          errors.push(`"${title(t.id)}" depends on a Task that does not exist.`);
        }
      }
    }
  }
  for (const [removed, dependents] of danglingByRemoved) {
    errors.push(
      `Removed Task "${title(removed)}" is still required by: ${dependents.map(title).join(", ")}. Resolve these Dependencies before saving.`,
    );
  }

  const cycle = findCycle(edited);
  if (cycle) errors.push(`Dependency cycle: ${cycle.map(title).join(" → ")}.`);
  return { errors: [...new Set(errors)], danglingByRemoved };
}

/** Returns the ids along a Dependency cycle, or null when the plan is acyclic. */
export function findCycle(tasks: readonly Task[]): Uuid[] | null {
  const deps = new Map(tasks.map((t) => [t.id, t.dependencies.filter((d) => tasks.some((x) => x.id === d))]));
  const state = new Map<Uuid, 1 | 2>();
  const stack: Uuid[] = [];
  const visit = (id: Uuid): Uuid[] | null => {
    if (state.get(id) === 2) return null;
    if (state.get(id) === 1) return [...stack.slice(stack.indexOf(id)), id];
    state.set(id, 1);
    stack.push(id);
    for (const d of deps.get(id) ?? []) {
      const c = visit(d);
      if (c) return c;
    }
    stack.pop();
    state.set(id, 2);
    return null;
  };
  for (const id of deps.keys()) {
    const c = visit(id);
    if (c) return c;
  }
  return null;
}

export interface PlanDiff {
  added: Task[];
  removed: Task[];
  modified: { before: Task; after: Task; fields: string[] }[];
}

const DIFF_FIELDS = [
  "title",
  "description",
  "dependencies",
  "estimated_effort",
  "priority",
  "deadline",
  "assigned_agent",
  "expected_output",
] as const;

/** Summary of added, removed and modified Tasks between two Plan_Versions (Req 11.7). */
export function diffPlans(before: readonly Task[], after: readonly Task[]): PlanDiff {
  const b = new Map(before.map((t) => [t.id, t]));
  const a = new Map(after.map((t) => [t.id, t]));
  const modified: PlanDiff["modified"] = [];
  for (const t of after) {
    const old = b.get(t.id);
    if (!old) continue;
    const fields = DIFF_FIELDS.filter((f) => {
      if (f === "dependencies") {
        return [...old.dependencies].sort().join() !== [...t.dependencies].sort().join();
      }
      return old[f] !== t[f];
    });
    if (fields.length) modified.push({ before: old, after: t, fields: [...fields] });
  }
  return {
    added: after.filter((t) => !b.has(t.id)),
    removed: before.filter((t) => !a.has(t.id)),
    modified,
  };
}

export interface TimelineEntry {
  taskId: Uuid;
  title: string;
  status: TaskStatus;
  /** First event recorded for the Task, or null if it has not started. */
  startedAt: string | null;
  /** Last event recorded once the Task is completed or failed, else null. */
  finishedAt: string | null;
}

/** Task start and finish times derived from the Execution_Events (Req 15.4). */
export function buildTimeline(tasks: readonly Task[], events: readonly ExecutionEvent[]): TimelineEntry[] {
  const first = new Map<Uuid, string>();
  const last = new Map<Uuid, string>();
  for (const e of events) {
    if (!e.task_id) continue;
    const f = first.get(e.task_id);
    if (!f || e.occurred_at < f) first.set(e.task_id, e.occurred_at);
    const l = last.get(e.task_id);
    if (!l || e.occurred_at > l) last.set(e.task_id, e.occurred_at);
  }
  const entries = tasks.map((t) => {
    const done = t.task_status === "completed" || t.task_status === "failed";
    return {
      taskId: t.id,
      title: t.title,
      status: t.task_status,
      startedAt: first.get(t.id) ?? null,
      finishedAt: done ? (last.get(t.id) ?? null) : null,
    };
  });
  return entries.sort((x, y) => {
    if (x.startedAt && y.startedAt) return x.startedAt.localeCompare(y.startedAt);
    if (x.startedAt) return -1;
    if (y.startedAt) return 1;
    return 0;
  });
}
