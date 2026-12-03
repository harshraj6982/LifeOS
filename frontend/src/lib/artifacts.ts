import type {
  Artifact,
  ArtifactType,
  Evidence,
  Objective,
  Uuid,
  VerificationRecord,
} from "@/lib/types";

export const ARTIFACT_TYPES: readonly ArtifactType[] = [
  "research_document",
  "preparation_guide",
  "checklist",
  "schedule",
  "email_draft",
  "agenda",
  "task_summary",
];

export const ARTIFACT_TYPE_LABELS: Record<ArtifactType, string> = {
  research_document: "Research document",
  preparation_guide: "Preparation guide",
  checklist: "Checklist",
  schedule: "Schedule",
  email_draft: "Email draft",
  agenda: "Agenda",
  task_summary: "Task summary",
};

/** Mirrors backend ResearchResult (agents/research_agent.py). */
export interface ResearchClaim {
  text: string;
  evidence: Evidence[];
}
export interface ResearchSection {
  heading: string;
  claims: ResearchClaim[];
}
export interface ResearchResultView {
  sections: ResearchSection[];
  evidence: Evidence[];
  open_questions: string[];
  unsupported_claims: string[];
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/**
 * Parse a research_document's canonical JSON content. Returns null when the
 * content is not a ResearchResult, so callers fall back to showing raw text.
 */
export function parseResearchResult(content: string): ResearchResultView | null {
  let raw: unknown;
  try {
    raw = JSON.parse(content);
  } catch {
    return null;
  }
  if (!isRecord(raw) || !Array.isArray(raw.sections)) return null;
  const strings = (v: unknown): string[] =>
    Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
  const evidences = (v: unknown): Evidence[] =>
    Array.isArray(v) ? (v.filter(isRecord) as unknown as Evidence[]) : [];
  const sections: ResearchSection[] = [];
  for (const s of raw.sections) {
    if (!isRecord(s) || typeof s.heading !== "string") return null;
    const claims: ResearchClaim[] = [];
    for (const c of Array.isArray(s.claims) ? s.claims : []) {
      if (!isRecord(c) || typeof c.text !== "string") return null;
      claims.push({ text: c.text, evidence: evidences(c.evidence) });
    }
    sections.push({ heading: s.heading, claims });
  }
  return {
    sections,
    evidence: evidences(raw.evidence),
    open_questions: strings(raw.open_questions),
    unsupported_claims: strings(raw.unsupported_claims),
  };
}

/** The Evidence list shown for an Artifact: its own, else the ResearchResult's. */
export function artifactEvidence(artifact: Artifact): Evidence[] {
  if (artifact.evidence.length > 0) return artifact.evidence;
  if (artifact.type === "research_document") {
    return parseResearchResult(artifact.content)?.evidence ?? [];
  }
  return [];
}

export interface ObjectiveGroup {
  objectiveId: Uuid;
  objectiveText: string;
  artifacts: Artifact[];
}

/** Group Artifacts by Objective, following the order of `objectives`; empty groups are omitted. */
export function groupByObjective(
  artifacts: readonly Artifact[],
  objectives: readonly Pick<Objective, "id" | "text">[],
): ObjectiveGroup[] {
  const groups = new Map<Uuid, ObjectiveGroup>();
  for (const o of objectives) {
    groups.set(o.id, { objectiveId: o.id, objectiveText: o.text, artifacts: [] });
  }
  for (const a of artifacts) {
    let g = groups.get(a.objective_id);
    if (!g) {
      g = { objectiveId: a.objective_id, objectiveText: a.objective_id, artifacts: [] };
      groups.set(a.objective_id, g);
    }
    g.artifacts.push(a);
  }
  return [...groups.values()].filter((g) => g.artifacts.length > 0);
}

export function filterByType(
  artifacts: readonly Artifact[],
  type: ArtifactType | "all",
): Artifact[] {
  return type === "all" ? [...artifacts] : artifacts.filter((a) => a.type === type);
}

export type OutcomeIconName = "circle-check" | "circle-x";
export interface OutcomeMeta {
  label: string;
  icon: OutcomeIconName;
  className: string;
}

/** Verification outcome as icon plus text (never colour alone). */
export function outcomeMeta(outcome: VerificationRecord["outcome"]): OutcomeMeta {
  return outcome === "pass"
    ? {
        label: "Verified: pass",
        icon: "circle-check",
        className: "border-green-600/40 bg-green-50 text-green-800",
      }
    : {
        label: "Verification: fail",
        icon: "circle-x",
        className: "border-red-600/40 bg-red-50 text-red-800",
      };
}

function evidenceLine(e: Evidence): string {
  const title = e.source_title || e.source_url;
  const label = e.is_fallback_data ? " (Fallback_Data)" : "";
  const excerpt = e.excerpt ? ` — ${e.excerpt}` : "";
  return `- [${title}](${e.source_url})${label}, retrieved ${e.retrieved_at}${excerpt}`;
}

function evidenceSection(evidence: readonly Evidence[]): string[] {
  if (evidence.length === 0) return [];
  return ["", "## Sources", "", ...evidence.map(evidenceLine)];
}

/** Readable Markdown body for a ResearchResult. */
export function researchResultToMarkdown(r: ResearchResultView): string {
  const lines: string[] = [];
  for (const s of r.sections) {
    lines.push(`## ${s.heading}`, "");
    for (const c of s.claims) {
      const refs = c.evidence.map((e) => `[${e.source_title || e.source_url}](${e.source_url})`);
      lines.push(`- ${c.text}${refs.length ? ` (${refs.join(", ")})` : ""}`);
    }
    lines.push("");
  }
  if (r.open_questions.length > 0) {
    lines.push("## Open questions", "", ...r.open_questions.map((q) => `- ${q}`), "");
  }
  if (r.unsupported_claims.length > 0) {
    lines.push("## Unsupported claims", "", ...r.unsupported_claims.map((q) => `- ${q}`), "");
  }
  return lines.join("\n").trimEnd();
}

/**
 * Markdown document for download. Non-research content is included verbatim;
 * research_document JSON is rendered as readable sections. Evidence is listed
 * under "Sources" and a Verification_Record outcome is included when provided.
 */
export function artifactToMarkdown(
  artifact: Artifact,
  verification?: Pick<VerificationRecord, "outcome"> | null,
): string {
  const lines: string[] = [`# ${artifact.title}`, ""];
  lines.push(`Type: ${ARTIFACT_TYPE_LABELS[artifact.type]}  `);
  lines.push(`Version: ${artifact.version}  `);
  lines.push(`Created: ${artifact.created_at}`);
  if (verification) lines.push(`Verification: ${verification.outcome}`);
  lines.push("");

  const research = artifact.type === "research_document" ? parseResearchResult(artifact.content) : null;
  lines.push(research ? researchResultToMarkdown(research) : artifact.content);
  lines.push(...evidenceSection(artifactEvidence(artifact)));
  return lines.join("\n").trimEnd() + "\n";
}

export function artifactFileName(artifact: Pick<Artifact, "title" | "version" | "id">): string {
  const slug = artifact.title
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60);
  return `${slug || artifact.id}-v${artifact.version}.md`;
}
