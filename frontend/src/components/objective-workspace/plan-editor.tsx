"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api";
import { validatePlanEdit } from "@/lib/graph";
import type { AgentRole, Plan, Task } from "@/lib/types";

const AGENTS: AgentRole[] = ["research_agent", "execution_agent", "verification_agent", "replanning_agent"];

function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

function newTask(): Task {
  return {
    id: crypto.randomUUID(),
    title: "",
    description: "",
    dependencies: [],
    estimated_effort: "1h",
    priority: 3,
    deadline: null,
    assigned_agent: "execution_agent",
    task_status: "planned",
    expected_output: "",
    inputs: {},
    outputs: {},
    execution_permissions: [],
    error: null,
    verification_record_id: null,
  };
}

/** Edit Tasks and Dependencies of the current Plan; saving creates a new Plan_Version (Req 3.2-3.6). */
export function PlanEditor({
  plan,
  onSaved,
  onCancel,
}: {
  plan: Plan;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<Task[]>(() => plan.tasks.map((t) => ({ ...t, dependencies: [...t.dependencies] })));
  const [serverError, setServerError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const validation = validatePlanEdit(draft, plan.tasks);
  const patch = (id: string, p: Partial<Task>) =>
    setDraft((d) => d.map((t) => (t.id === id ? { ...t, ...p } : t)));

  function removeTask(id: string) {
    // Dependencies on the removed Task are kept so the dependents are listed until the User resolves them.
    setDraft((d) => d.filter((t) => t.id !== id));
  }

  function dropDependency(taskId: string, depId: string) {
    setDraft((d) =>
      d.map((t) => (t.id === taskId ? { ...t, dependencies: t.dependencies.filter((x) => x !== depId) } : t)),
    );
  }

  async function save() {
    setBusy(true);
    setServerError(null);
    try {
      await api.editPlan(plan.objective_id, { objective_statement: plan.objective_statement, tasks: draft });
      onSaved();
    } catch (e) {
      setServerError(e instanceof ApiError || e instanceof Error ? e.message : "Could not save the plan.");
    } finally {
      setBusy(false);
    }
  }

  const titleOf = (id: string) =>
    draft.find((t) => t.id === id)?.title || plan.tasks.find((t) => t.id === id)?.title || id;

  return (
    <div className="space-y-3" data-testid="plan-editor">
      <ul className="space-y-3">
        {draft.map((t) => (
          <li key={t.id} className="space-y-2 rounded-md border p-3 text-sm">
            <div className="flex gap-2">
              <input
                aria-label="Task title"
                className="flex-1 rounded-md border bg-background px-2 py-1"
                value={t.title}
                onChange={(e) => patch(t.id, { title: e.target.value })}
                placeholder="Title"
              />
              <Button type="button" variant="destructive" size="sm" onClick={() => removeTask(t.id)}>
                Remove
              </Button>
            </div>
            <textarea
              aria-label="Task description"
              className="w-full rounded-md border bg-background px-2 py-1"
              value={t.description}
              onChange={(e) => patch(t.id, { description: e.target.value })}
              placeholder="Description"
              rows={2}
            />
            <div className="flex flex-wrap gap-3">
              <label className="flex items-center gap-1">
                Agent
                <select
                  className="rounded-md border bg-background px-1 py-1"
                  value={t.assigned_agent}
                  onChange={(e) => patch(t.id, { assigned_agent: e.target.value as AgentRole })}
                >
                  {AGENTS.map((a) => (
                    <option key={a} value={a}>
                      {a.replace(/_/g, " ")}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex items-center gap-1">
                Priority
                <input
                  type="number"
                  className="w-16 rounded-md border bg-background px-1 py-1"
                  value={t.priority}
                  onChange={(e) => patch(t.id, { priority: Number(e.target.value) })}
                />
              </label>
              <label className="flex items-center gap-1">
                Deadline
                <input
                  type="datetime-local"
                  className="rounded-md border bg-background px-1 py-1"
                  value={toLocalInput(t.deadline)}
                  onChange={(e) =>
                    patch(t.id, { deadline: e.target.value ? new Date(e.target.value).toISOString() : null })
                  }
                />
              </label>
              <label className="flex items-center gap-1">
                Effort
                <input
                  className="w-20 rounded-md border bg-background px-1 py-1"
                  value={t.estimated_effort}
                  onChange={(e) => patch(t.id, { estimated_effort: e.target.value })}
                />
              </label>
            </div>
            <label className="block">
              Expected output
              <input
                className="mt-1 w-full rounded-md border bg-background px-2 py-1"
                value={t.expected_output}
                onChange={(e) => patch(t.id, { expected_output: e.target.value })}
              />
            </label>
            <fieldset>
              <legend className="font-medium">Depends on</legend>
              <div className="flex flex-wrap gap-x-4 gap-y-1">
                {draft
                  .filter((o) => o.id !== t.id)
                  .map((o) => (
                    <label key={o.id} className="flex items-center gap-1">
                      <input
                        type="checkbox"
                        checked={t.dependencies.includes(o.id)}
                        onChange={(e) =>
                          patch(t.id, {
                            dependencies: e.target.checked
                              ? [...t.dependencies, o.id]
                              : t.dependencies.filter((x) => x !== o.id),
                          })
                        }
                      />
                      {o.title || "(untitled)"}
                    </label>
                  ))}
              </div>
              {t.dependencies
                .filter((d) => !draft.some((o) => o.id === d))
                .map((d) => (
                  <p key={d} className="mt-1 text-destructive">
                    Depends on removed Task &ldquo;{titleOf(d)}&rdquo;{" "}
                    <Button type="button" variant="outline" size="xs" onClick={() => dropDependency(t.id, d)}>
                      Remove dependency
                    </Button>
                  </p>
                ))}
            </fieldset>
          </li>
        ))}
      </ul>

      {validation.errors.length ? (
        <ul role="alert" className="list-disc pl-5 text-sm text-destructive">
          {validation.errors.map((m) => (
            <li key={m}>{m}</li>
          ))}
        </ul>
      ) : null}
      {serverError ? (
        <p role="alert" className="text-sm text-destructive">
          {serverError}
        </p>
      ) : null}

      <div className="flex gap-2">
        <Button type="button" variant="outline" onClick={() => setDraft((d) => [...d, newTask()])}>
          Add Task
        </Button>
        <Button type="button" onClick={save} disabled={busy || validation.errors.length > 0}>
          {busy ? "Saving…" : "Save plan"}
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
