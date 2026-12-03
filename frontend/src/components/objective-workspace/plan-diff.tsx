"use client";

import type { PlanDiff } from "@/lib/graph";

export function PlanDiffSummary({ diff, from, to }: { diff: PlanDiff; from: number; to: number }) {
  const empty = !diff.added.length && !diff.removed.length && !diff.modified.length;
  return (
    <div className="text-sm" data-testid="plan-diff">
      <p className="text-muted-foreground">
        Changes from version {from} to version {to}
      </p>
      {empty ? <p>No Task changes.</p> : null}
      {diff.added.length ? (
        <div>
          <h3 className="font-medium">Added ({diff.added.length})</h3>
          <ul className="list-disc pl-5">
            {diff.added.map((t) => (
              <li key={t.id}>{t.title}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {diff.removed.length ? (
        <div>
          <h3 className="font-medium">Removed ({diff.removed.length})</h3>
          <ul className="list-disc pl-5">
            {diff.removed.map((t) => (
              <li key={t.id}>{t.title}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {diff.modified.length ? (
        <div>
          <h3 className="font-medium">Modified ({diff.modified.length})</h3>
          <ul className="list-disc pl-5">
            {diff.modified.map((m) => (
              <li key={m.after.id}>
                {m.after.title} <span className="text-muted-foreground">({m.fields.join(", ")})</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
