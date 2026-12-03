import {
  CircleCheck,
  CircleDashed,
  CircleX,
  Hourglass,
  Loader,
  OctagonAlert,
  type LucideIcon,
} from "lucide-react";
import { statusMeta, type StatusIconName } from "@/lib/task-status";
import type { TaskStatus } from "@/lib/types";

const ICONS: Record<StatusIconName, LucideIcon> = {
  "circle-dashed": CircleDashed,
  loader: Loader,
  "circle-check": CircleCheck,
  "circle-x": CircleX,
  "octagon-alert": OctagonAlert,
  hourglass: Hourglass,
};

/** Task_Status as icon plus text, so state never relies on colour alone (Req 15.7). */
export function TaskStatusBadge({ status }: { status: TaskStatus }) {
  const meta = statusMeta(status);
  const Icon = ICONS[meta.icon];
  return (
    <span
      data-status={status}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium ${meta.className}`}
    >
      <Icon aria-hidden="true" className="size-3.5" />
      <span>{meta.label}</span>
    </span>
  );
}
