"""Research_Agent: Web_Search -> evidence-backed ResearchResult -> research Artifact.

Requirements: 5.1-5.7, 6.3, 6.7.
The agent never changes Task_Status. Search failures and Document_Store failures
are raised as exceptions; the Orchestrator sets the Task ``failed`` (5.6, 6.7).
ToolAuthorizationError propagates unchanged so the Orchestrator can create a Blocker.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel

from lifeos.llm import LLMClient
from lifeos.models import Artifact, Evidence
from lifeos.persistence.repository import Repository
from lifeos.structured import ValidationFailure, parse_structured, print_structured, with_retry
from lifeos.tools import WEB_SEARCH, ToolError, ToolRegistry, call_with_fallback


class ResearchSearchError(Exception):
    """Web_Search returned an error or no results (Requirement 5.6)."""


class ArtifactSaveError(Exception):
    """Document_Store failed to save the Artifact (Requirement 6.7)."""


class Claim(BaseModel):
    text: str
    evidence: list[Evidence]


class Section(BaseModel):
    heading: str
    claims: list[Claim] = []


class ResearchResult(BaseModel):
    sections: list[Section]
    evidence: list[Evidence]
    open_questions: list[str] = []
    unsupported_claims: list[str] = []  # labeled unsupported; excluded from sections


class _DraftClaim(BaseModel):
    text: str
    source_urls: list[str] = []


class _DraftSection(BaseModel):
    heading: str
    claims: list[_DraftClaim] = []


class _Draft(BaseModel):
    sections: list[_DraftSection]
    open_questions: list[str] = []


class ResearchOutcome(BaseModel):
    artifact: Artifact
    result: ResearchResult
    used_fallback_data: bool
    validation_failures: list[dict] = []


class ResearchAgent:
    def __init__(
        self,
        llm: LLMClient,
        registry: ToolRegistry,
        repository: Repository,
        max_retries: int = 2,
    ) -> None:
        self._llm = llm
        self._registry = registry
        self._repo = repository
        self._max_retries = max_retries

    def run(
        self,
        objective_id: UUID,
        task_id: UUID,
        query: str,
        title: str | None = None,
        demo_mode: bool = False,
        record_live_failure=None,
    ) -> ResearchOutcome:
        results, used_fallback = self._search(query, demo_mode, record_live_failure)
        retrieved_at = datetime.now(timezone.utc)
        by_url = {
            r["url"]: Evidence(
                source_url=r["url"],
                source_title=r.get("title", r["url"]),
                retrieved_at=retrieved_at,
                excerpt=r.get("snippet", ""),
                is_fallback_data=used_fallback,
            )
            for r in results
            if r.get("url")
        }
        if not by_url:
            raise ResearchSearchError(f"Web_Search returned no usable results for {query!r}")

        failures: list[ValidationFailure] = []
        draft = with_retry(
            lambda _a: parse_structured(self._llm.complete(self._prompt(query, results)), _Draft),
            self._max_retries,
            failures.append,
        )
        result = self.build_result(draft, by_url)

        artifact = Artifact(
            id=uuid4(),
            objective_id=objective_id,
            source_task_id=task_id,
            type="research_document",
            title=title or f"Research: {query}",
            content=print_structured(result),
            evidence=result.evidence,
            version=1,
            created_at=datetime.now(timezone.utc),
        )
        try:
            saved = self._repo.save_artifact(artifact)
        except Exception as exc:
            raise ArtifactSaveError(f"failed to save research artifact: {exc}") from exc
        return ResearchOutcome(
            artifact=saved if isinstance(saved, Artifact) else artifact,
            result=result,
            used_fallback_data=used_fallback,
            validation_failures=[f.payload() for f in failures],
        )

    def _search(self, query, demo_mode, record_live_failure) -> tuple[list[dict], bool]:
        try:
            outcome = call_with_fallback(
                self._registry, WEB_SEARCH, "search", {"query": query}, demo_mode,
                record_live_failure,
            )
        except ToolError as exc:  # authorization errors propagate (Blocker)
            raise ResearchSearchError(f"Web_Search failed: {exc}") from exc
        results = outcome.result.get("results") or []
        if not results:
            raise ResearchSearchError(f"Web_Search returned no results for {query!r}")
        return results, outcome.used_fallback_data

    @staticmethod
    def build_result(draft: _Draft, by_url: dict[str, Evidence]) -> ResearchResult:
        """Attach Evidence per claim; claims with no valid source are labeled
        unsupported and kept out of the factual sections (5.2, 5.4)."""
        sections: list[Section] = []
        used: dict[str, Evidence] = {}
        unsupported: list[str] = []
        for ds in draft.sections:
            claims: list[Claim] = []
            for dc in ds.claims:
                ev = [by_url[u] for u in dict.fromkeys(dc.source_urls) if u in by_url]
                if ev and dc.text.strip():
                    claims.append(Claim(text=dc.text, evidence=ev))
                    for e in ev:
                        used.setdefault(e.source_url, e)
                elif dc.text.strip():
                    unsupported.append(dc.text)
            sections.append(Section(heading=ds.heading, claims=claims))
        return ResearchResult(
            sections=sections,
            evidence=list(used.values()),
            open_questions=draft.open_questions,
            unsupported_claims=unsupported,
        )

    @staticmethod
    def _prompt(query: str, results: list[dict]) -> str:
        return (
            "Write a research summary for the query below using ONLY the search results. "
            "Respond with JSON: {\"sections\": [{\"heading\": str, \"claims\": "
            "[{\"text\": str, \"source_urls\": [str]}]}], \"open_questions\": [str]}. "
            "Every factual claim must cite source_urls taken from the results.\n"
            f"Query: {query}\nResults: {json.dumps(results)}"
        )
