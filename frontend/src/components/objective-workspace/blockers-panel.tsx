"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { buildBlockerInformation, groupOpenBlockers, type BlockerGroup } from "@/lib/blockers";
import type { Task, Uuid } from "@/lib/types";
import { formatDate } from "./task-list";

function BlockerForm({
  objectiveId,
  group,
  onDone,
}: {
  objectiveId: Uuid;
  group: BlockerGroup;
  onDone: () => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const information = buildBlockerInformation(group.fields, values);
  const empty = Object.keys(information).length === 0;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (empty) return;
    setBusy(true);
    setMessage(null);
    try {
      // Backend keys the supplied information by each missing field name.
      const res = await api.supplyBlockerInformation(objectiveId, group.taskId, information);
      if (res.resumed) {
        setValues({});
      } else {
        setMessage(`Still missing: ${res.still_missing.join(", ") || group.fields.join(", ")}`);
      }
      onDone();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Could not submit the information.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="mt-2 space-y-2">
      {group.fields.map((f, i) => (
        <div key={f} className="flex flex-wrap items-center gap-2">
          <label className="text-sm" htmlFor={`blocker-${group.taskId}-${i}`}>
            {f}
          </label>
          <input
            id={`blocker-${group.taskId}-${i}`}
            className="min-w-48 flex-1 rounded-md border bg-background px-2 py-1 text-sm"
            value={values[f] ?? ""}
            onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))}
            placeholder="Provide the missing information"
          />
        </div>
      ))}
      <Button type="submit" size="sm" disabled={busy || empty}>
        {busy ? "Submitting…" : "Submit"}
      </Button>
      {message ? (
        <p role="alert" className="text-sm text-destructive">
          {message}
        </p>
      ) : null}
    </form>
  );
}

export function BlockersPanel({
  objectiveId,
  blockers,
  tasks,
  readOnly,
  onChanged,
}: {
  objectiveId: Uuid;
  blockers: import("@/lib/types").Blocker[];
  tasks: Task[];
  readOnly: boolean;
  onChanged: () => void;
}) {
  const groups = groupOpenBlockers(blockers);
  if (!groups.length) return <p className="text-sm text-muted-foreground">No open Blockers.</p>;
  return (
    <ul className="space-y-3">
      {groups.map((g) => (
        <li key={g.taskId} data-blocker={g.blockers[0].id} className="rounded-md border border-amber-600 p-3 text-sm">
          <p className="font-medium">{tasks.find((t) => t.id === g.taskId)?.title ?? "Task"}</p>
          <p>
            <span className="text-muted-foreground">Needs: </span>
            {g.fields.join(", ")}
          </p>
          <p className="text-xs text-muted-foreground">Since {formatDate(g.blockers[0].created_at)}</p>
          {readOnly ? null : <BlockerForm objectiveId={objectiveId} group={g} onDone={onChanged} />}
        </li>
      ))}
    </ul>
  );
}
