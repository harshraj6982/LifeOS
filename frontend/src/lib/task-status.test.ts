import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { STATUS_META, statusMeta } from "@/lib/task-status";
import { TASK_STATUSES } from "@/lib/types";
import { TaskStatusBadge } from "@/components/task-status-badge";
import { isActive } from "@/lib/navigation";

describe("task status", () => {
  it("every status has a distinct icon and label (not colour alone)", () => {
    expect(new Set(TASK_STATUSES.map((s) => statusMeta(s).icon)).size).toBe(TASK_STATUSES.length);
    expect(new Set(TASK_STATUSES.map((s) => statusMeta(s).label)).size).toBe(TASK_STATUSES.length);
    expect(Object.keys(STATUS_META)).toHaveLength(TASK_STATUSES.length);
  });

  it("badge renders icon and text", () => {
    for (const s of TASK_STATUSES) {
      const html = renderToStaticMarkup(createElement(TaskStatusBadge, { status: s }));
      expect(html).toContain("<svg");
      expect(html).toContain(statusMeta(s).label);
    }
  });
});

describe("navigation", () => {
  it("marks the active route", () => {
    expect(isActive("/", "/")).toBe(true);
    expect(isActive("/live", "/")).toBe(false);
    expect(isActive("/approvals", "/approvals")).toBe(true);
  });
});
