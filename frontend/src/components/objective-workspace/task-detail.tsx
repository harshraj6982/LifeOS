"use client";

import { useEffect, useState } from "react";
import { TaskStatusBadge } from "@/components/task-status-badge";
import { api } from "@/lib/api";
import type { AuditRecord, Task, VerificationRecord } from "@/lib/types";
import { agentLabel, formatDate } from "./task-list";

function Json({ value }: { value: unknown }) {
  const empty = !value || (typeof value === "object" && Object.keys(value as object).length === 0);
  if (empty) return <p className="text-muted-foreground">None</p>;
  return (
    <pre className="max-h-48 overflow-auto rounded bg-muted p-2 text-xs whitespace-pre-wrap">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

/** Task inputs, outputs, error, Verification_Record and Audit_Records (Req 15.6, 12.6). */
export function TaskDetail({ task, refreshKey }: { task: Task; refreshKey: string }) {
  const [verifications, setVerifications] = useState<VerificationRecord[]>([]);
  const [audits, setAudits] = useState<AuditRecord[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.listVerificationRecords(task.id), api.listTaskAuditRecords(task.id)])
      .then(([v, a]) => {
        if (cancelled) return;
        setVerifications(v);
        setAudits(a);
        setError(null);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not load records.");
      });
    return () => {
      cancelled = true;
    };
  }, [task.id, task.task_status, refreshKey]);

  return (
    <div className="space-y-3 text-sm" data-testid="task-detail">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold">{task.title}</h3>
        <TaskStatusBadge status={task.task_status} />
      </div>
      <p>{task.description}</p>
      <p className="text-muted-foreground">
        Agent: {agentLabel(task.assigned_agent)} · Expected output: {task.expected_output}
      </p>
      <section>
        <h4 className="font-medium">Inputs</h4>
        <Json value={task.inputs} />
      </section>
      <section>
        <h4 className="font-medium">Outputs</h4>
        <Json value={task.outputs} />
      </section>
      <section>
        <h4 className="font-medium">Error</h4>
        {task.error ? (
          <div className="rounded border border-red-600 p-2">
            <p>
              {task.error.error_type}: {task.error.error_message}
            </p>
            <p className="text-xs text-muted-foreground">
              {agentLabel(task.error.failing_agent)} at {formatDate(task.error.occurred_at)}
              {task.error.history.length ? ` · ${task.error.history.length} earlier error(s)` : ""}
            </p>
          </div>
        ) : (
          <p className="text-muted-foreground">None</p>
        )}
      </section>
      {error ? (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      ) : null}
      <section>
        <h4 className="font-medium">Verification_Record</h4>
        {verifications.length ? (
          <ul className="space-y-2">
            {verifications.map((v) => (
              <li key={v.id} className="rounded border p-2">
                <p>
                  <span className="font-medium">{v.outcome === "pass" ? "✓ Pass" : "✗ Fail"}</span> · {v.method}
                  {v.used_fallback_data ? " · Fallback_Data" : ""}
                </p>
                {v.discrepancy ? <p>Discrepancy: {v.discrepancy}</p> : null}
                {v.suggested_alternative ? <p>Suggested alternative: {v.suggested_alternative}</p> : null}
                <Json value={v.observed_result} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">None</p>
        )}
      </section>
      <section>
        <h4 className="font-medium">Audit_Records</h4>
        {audits.length ? (
          <ul className="space-y-2">
            {audits.map((a) => (
              <li key={a.id} className="rounded border p-2">
                <p>
                  {a.requested_action.tool} · {a.requested_action.operation} · {agentLabel(a.responsible_agent)}
                </p>
                <p className="text-xs text-muted-foreground">
                  {formatDate(a.created_at)}
                  {a.approval_request_id ? " · approval recorded" : ""}
                  {a.used_fallback_data ? " · Fallback_Data" : ""}
                </p>
                <Json value={{ parameters: a.requested_action.parameters, result: a.result }} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">None</p>
        )}
      </section>
    </div>
  );
}
