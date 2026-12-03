import { describe, expect, it } from "vitest";
import {
  buildHistoryRow,
  deriveObjectiveStatus,
  readOnlyObjectiveHref,
  sortHistory,
  validatePreferences,
} from "@/lib/history";
import { buildBlockerInformation, groupOpenBlockers } from "@/lib/blockers";
import type { Blocker, Objective } from "@/lib/types";

const t = (s: string) => ({ task_status: s }) as never;

describe("history helpers", () => {
  it("derives status", () => {
    expect(deriveObjectiveStatus([])).toBe("not_started");
    expect(deriveObjectiveStatus([t("completed"), t("completed")])).toBe("completed");
    expect(deriveObjectiveStatus([t("completed"), t("failed"), t("blocked")])).toBe("failed");
    expect(deriveObjectiveStatus([t("planned"), t("blocked")])).toBe("blocked");
    expect(deriveObjectiveStatus([t("completed"), t("planned")])).toBe("in_progress");
  });

  it("builds rows, sorts newest first and links read-only", () => {
    const o = (id: string, created_at: string): Objective => ({
      id,
      text: "Plan trip",
      created_at,
      structured_intent: null,
      current_plan_version: 1,
    });
    const rows = sortHistory([
      buildHistoryRow(o("a", "2025-01-01T00:00:00Z"), [], 0),
      buildHistoryRow(o("b", "2025-02-01T00:00:00Z"), [t("completed")], 3),
    ]);
    expect(rows.map((r) => r.id)).toEqual(["b", "a"]);
    expect(rows[0]).toMatchObject({ title: "Plan trip", status: "completed", artifactCount: 3 });
    expect(readOnlyObjectiveHref("b")).toBe("/objectives/b?readOnly=1");
  });

  it("validates preferences", () => {
    expect(validatePreferences("Europe/Berlin", "09:00", "17:00")).toBeNull();
    expect(validatePreferences("Nope/Zone", "09:00", "17:00")).not.toBeNull();
    expect(validatePreferences("UTC", "9:00", "17:00")).not.toBeNull();
    expect(validatePreferences("UTC", "17:00", "09:00")).not.toBeNull();
  });
});

describe("blocker payload", () => {
  const b = (id: string, task_id: string, missing_information: string, resolved_at: string | null = null): Blocker => ({
    id,
    task_id,
    missing_information,
    created_at: "2025-01-01T00:00:00Z",
    resolved_at,
  });

  it("splits multi-field blockers using the backend separator and groups per task", () => {
    const groups = groupOpenBlockers([b("1", "t", "city, date"), b("2", "t", "date, budget"), b("3", "u", "x", "z")]);
    expect(groups).toHaveLength(1);
    expect(groups[0].fields).toEqual(["city", "date", "budget"]);
  });

  it("keys information by field name", () => {
    expect(buildBlockerInformation(["city", "date"], { city: " Paris ", date: " " })).toEqual({ city: "Paris" });
  });
});
