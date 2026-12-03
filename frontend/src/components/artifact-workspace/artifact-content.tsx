import { artifactEvidence, parseResearchResult } from "@/lib/artifacts";
import type { Artifact, Evidence } from "@/lib/types";

function EvidenceItem({ e }: { e: Evidence }) {
  return (
    <li className="text-sm">
      <a
        href={e.source_url}
        target="_blank"
        rel="noreferrer noopener"
        className="font-medium underline"
      >
        {e.source_title || e.source_url}
      </a>
      {e.is_fallback_data ? (
        <span className="ml-2 rounded border px-1 text-xs">Fallback_Data</span>
      ) : null}
      <div className="text-xs text-muted-foreground">Retrieved {e.retrieved_at}</div>
      {e.excerpt ? <p className="mt-0.5 text-muted-foreground">{e.excerpt}</p> : null}
    </li>
  );
}

/** Readable Artifact content plus a visible list of source references (Req 6.4, 17.2). */
export function ArtifactContent({ artifact }: { artifact: Artifact }) {
  const research =
    artifact.type === "research_document" ? parseResearchResult(artifact.content) : null;
  const evidence = artifactEvidence(artifact);

  return (
    <div className="space-y-4">
      {research ? (
        <div className="space-y-4">
          {research.sections.map((s, i) => (
            <section key={i}>
              <h3 className="font-semibold">{s.heading}</h3>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">
                {s.claims.map((c, j) => (
                  <li key={j}>
                    {c.text}
                    {c.evidence.map((e, k) => (
                      <a
                        key={k}
                        href={e.source_url}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="ml-1 text-xs underline"
                      >
                        [{k + 1}]
                      </a>
                    ))}
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {research.open_questions.length > 0 ? (
            <section>
              <h3 className="font-semibold">Open questions</h3>
              <ul className="mt-1 list-disc pl-5 text-sm">
                {research.open_questions.map((q, i) => (
                  <li key={i}>{q}</li>
                ))}
              </ul>
            </section>
          ) : null}
          {research.unsupported_claims.length > 0 ? (
            <section>
              <h3 className="font-semibold">Unsupported claims</h3>
              <ul className="mt-1 list-disc pl-5 text-sm">
                {research.unsupported_claims.map((q, i) => (
                  <li key={i}>{q}</li>
                ))}
              </ul>
            </section>
          ) : null}
        </div>
      ) : (
        <div className="whitespace-pre-wrap text-sm">{artifact.content}</div>
      )}
      <section aria-label="Sources">
        <h3 className="font-semibold">Sources</h3>
        {evidence.length === 0 ? (
          <p className="text-sm text-muted-foreground">No source references.</p>
        ) : (
          <ul className="mt-1 space-y-2">
            {evidence.map((e, i) => (
              <EvidenceItem key={i} e={e} />
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
