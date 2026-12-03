"use client";

import { TaskStatusBadge } from "@/components/task-status-badge";
import type { Task, Uuid } from "@/lib/types";

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export function agentLabel(role: string): string {
  return role.replace(/_/g, " ");
}

export function TaskList({
  tasks,
  selectedId,
  onSelect,
}: {
  tasks: Task[];
  selectedId: Uuid | null;
  onSelect: (id: Uuid) => void;
}) {
  if (!tasks.length) return <p className="text-sm text-muted-foreground">No Tasks.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-muted-foreground">
          <tr>
            <th className="py-1 pr-3 font-medium">Title</th>
            <th className="py-1 pr-3 font-medium">Agent</th>
            <th className="py-1 pr-3 font-medium">Priority</th>
            <th className="py-1 pr-3 font-medium">Deadline</th>
            <th className="py-1 font-medium">Status</th>
          </tr>
        </thead>
        <tbody>
          {tasks.map((t) => (
            <tr
              key={t.id}
              data-task={t.id}
              className={`border-t ${t.id === selectedId ? "bg-muted" : ""}`}
            >
              <td className="py-1.5 pr-3">
                <button type="button" className="text-left underline-offset-2 hover:underline" onClick={() => onSelect(t.id)}>
                  {t.title}
                </button>
              </td>
              <td className="py-1.5 pr-3 capitalize">{agentLabel(t.assigned_agent)}</td>
              <td className="py-1.5 pr-3">{t.priority}</td>
              <td className="py-1.5 pr-3">{formatDate(t.deadline)}</td>
              <td className="py-1.5">
                <TaskStatusBadge status={t.task_status} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
