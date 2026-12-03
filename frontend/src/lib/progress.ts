import type { Objective, Task } from "@/lib/types";

export interface Progress {
  completed: number;
  total: number;
}

/** Objective progress as completed Tasks over total Tasks (Req 14.2). */
export function computeProgress(tasks: ReadonlyArray<Pick<Task, "task_status">>): Progress {
  let completed = 0;
  for (const t of tasks) if (t.task_status === "completed") completed += 1;
  return { completed, total: tasks.length };
}

export function formatProgress(p: Progress): string {
  return `${p.completed} of ${p.total} Tasks completed`;
}

export function objectiveTitle(o: Pick<Objective, "text" | "structured_intent">): string {
  const goal = o.structured_intent?.goal?.trim();
  return goal || o.text;
}

export const EMPTY_OBJECTIVE_ERROR = "An Objective description is required.";

/** Returns an error message when the text is empty or whitespace-only, else null (Req 1.2). */
export function validateObjectiveText(text: string): string | null {
  return text.trim().length === 0 ? EMPTY_OBJECTIVE_ERROR : null;
}
