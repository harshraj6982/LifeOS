"use client";

import { WorkspaceHeader } from "@/components/workspace-header";

import { useEffect, useMemo, useState } from "react";
import { Activity, Database, WifiOff, Wifi } from "lucide-react";
import { api } from "@/lib/api";
import { orderEvents } from "@/lib/event-order";
import { useEventStream } from "@/lib/use-event-stream";
import type { Objective, Uuid } from "@/lib/types";

export function LiveExecutionView() {
  const [objectives, setObjectives] = useState<Objective[]>([]);
  const [objectiveId, setObjectiveId] = useState<Uuid | "">("");
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .listObjectives()
      .then((list) => {
        if (cancelled) return;
        setObjectives(list);
        setObjectiveId((cur) => cur || list[0]?.id || "");
      })
      .catch((e: unknown) => {
        if (!cancelled) setLoadError(e instanceof Error ? e.message : "Failed to load objectives");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const { events, state } = useEventStream(objectiveId || null);
  const ordered = useMemo(() => orderEvents(events), [events]);
  const disconnected = objectiveId !== "" && state === "disconnected";

  return (
    <section className="workspace-page">
      <WorkspaceHeader icon={Activity} title="Live execution" description="Follow task updates as your plan runs." />

      <div className="surface workspace-panel flex flex-wrap items-center gap-4">
        <label className="flex items-center gap-2 text-sm">
          <span>Objective</span>
          <select
            className="rounded border px-2 py-1"
            value={objectiveId}
            onChange={(e) => setObjectiveId(e.target.value)}
            disabled={objectives.length === 0}
          >
            {objectives.length === 0 && <option value="">No objectives</option>}
            {objectives.map((o) => (
              <option key={o.id} value={o.id}>
                {o.text}
              </option>
            ))}
          </select>
        </label>

        {objectiveId && (
          <span
            role="status"
            data-state={state}
            className="inline-flex items-center gap-1 text-sm font-medium"
          >
            {state === "connected" ? (
              <Wifi aria-hidden="true" className="size-4" />
            ) : (
              <WifiOff aria-hidden="true" className="size-4" />
            )}
            {state === "connected"
              ? "Connected"
              : state === "connecting"
                ? "Connecting…"
                : "Disconnected – reconnecting"}
          </span>
        )}
      </div>

      {loadError && <p role="alert">{loadError}</p>}
      {disconnected && (
        <p role="alert" className="rounded border border-red-400 p-2 text-sm">
          Connection lost. Missed events will be reloaded when the connection returns.
        </p>
      )}

      {ordered.length === 0 ? (
        <p className="empty-panel text-sm text-muted-foreground">
          {objectiveId ? "No events yet." : "Select an objective to watch its activity."}
        </p>
      ) : (
        <ol className="surface divide-y" aria-label="Execution events">
          {ordered.map((e) => (
            <li key={e.id} className="flex flex-wrap items-baseline gap-3 p-4 text-sm">
              <time dateTime={e.occurred_at} className="font-mono text-xs">
                {new Date(e.occurred_at).toLocaleTimeString()}
              </time>
              <span className="font-medium">{e.source}</span>
              <span className="flex-1">{e.description}</span>
              {e.is_fallback_data && (
                <span className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs">
                  <Database aria-hidden="true" className="size-3" />
                  Fallback data
                </span>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
