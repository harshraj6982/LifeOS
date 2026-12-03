"use client";

import { WorkspaceHeader } from "@/components/workspace-header";
import { ShieldCheck } from "lucide-react";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import {
  APPROVAL_POLL_MS,
  approvalDetailFields,
  approvalRowFields,
  newPendingIds,
  staleCurrent,
  staleMessage,
} from "@/lib/approvals";
import type { ApprovalRequest, Task } from "@/lib/types";
import { Button } from "@/components/ui/button";

function Row({
  req,
  titles,
  selected,
  onSelect,
}: {
  req: ApprovalRequest;
  titles: Record<string, string>;
  selected: boolean;
  onSelect: () => void;
}) {
  const f = approvalRowFields(req, titles);
  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        aria-current={selected}
        className={`w-full rounded-lg border p-3 text-left text-sm ${selected ? "bg-muted" : ""}`}
      >
        <div className="font-medium">{f.taskTitle}</div>
        <div>{f.actionDescription}</div>
        <div className="text-muted-foreground">
          Risk: {f.riskTier} · Agent: {f.responsibleAgent} · Created:{" "}
          <time dateTime={f.createdAt}>{new Date(f.createdAt).toLocaleString()}</time>
        </div>
        {f.decision !== "pending" && (
          <div>
            Decision: {f.decision}
            {f.decisionReason ? ` (${f.decisionReason})` : ""}
          </div>
        )}
      </button>
    </li>
  );
}

export function ApprovalCenter() {
  const [items, setItems] = useState<ApprovalRequest[]>([]);
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [newCount, setNewCount] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const seen = useRef<Set<string> | null>(null);
  const known = useRef<Set<string>>(new Set());

  const refresh = useCallback(async () => {
    try {
      const list = await api.listApprovals();
      setItems(list);
      setError(null);
      if (seen.current) {
        const fresh = newPendingIds(seen.current, list);
        if (fresh.length) setNewCount((n) => n + fresh.length);
      }
      seen.current = new Set([...(seen.current ?? []), ...list.filter((r) => r.decision === "pending").map((r) => r.id)]);
      const missing = [...new Set(list.map((r) => r.task_id))].filter((t) => !known.current.has(t));
      missing.forEach((t) => known.current.add(t));
      if (missing.length) {
        const got = await Promise.all(missing.map((t) => api.getTask(t).catch(() => null)));
        setTitles((prev) => {
          const next = { ...prev };
          got.forEach((t) => t && (next[t.id] = t.title));
          return next;
        });
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load approvals.");
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh();
    const t = setInterval(() => void refresh(), APPROVAL_POLL_MS);
    return () => clearInterval(t);
  }, [refresh]);

  const selected = items.find((r) => r.id === selectedId) ?? null;
  const selectedTaskId = selected?.task_id;
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setTask(null);
    if (!selectedTaskId) return;
    let live = true;
    api.getTask(selectedTaskId).then((t) => live && setTask(t)).catch(() => {});
    return () => {
      live = false;
    };
  }, [selectedTaskId]);

  async function decide(decision: "approved" | "rejected") {
    if (!selected) return;
    setBusy(true);
    setNotice(null);
    try {
      await api.decideApproval(selected.id, decision, reason.trim() || null);
      setReason("");
      await refresh();
    } catch (e) {
      const stale = staleCurrent(e);
      if (stale || (e as { status?: number }).status === 409) {
        setNotice(staleMessage(stale));
        await refresh();
      } else {
        setNotice(e instanceof Error ? e.message : "Decision failed.");
      }
    } finally {
      setBusy(false);
    }
  }

  const pending = items.filter((r) => r.decision === "pending");
  const decided = items.filter((r) => r.decision !== "pending");
  const detail = selected ? approvalDetailFields(selected, task) : null;

  return (
    <div className="workspace-page">
      <WorkspaceHeader icon={ShieldCheck} title="Approvals" description="Review the actions that need your permission.">
        <span
          role="status"
          aria-live="polite"
          data-testid="approval-indicator"
          className="rounded-full border px-2 py-0.5 text-xs"
        >
          {pending.length} pending{newCount > 0 ? ` · ${newCount} new` : ""}
        </span>
        {newCount > 0 && (
          <Button size="xs" variant="ghost" onClick={() => setNewCount(0)}>
            Dismiss
          </Button>
        )}
      </WorkspaceHeader>
      {error && <p role="alert">{error}</p>}
      <div className="grid gap-6 md:grid-cols-2">
        <div className="space-y-6">
          <section className="surface workspace-panel" aria-labelledby="pending-h">
            <h2 id="pending-h" className="mb-2 font-medium">Pending</h2>
            {pending.length === 0 ? (
              <p className="text-sm text-muted-foreground">No pending approvals.</p>
            ) : (
              <ul className="space-y-2">
                {pending.map((r) => (
                  <Row key={r.id} req={r} titles={titles} selected={r.id === selectedId} onSelect={() => { setSelectedId(r.id); setNotice(null); }} />
                ))}
              </ul>
            )}
          </section>
          <section className="surface workspace-panel" aria-labelledby="decided-h">
            <h2 id="decided-h" className="mb-2 font-medium">Decided</h2>
            {decided.length === 0 ? (
              <p className="text-sm text-muted-foreground">No decided approvals.</p>
            ) : (
              <ul className="space-y-2">
                {decided.map((r) => (
                  <Row key={r.id} req={r} titles={titles} selected={r.id === selectedId} onSelect={() => { setSelectedId(r.id); setNotice(null); }} />
                ))}
              </ul>
            )}
          </section>
        </div>
        <section aria-labelledby="detail-h" className="surface workspace-panel self-start">
          <h2 id="detail-h" className="mb-2 font-medium">Details</h2>
          {notice && <p role="alert" className="mb-2 text-sm">{notice}</p>}
          {!selected || !detail ? (
            <p className="text-sm text-muted-foreground">Select an approval request.</p>
          ) : (
            <div className="space-y-2 text-sm">
              <div><strong>Tool:</strong> {detail.tool}</div>
              <div><strong>Operation:</strong> {detail.operation}</div>
              <div>
                <strong>Parameters:</strong>
                <pre className="overflow-auto rounded bg-muted p-2">{detail.parametersJson}</pre>
              </div>
              <div>
                <strong>Task:</strong> {detail.taskTitle ?? "…"}
                {detail.taskDescription && <p>{detail.taskDescription}</p>}
              </div>
              {selected.decision === "pending" ? (
                <div className="space-y-2">
                  <label className="block">
                    Reason (optional)
                    <input
                      className="mt-1 w-full rounded border bg-background p-1"
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                    />
                  </label>
                  <div className="flex gap-2">
                    <Button disabled={busy} onClick={() => void decide("approved")}>Approve</Button>
                    <Button variant="destructive" disabled={busy} onClick={() => void decide("rejected")}>Reject</Button>
                  </div>
                </div>
              ) : (
                <div>
                  <strong>Decision:</strong> {selected.decision}
                  {selected.decision_reason ? ` (${selected.decision_reason})` : ""}
                </div>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
