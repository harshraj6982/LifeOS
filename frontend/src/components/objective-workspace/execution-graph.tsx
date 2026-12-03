"use client";

import { buildExecutionGraph, NODE_HEIGHT, NODE_WIDTH } from "@/lib/graph";
import { statusMeta } from "@/lib/task-status";
import type { Task, Uuid } from "@/lib/types";

/** Each Task is a node labelled with its status text and a distinct border style (Req 15.1, 15.7). */
const BORDER_STYLE: Record<string, string> = {
  planned: "4 3",
  in_progress: "",
  completed: "",
  failed: "",
  blocked: "1 3",
  awaiting_approval: "8 3",
};

export function ExecutionGraph({
  tasks,
  selectedId,
  onSelect,
}: {
  tasks: Task[];
  selectedId: Uuid | null;
  onSelect: (id: Uuid) => void;
}) {
  const g = buildExecutionGraph(tasks);
  if (!g.nodes.length) return <p className="text-sm text-muted-foreground">No Tasks in this plan.</p>;
  const pos = new Map(g.nodes.map((n) => [n.id, n]));
  const pad = 8;

  return (
    <div className="overflow-auto">
      <svg
        role="img"
        aria-label="Execution graph"
        width={g.width + pad * 2}
        height={g.height + pad * 2}
        className="min-w-full"
      >
        <defs>
          <marker id="ow-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
            <path d="M0 0 L10 5 L0 10 z" className="fill-muted-foreground" />
          </marker>
        </defs>
        <g transform={`translate(${pad} ${pad})`}>
          {g.edges.map((e) => {
            const a = pos.get(e.from)!;
            const b = pos.get(e.to)!;
            const x1 = a.x + NODE_WIDTH;
            const y1 = a.y + NODE_HEIGHT / 2;
            const x2 = b.x;
            const y2 = b.y + NODE_HEIGHT / 2;
            const mx = (x1 + x2) / 2;
            return (
              <path
                key={`${e.from}->${e.to}`}
                data-edge={`${e.from}->${e.to}`}
                d={`M${x1} ${y1} C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}`}
                fill="none"
                className="stroke-muted-foreground"
                markerEnd="url(#ow-arrow)"
              />
            );
          })}
          {g.nodes.map((n) => {
            const meta = statusMeta(n.status);
            const selected = n.id === selectedId;
            return (
              <g
                key={n.id}
                data-node={n.id}
                data-status={n.status}
                transform={`translate(${n.x} ${n.y})`}
                tabIndex={0}
                role="button"
                aria-label={`${n.title}: ${meta.label}`}
                aria-pressed={selected}
                className="cursor-pointer outline-none"
                onClick={() => onSelect(n.id)}
                onKeyDown={(ev) => {
                  if (ev.key === "Enter" || ev.key === " ") {
                    ev.preventDefault();
                    onSelect(n.id);
                  }
                }}
              >
                <rect
                  width={NODE_WIDTH}
                  height={NODE_HEIGHT}
                  rx={8}
                  className={`fill-background ${selected ? "stroke-primary" : "stroke-foreground/60"}`}
                  strokeWidth={n.status === "completed" ? 3 : selected ? 3 : 1.5}
                  strokeDasharray={BORDER_STYLE[n.status]}
                />
                <text x={10} y={20} className="fill-foreground text-[12px] font-medium">
                  {n.title.length > 22 ? `${n.title.slice(0, 21)}…` : n.title}
                </text>
                <text x={10} y={38} className="fill-muted-foreground text-[11px]">
                  {statusGlyph(n.status)} {meta.label}
                </text>
              </g>
            );
          })}
        </g>
      </svg>
    </div>
  );
}

function statusGlyph(s: Task["task_status"]): string {
  switch (s) {
    case "completed":
      return "✓";
    case "in_progress":
      return "◐";
    case "failed":
      return "✗";
    case "blocked":
      return "⚠";
    case "awaiting_approval":
      return "⏳";
    default:
      return "○";
  }
}
