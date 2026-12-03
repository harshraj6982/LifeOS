"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowRight, ArrowUpRight, BadgeCheck, BriefcaseBusiness, ChevronRight, CircleCheck, CirclePause, FileStack, Focus, ListChecks, Orbit, PenLine, ShieldCheck, Sparkles, Telescope } from "lucide-react";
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
  const input = useRef<HTMLTextAreaElement>(null);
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

  function useExample() {
    setText("I'm attending a job interview next Thursday. Help me prepare everything.");
    setInputError(null);
    input.current?.focus();
  }

  return (
    <div className="command-center">
      <header className="atlas-banner">
        <div className="banner-copy">
          <Sparkles className="banner-stars" size={24} strokeWidth={1.25} aria-hidden="true" />
          <h1>Command center</h1>
          <p>Turn a goal into a plan you can review, run, and verify.</p>
        </div>
      </header>

      <div className="command-grid">
        <section className="surface composer">
          <h2 className="section-title"><span className="title-icon violet"><PenLine /></span>New objective</h2>
          <form onSubmit={onSubmit} noValidate>
            <label className="sr-only" htmlFor="objective-text">Describe your objective</label>
            <textarea id="objective-text" ref={input} value={text} onChange={(e) => setText(e.target.value)}
              rows={2} aria-invalid={inputError ? true : undefined}
              aria-describedby={inputError ? "objective-error" : undefined}
              placeholder="What would you like to achieve?" />
            {inputError && <p id="objective-error" role="alert" className="form-error">{inputError}</p>}
            <div className="composer-actions">
              <button type="button" className="example-button" onClick={useExample} disabled={submitting}>
                <BriefcaseBusiness size={14} aria-hidden="true" /> Try interview prep
              </button>
              <button type="submit" className="primary-action" disabled={submitting}>
                {submitting ? "Creating…" : "Create objective"}<ArrowRight size={15} aria-hidden="true" />
              </button>
            </div>
          </form>
        </section>
        <section className="surface attention" aria-label="Attention counts">
          <h2 className="section-title"><span className="title-icon amber"><Focus /></span>Needs attention</h2>
          <Link href="/approvals" className="attention-row" data-testid="pending-approvals">
            <ShieldCheck size={18} aria-hidden="true" /><span>Pending approvals</span>
            <strong>{dashboard?.pending_approval_count ?? "–"}</strong><ChevronRight size={14} aria-hidden="true" />
          </Link>
          <div className="attention-row" data-testid="blocked-tasks">
            <CirclePause size={18} aria-hidden="true" /><span>Blocked tasks</span><strong>{dashboard?.blocked_task_count ?? "–"}</strong>
          </div>
        </section>
      </div>

      <section className="objectives-section">
        <div className="section-heading">
          <h2>Your objectives</h2>
          <Link href="/history" className="text-link">View history <ArrowUpRight size={15} aria-hidden="true" /></Link>
        </div>
        {loadError ? (
          <div className="empty-panel" role="alert">
            <span className="empty-icon"><Orbit aria-hidden="true" /></span>
            <div><h3>Workspace unavailable</h3><p>{loadError}</p></div>
            <button className="text-link ml-auto" onClick={() => void load()}>Retry</button>
          </div>
        ) : loading ? (
          <div className="empty-panel" role="status">Loading objectives…</div>
        ) : rows.length === 0 ? (
          <div className="empty-panel">
            <span className="empty-icon"><Telescope aria-hidden="true" /></span>
            <div><h3>No objectives yet</h3><p>Create your first objective above to start building a plan.</p></div>
          </div>
        ) : (
          <ul className="objective-list surface">
            {rows.map(({ objective, progress }) => (
              <li key={objective.id}>
                <Link href={objectiveHref(objective.id)} className="objective-row">
                  <span className="title-icon violet"><ListChecks /></span>
                  <div><h3>{objectiveTitle(objective)}</h3><p>{progress ? formatProgress(progress) : "Progress unavailable"}</p></div>
                  <ArrowUpRight size={17} className="ml-auto shrink-0" aria-hidden="true" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      {dashboard && (
        <section data-testid="dashboard-summary" className="summary-section">
          <div className="section-heading"><h2>Workspace totals</h2></div>
          <dl className="stats-grid">
            {[
              { label: "Completed tasks", value: dashboard.completed_task_count, icon: CircleCheck, color: "mint" },
              { label: "Artifacts", value: dashboard.artifact_count, icon: FileStack, color: "violet" },
              { label: "Verification records", value: dashboard.verification_record_count, icon: BadgeCheck, color: "blue" },
            ].map(({ label, value, icon: Icon, color }) => (
              <div className="stat surface" key={label}>
                <span className={`title-icon ${color}`}><Icon aria-hidden="true" /></span>
                <dt>{label}</dt><dd>{value}</dd>
              </div>
            ))}
          </dl>
          {dashboard.resolved_blockers.length > 0 && (
            <div className="surface resolved-blockers">
              <h3>Resolved blockers</h3>
              <ul className="list-disc pl-5 text-sm text-muted-foreground">
                {dashboard.resolved_blockers.map((b) => <li key={b.id}>{b.missing_information}</li>)}
              </ul>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
