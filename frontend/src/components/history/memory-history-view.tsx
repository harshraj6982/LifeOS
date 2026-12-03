"use client";

import { WorkspaceHeader } from "@/components/workspace-header";
import { History } from "lucide-react";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import {
  OBJECTIVE_STATUS_LABEL,
  buildHistoryRow,
  readOnlyObjectiveHref,
  sortHistory,
  validatePreferences,
  type HistoryRow,
} from "@/lib/history";
import type { UserPreferences } from "@/lib/types";

function errMsg(e: unknown, fallback: string): string {
  return e instanceof Error && e.message ? e.message : fallback;
}

function PastObjectives() {
  const [rows, setRows] = useState<HistoryRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const objectives = await api.listObjectives();
      const built = await Promise.all(
        objectives.map(async (o) => {
          const [tasks, artifacts] = await Promise.all([api.listTasks(o.id), api.listArtifacts(o.id)]);
          return buildHistoryRow(o, tasks, artifacts.length);
        }),
      );
      setRows(sortHistory(built));
      setError(null);
    } catch (e) {
      setError(errMsg(e, "Could not load past Objectives."));
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  return (
    <section className="surface workspace-panel overflow-auto" aria-labelledby="past-objectives">
      <h2 id="past-objectives" className="text-lg font-semibold">
        Past Objectives
      </h2>
      {error ? (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}{" "}
          <Button size="sm" variant="outline" onClick={() => void load()}>
            Retry
          </Button>
        </p>
      ) : rows === null ? (
        <p className="mt-2 text-sm text-muted-foreground">Loading…</p>
      ) : rows.length === 0 ? (
        <p className="mt-2 text-sm text-muted-foreground">No past Objectives yet.</p>
      ) : (
        <table className="mt-2 w-full text-sm">
          <thead>
            <tr className="border-b text-left">
              <th className="py-1 pr-3">Title</th>
              <th className="py-1 pr-3">Created</th>
              <th className="py-1 pr-3">Status</th>
              <th className="py-1">Artifacts</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} data-objective={r.id} className="border-b">
                <td className="py-1 pr-3">
                  <Link className="underline" href={readOnlyObjectiveHref(r.id)}>
                    {r.title}
                  </Link>
                </td>
                <td className="py-1 pr-3">{new Date(r.createdAt).toLocaleString()}</td>
                <td className="py-1 pr-3">{OBJECTIVE_STATUS_LABEL[r.status]}</td>
                <td className="py-1">{r.artifactCount}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function Preferences() {
  const [prefs, setPrefs] = useState<UserPreferences | null>(null);
  const [timeZone, setTimeZone] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [demo, setDemo] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const apply = (p: UserPreferences) => {
    setPrefs(p);
    setTimeZone(p.time_zone);
    setStart(p.working_hours[0]);
    setEnd(p.working_hours[1]);
    setDemo(p.demo_mode_enabled);
  };

  useEffect(() => {
    api
      .getPreferences()
      .then(apply)
      .catch((e) => setError(errMsg(e, "Could not load preferences.")));
  }, []);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setSaved(false);
    const invalid = validatePreferences(timeZone, start, end);
    if (invalid) {
      setError(invalid);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      let next = await api.updatePreferences({ time_zone: timeZone.trim(), working_hours: [start, end] });
      if (prefs && demo !== prefs.demo_mode_enabled) {
        const d = await api.setDemoMode(demo);
        next = { ...next, demo_mode_enabled: d.enabled };
      }
      apply(next);
      setSaved(true);
    } catch (err) {
      setError(errMsg(err, "Could not save preferences."));
    } finally {
      setBusy(false);
    }
  }

  const input = "rounded-md border bg-background px-2 py-1 text-sm";
  return (
    <section className="surface workspace-panel" aria-labelledby="preferences">
      <h2 id="preferences" className="text-lg font-semibold">
        Preferences
      </h2>
      {prefs === null && !error ? <p className="mt-2 text-sm text-muted-foreground">Loading…</p> : null}
      {prefs ? (
        <form onSubmit={save} className="mt-4 max-w-lg space-y-4">
          <div className="flex flex-col gap-1">
            <label htmlFor="pref-tz" className="text-sm">
              Time zone
            </label>
            <input id="pref-tz" className={input} value={timeZone} onChange={(e) => setTimeZone(e.target.value)} />
          </div>
          <div className="flex flex-wrap gap-3">
            <div className="flex flex-col gap-1">
              <label htmlFor="pref-start" className="text-sm">
                Working hours start
              </label>
              <input id="pref-start" type="time" className={input} value={start} onChange={(e) => setStart(e.target.value)} />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="pref-end" className="text-sm">
                Working hours end
              </label>
              <input id="pref-end" type="time" className={input} value={end} onChange={(e) => setEnd(e.target.value)} />
            </div>
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={demo} onChange={(e) => setDemo(e.target.checked)} />
            Demo mode
          </label>
          <Button type="submit" disabled={busy}>
            {busy ? "Saving…" : "Save preferences"}
          </Button>
          {saved ? (
            <p role="status" className="text-sm">
              Preferences saved.
            </p>
          ) : null}
        </form>
      ) : null}
      {error ? (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      ) : null}
    </section>
  );
}

export function MemoryHistoryView() {
  return (
    <div className="workspace-page">
      <WorkspaceHeader icon={History} title="History" description="Revisit past objectives and manage your workspace preferences." />
      <PastObjectives />
      <Preferences />
    </div>
  );
}
