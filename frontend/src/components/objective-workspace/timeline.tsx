"use client";

import { TaskStatusBadge } from "@/components/task-status-badge";
import { buildTimeline } from "@/lib/graph";
import type { ExecutionEvent, Task } from "@/lib/types";
import { formatDate } from "./task-list";

export function Timeline({ tasks, events }: { tasks: Task[]; events: ExecutionEvent[] }) {
  const entries = buildTimeline(tasks, events);
  if (!entries.length) return <p className="text-sm text-muted-foreground">Nothing to show yet.</p>;
  return (
    <ol className="space-y-1 text-sm">
      {entries.map((e) => (
        <li key={e.taskId} data-timeline={e.taskId} className="flex flex-wrap items-center gap-x-3">
          <span className="min-w-40 font-medium">{e.title}</span>
          <TaskStatusBadge status={e.status} />
          <span className="text-muted-foreground">
            Started: {e.startedAt ? formatDate(e.startedAt) : "not started"}
          </span>
          <span className="text-muted-foreground">
            Finished: {e.finishedAt ? formatDate(e.finishedAt) : "—"}
          </span>
        </li>
      ))}
    </ol>
  );
}
