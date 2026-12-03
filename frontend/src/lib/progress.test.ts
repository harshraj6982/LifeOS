import { describe, expect, it } from "vitest";
import { computeProgress, validateObjectiveText, EMPTY_OBJECTIVE_ERROR } from "@/lib/progress";

describe("progress", () => {
  it("counts completed over total", () => {
    const p = computeProgress([
      { task_status: "completed" },
      { task_status: "blocked" },
      { task_status: "completed" },
    ]);
    expect(p).toEqual({ completed: 2, total: 3 });
  });

  it("handles no tasks", () => {
    expect(computeProgress([])).toEqual({ completed: 0, total: 0 });
  });

  it("rejects whitespace-only objective text", () => {
    expect(validateObjectiveText("  \n\t")).toBe(EMPTY_OBJECTIVE_ERROR);
    expect(validateObjectiveText("Prepare interview")).toBeNull();
  });
});
