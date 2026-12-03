import type { TaskStatus } from "@/lib/types";

export type StatusIconName =
  | "circle-dashed"
  | "loader"
  | "circle-check"
  | "circle-x"
  | "octagon-alert"
  | "hourglass";

export interface StatusMeta {
  label: string;
  icon: StatusIconName;
  /** Tailwind classes; colour is supplementary to the icon and label. */
  className: string;
}

export const STATUS_META: Record<TaskStatus, StatusMeta> = {
  planned: { label: "Planned", icon: "circle-dashed", className: "border-zinc-400 text-zinc-700 dark:text-zinc-300" },
  in_progress: { label: "In progress", icon: "loader", className: "border-blue-500 text-blue-700 dark:text-blue-300" },
  completed: { label: "Completed", icon: "circle-check", className: "border-green-600 text-green-700 dark:text-green-300" },
  failed: { label: "Failed", icon: "circle-x", className: "border-red-600 text-red-700 dark:text-red-300" },
  blocked: { label: "Blocked", icon: "octagon-alert", className: "border-amber-600 text-amber-700 dark:text-amber-300" },
  awaiting_approval: { label: "Awaiting approval", icon: "hourglass", className: "border-purple-600 text-purple-700 dark:text-purple-300" },
};

export function statusMeta(status: TaskStatus): StatusMeta {
  return STATUS_META[status];
}
