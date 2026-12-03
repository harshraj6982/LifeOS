"use client";

import { WorkspaceHeader } from "@/components/workspace-header";
import { Check, Copy, Download, FolderOpen } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ArtifactContent } from "@/components/artifact-workspace/artifact-content";
import { VerificationBadge } from "@/components/artifact-workspace/verification-badge";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api";
import {
  ARTIFACT_TYPES,
  ARTIFACT_TYPE_LABELS,
  artifactFileName,
  artifactToMarkdown,
  filterByType,
  groupByObjective,
} from "@/lib/artifacts";
import type { Artifact, ArtifactType, Objective, VerificationRecord } from "@/lib/types";

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : "Something went wrong.";
}

export function ArtifactWorkspace() {
  const [objectives, setObjectives] = useState<Objective[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<ArtifactType | "all">("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [verification, setVerification] = useState<VerificationRecord | null>(null);
  const [copied, setCopied] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const objs = await api.listObjectives();
        const lists = await Promise.all(objs.map((o) => api.listArtifacts(o.id)));
        if (cancelled) return;
        setObjectives(objs);
        setArtifacts(lists.flat());
      } catch (e) {
        if (!cancelled) setError(errorText(e));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const groups = useMemo(
    () => groupByObjective(filterByType(artifacts, filter), objectives),
    [artifacts, objectives, filter],
  );
  const selected = artifacts.find((a) => a.id === selectedId) ?? null;
  const selectedVerificationId = selected?.verification_record_id ?? null;
  const selectedKey = selected ? `${selected.id}:${selected.version}` : null;

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setVerification(null);
    setCopied(false);
    setActionError(null);
    if (!selectedKey || !selectedVerificationId) return;
    const [id] = selectedKey.split(":");
    let cancelled = false;
    api
      .getArtifactVerification(id)
      .then((v) => {
        if (!cancelled) setVerification(v);
      })
      .catch((e) => {
        if (!cancelled && !(e instanceof ApiError && e.status === 404)) {
          setActionError(errorText(e));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selectedKey, selectedVerificationId]);

  const copy = useCallback(async () => {
    if (!selected) return;
    try {
      await navigator.clipboard.writeText(selected.content);
      setCopied(true);
      setActionError(null);
    } catch {
      setActionError("Could not copy to the clipboard.");
    }
  }, [selected]);

  const download = useCallback(() => {
    if (!selected) return;
    const blob = new Blob([artifactToMarkdown(selected, verification)], {
      type: "text/markdown;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = artifactFileName(selected);
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }, [selected, verification]);

  return (
    <section className="workspace-page">
      <WorkspaceHeader icon={FolderOpen} title="Artifacts" description="Read, verify, and export the documents your tasks produce.">
        <label className="flex items-center gap-2 text-sm">
          Type
          <select
            className="rounded border bg-background px-2 py-1"
            value={filter}
            onChange={(e) => setFilter(e.target.value as ArtifactType | "all")}
          >
            <option value="all">All types</option>
            {ARTIFACT_TYPES.map((t) => (
              <option key={t} value={t}>
                {ARTIFACT_TYPE_LABELS[t]}
              </option>
            ))}
          </select>
        </label>
      </WorkspaceHeader>

      {error ? (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      ) : null}
      {loading ? <p className="text-sm text-muted-foreground">Loading artifacts…</p> : null}
      {!loading && !error && groups.length === 0 ? (
        <p className="empty-panel text-sm text-muted-foreground">No artifacts match this view.</p>
      ) : null}

      {groups.length > 0 && <div className="grid gap-5 lg:grid-cols-[minmax(12rem,1fr)_minmax(0,2fr)]">
        <nav aria-label="Artifacts" className="surface workspace-panel space-y-4">
          {groups.map((g) => (
            <div key={g.objectiveId}>
              <h2 className="mb-1 text-sm font-semibold">{g.objectiveText}</h2>
              <ul className="space-y-1">
                {g.artifacts.map((a) => (
                  <li key={`${a.id}:${a.version}`}>
                    <button
                      type="button"
                      aria-current={a.id === selectedId ? "true" : undefined}
                      onClick={() => setSelectedId(a.id)}
                      className={`w-full rounded border px-2 py-1 text-left text-sm ${
                        a.id === selectedId ? "bg-muted font-medium" : ""
                      }`}
                    >
                      <div>{a.title}</div>
                      <div className="text-xs text-muted-foreground">
                        {ARTIFACT_TYPE_LABELS[a.type]} · v{a.version}
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>

        <article className="surface workspace-panel" aria-live="polite">
          {selected ? (
            <div className="space-y-4">
              <header className="space-y-2">
                <h2 className="text-xl font-semibold">{selected.title}</h2>
                <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                  <span>{ARTIFACT_TYPE_LABELS[selected.type]}</span>
                  <span>v{selected.version}</span>
                  {verification ? <VerificationBadge outcome={verification.outcome} /> : null}
                </div>
                <div className="flex gap-2">
                  <Button type="button" variant="outline" size="sm" onClick={copy}>
                    {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
                    {copied ? "Copied" : "Copy"}
                  </Button>
                  <Button type="button" variant="outline" size="sm" onClick={download}>
                    <Download aria-hidden="true" />
                    Download Markdown
                  </Button>
                </div>
                {actionError ? (
                  <p role="alert" className="text-sm text-red-700">
                    {actionError}
                  </p>
                ) : null}
              </header>
              <ArtifactContent artifact={selected} />
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">Select an artifact to read it.</p>
          )}
        </article>
      </div>}
    </section>
  );
}
