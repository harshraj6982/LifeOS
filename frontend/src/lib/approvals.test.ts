import { describe, expect, it } from "vitest";
import { ApiError } from "@/lib/api";
import { approvalRowFields, newPendingIds, staleCurrent } from "@/lib/approvals";
import type { ApprovalRequest } from "@/lib/types";

const req: ApprovalRequest = {
  id: "a1",
  task_id: "t1",
  action_hash: "h",
  action: { tool: "gmail_drafts", operation: "create_draft", parameters: { to: "x" } },
  risk_tier: "high",
  responsible_agent: "execution_agent",
  created_at: "2025-01-01T00:00:00Z",
  decision: "pending",
  decided_at: null,
  decision_reason: null,
};

describe("approvals helpers", () => {
  it("maps all required fields", () => {
    const f = approvalRowFields(req, { t1: "Draft email" });
    expect(f).toMatchObject({ taskTitle: "Draft email", riskTier: "high", responsibleAgent: "execution_agent" });
    expect(f.actionDescription).toContain("create_draft");
  });
  it("detects new pending ids", () => {
    expect(newPendingIds(new Set(), [req])).toEqual(["a1"]);
    expect(newPendingIds(new Set(["a1"]), [req])).toEqual([]);
  });
  it("extracts current state from 409", () => {
    const cur = { ...req, decision: "approved" as const };
    expect(staleCurrent(new ApiError(409, "x", { current: cur }))?.decision).toBe("approved");
    expect(staleCurrent(new ApiError(500, "x"))).toBeNull();
  });
});
