"use client";

import { WorkspaceHeader } from "@/components/workspace-header";
import { Waypoints } from "lucide-react";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { diffPlans } from "@/lib/graph";
import type { Blocker, Objective, Plan, Uuid } from "@/lib/types";
import { useEventStream } from "@/lib/use-event-stream";
import { BlockersPanel } from "./blockers-panel";
import { ExecutionGraph } from "./execution-graph";
import { PlanDiffSummary } from "./plan-diff";
import { PlanEditor } from "./plan-editor";
import { TaskDetail } from "./task-detail";
import { TaskList } from "./task-list";
import { Timeline } from "./timeline";

/** Fallback refresh while the event stream is not connected, keeping updates within 2 s (Req 15.5). */
const POLL_MS = 2000;

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="surface workspace-panel space-y-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export function ObjectiveWorkspace({
  objectiveId,
  readOnly = false,
}: {
  objectiveId: Uuid;
  /** Hides edit, start and Blocker input controls (used by Memory_History_View). */
  readOnly?: boolean;
}) {
  const [objective, setObjective] = useState<Objective | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [previous, setPrevious] = useState<Plan | null>(null);
  const [blockers, setBlockers] = useState<Blocker[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<Uuid | null>(null);
  const [editing, setEditing] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const { events, connected } = useEventStream(objectiveId);
  const latest = useRef(0);

  const load = useCallback(async () => {
    const ticket = ++latest.current;
    try {
      const [o, p, b, versions] = await Promise.all([
        api.getObjective(objectiveId),
        api.getPlan(objectiveId),
        api.listBlockers(objectiveId),
        api.listPlanVersions(objectiveId),
      ]);
      if (ticket !== latest.current) return;
      setObjective(o);
      setPlan(p);
      setBlockers(b);
      setPrevious(versions.filter((v) => v.version < p.version).sort((x, y) => y.version - x.version)[0] ?? null);
      setLoadError(null);
    } catch (e) {
      if (ticket === latest.current) setLoadError(e instanceof Error ? e.message : "Could not load the Objective.");
    }
  }, [objectiveId]);

  // Initial load, and a refresh on every new Execution_Event.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load, events.length]);

  useEffect(() => {
    if (connected) return;
    const t = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(t);
  }, [connected, load]);

  const diff = useMemo(() => (plan && previous ? diffPlans(previous.tasks, plan.tasks) : null), [plan, previous]);
  const selected = plan?.tasks.find((t) => t.id === selectedId) ?? null;
  const notStarted = !!plan && plan.tasks.every((t) => t.task_status === "planned") && events.length === 0;

  async function start() {
    setStarting(true);
    setStartError(null);
    try {
      await api.startPlan(objectiveId);
      await load();
    } catch (e) {
      setStartError(e instanceof Error ? e.message : "Could not start execution.");
    } finally {
      setStarting(false);
    }
  }

  if (loadError && !plan) {
    return (
      <p role="alert" className="text-destructive">
        {loadError}
      </p>
    );
  }
  if (!plan || !objective) return <p className="text-muted-foreground">Loading…</p>;

  return (
    <div className="workspace-page">
      <WorkspaceHeader icon={Waypoints} title="Objective workspace" description={plan.objective_statement || objective.text}>
        <p className="text-xs text-muted-foreground">
          Plan version {plan.version}
          {readOnly ? " · read-only" : ""}
          {!connected ? " · live updates disconnected" : ""}
        </p>
      </WorkspaceHeader>

      {!readOnly ? (
        <Section title="Plan">
          {editing ? (
            <PlanEditor
              key={plan.version}
              plan={plan}
              onCancel={() => setEditing(false)}
              onSaved={() => {
                setEditing(false);
                void load();
              }}
            />
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              {notStarted ? (
                <>
                  <p className="text-sm">Review the plan. Nothing runs until you start execution.</p>
                  <Button variant="outline" onClick={() => setEditing(true)}>
                    Edit plan
                  </Button>
                  <Button onClick={start} disabled={starting || plan.tasks.length === 0}>
                    {starting ? "Starting…" : "Start execution"}
                  </Button>
                </>
              ) : (
                <p className="text-sm text-muted-foreground">Execution has started.</p>
              )}
            </div>
          )}
          {startError ? (
            <p role="alert" className="text-sm text-destructive">
              {startError}
            </p>
          ) : null}
        </Section>
      ) : null}

      {diff && previous ? (
        <Section title="Plan changes">
          <PlanDiffSummary diff={diff} from={previous.version} to={plan.version} />
        </Section>
      ) : null}

      <Section title="Execution graph">
        <ExecutionGraph tasks={plan.tasks} selectedId={selectedId} onSelect={setSelectedId} />
      </Section>

      <Section title="Tasks">
        <TaskList tasks={plan.tasks} selectedId={selectedId} onSelect={setSelectedId} />
      </Section>

      <Section title="Blockers">
        <BlockersPanel
          objectiveId={objectiveId}
          blockers={blockers}
          tasks={plan.tasks}
          readOnly={readOnly}
          onChanged={() => void load()}
        />
      </Section>

      <Section title="Timeline">
        <Timeline tasks={plan.tasks} events={events} />
      </Section>

      {selected ? (
        <Section title="Task detail">
          <TaskDetail task={selected} refreshKey={String(events.length)} />
        </Section>
      ) : null}
    </div>
  );
}
