"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { objectiveHref } from "@/lib/navigation";
import {
  computeProgress,
  formatProgress,
  objectiveTitle,
  validateObjectiveText,
  type Progress,
} from "@/lib/progress";
import type { Dashboard, Objective } from "@/lib/types";

interface Row {
  objective: Objective;
  progress: Progress | null;
}

function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : "Something went wrong.";
}

export function CommandCenter() {
  const router = useRouter();
  const [text, setText] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [rows, setRows] = useState<Row[]>([]);
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const [objectives, dash] = await Promise.all([api.listObjectives(), api.getDashboard()]);
      setDashboard(dash);
      const withProgress = await Promise.all(
        objectives.map(async (objective): Promise<Row> => {
          try {
            const tasks = await api.listTasks(objective.id);
            return { objective, progress: computeProgress(tasks) };
          } catch {
            return { objective, progress: null };
          }
        }),
      );
      setRows(withProgress);
      setLoadError(null);
    } catch (e) {
      setLoadError(errMsg(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    const error = validateObjectiveText(text);
    setInputError(error);
    if (error) return;
    setSubmitting(true);
    try {
      const created = await api.createObjective(text);
      setText("");
      if (created.error) {
        // Objective is kept and editable in its workspace; show the failure here too.
        setInputError(created.error);
        await load();
      } else {
        router.push(objectiveHref(created.objective.id));
      }
    } catch (err) {
      setInputError(errMsg(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="space-y-8">
      <h1 className="text-2xl font-semibold">Command Center</h1>

      <form onSubmit={onSubmit} className="space-y-2" noValidate>
        <label htmlFor="objective-text" className="block text-sm font-medium">
          New Objective
        </label>
        <textarea
          id="objective-text"
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={3}
          aria-invalid={inputError ? true : undefined}
          aria-describedby={inputError ? "objective-error" : undefined}
          placeholder="Describe what you want to achieve"
          className="w-full rounded-md border bg-background p-2 text-sm"
        />
        {inputError ? (
          <p id="objective-error" role="alert" className="text-sm text-red-600">
            {inputError}
          </p>
        ) : null}
        <button
          type="submit"
          disabled={submitting}
          className="rounded-md bg-primary px-3 py-1.5 text-sm text-primary-foreground disabled:opacity-50"
        >
          {submitting ? "Submitting…" : "Submit Objective"}
        </button>
      </form>

      <div className="grid gap-4 sm:grid-cols-2" aria-label="Attention counts">
        <Link
          href="/approvals"
          className="rounded-md border p-4 hover:bg-muted"
          data-testid="pending-approvals"
        >
          <div className="text-3xl font-semibold">{dashboard?.pending_approval_count ?? "–"}</div>
          <div className="text-sm text-muted-foreground">Pending approvals</div>
        </Link>
        <div className="rounded-md border p-4" data-testid="blocked-tasks">
          <div className="text-3xl font-semibold">{dashboard?.blocked_task_count ?? "–"}</div>
          <div className="text-sm text-muted-foreground">Blocked tasks</div>
        </div>
      </div>

      <div>
        <h2 className="mb-2 text-lg font-semibold">Objectives</h2>
        {loadError ? (
          <p role="alert" className="text-sm text-red-600">
            {loadError}
          </p>
        ) : loading ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">No Objectives yet.</p>
        ) : (
          <ul className="divide-y rounded-md border">
            {rows.map(({ objective, progress }) => (
              <li key={objective.id}>
                <Link
                  href={objectiveHref(objective.id)}
                  className="flex items-center justify-between gap-4 p-3 hover:bg-muted"
                >
                  <span className="font-medium">{objectiveTitle(objective)}</span>
                  <span className="text-sm text-muted-foreground">
                    {progress ? formatProgress(progress) : "Progress unavailable"}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>

      {dashboard ? (
        <div data-testid="dashboard-summary">
          <h2 className="mb-2 text-lg font-semibold">Summary</h2>
          <dl className="grid gap-4 sm:grid-cols-3">
            <Stat label="Completed Tasks" value={dashboard.completed_task_count} />
            <Stat label="Artifacts" value={dashboard.artifact_count} />
            <Stat label="Verification records" value={dashboard.verification_record_count} />
          </dl>
          {dashboard.resolved_blockers.length > 0 ? (
            <div className="mt-4">
              <h3 className="text-sm font-medium">Resolved blockers</h3>
              <ul className="list-disc pl-5 text-sm text-muted-foreground">
                {dashboard.resolved_blockers.map((b) => (
                  <li key={b.id}>{b.missing_information}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-md border p-4">
      <dd className="text-2xl font-semibold">{value}</dd>
      <dt className="text-sm text-muted-foreground">{label}</dt>
    </div>
  );
}
