"""Deterministic demo LLM stub (Requirements 21.1-21.4, 22.3).

``DemoLLM`` answers every prompt the agents send (intent, plan, replan, research
summary, document text) from the prompt contents alone, with no network access and
no external accounts. It is selected by ``select_llm`` when no LLM API key is
configured or ``LIFEOS_DEMO_MODE_DEFAULT`` is true, so the public demo is
self-contained. The same Task ids and texts come out for the same prompt.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timedelta
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo

from lifeos.config import Settings
from lifeos.llm import LLMClient

INTENT_PREFIX = "Extract a StructuredIntent"
PLAN_PREFIX = "Generate a Plan"
REPLAN_PREFIX = "Revise the Plan"
RESEARCH_PREFIX = "Write a research summary"
DOCUMENT_PREFIX = "Write the document"

INTERVIEW_QUERY = "Job interview preparation: company background and interview process"


def _task(
    title: str,
    description: str,
    *,
    priority: int,
    agent: str,
    deps: list[str],
    inputs: dict,
    permissions: list[str],
    expected_output: str,
    task_id: str | None = None,
) -> dict:
    return {
        "id": task_id or str(uuid4()),
        "title": title,
        "description": description,
        "dependencies": deps,
        "estimated_effort": "15 minutes",
        "priority": priority,
        "deadline": None,
        "assigned_agent": agent,
        "task_status": "planned",
        "expected_output": expected_output,
        "inputs": inputs,
        "outputs": {},
        "execution_permissions": permissions,
    }


def _line_json(prompt: str, label: str) -> object:
    m = re.search(rf"^{re.escape(label)}\s*(.*)$", prompt, re.MULTILINE)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


class DemoLLM:
    """Prompt-routing stub implementing the ``LLMClient`` protocol."""

    def complete(self, prompt: str) -> str:
        if prompt.startswith(INTENT_PREFIX):
            return self._intent(prompt)
        if prompt.startswith(PLAN_PREFIX):
            return self._plan(prompt)
        if prompt.startswith(REPLAN_PREFIX):
            return self._replan(prompt)
        if prompt.startswith(RESEARCH_PREFIX):
            return self._research(prompt)
        if prompt.startswith(DOCUMENT_PREFIX):
            return self._document(prompt)
        raise ValueError("DemoLLM received a prompt it has no scripted answer for")

    # -- intent ---------------------------------------------------------------

    @staticmethod
    def _intent(prompt: str) -> str:
        m = re.search(r"Objective:\s*(.*)\Z", prompt, re.DOTALL)
        text = (m.group(1) if m else "").strip()
        return json.dumps(
            {"goal": text, "constraints": [], "deadline": None, "missing_information": []}
        )

    # -- plan -----------------------------------------------------------------

    def _plan(self, prompt: str) -> str:
        intent = _line_json(prompt, "Intent:") or {}
        prefs = _line_json(prompt, "User preferences:") or {}
        goal = str(intent.get("goal", "")).strip() or "the objective"
        tz_name = prefs.get("time_zone") or "UTC"
        if "interview" in goal.lower():
            tasks = self._interview_tasks(goal, intent.get("deadline"), tz_name)
            statement = "Prepare for the job interview and verify every outcome."
        else:
            tasks = self._generic_tasks(goal)
            statement = f"Achieve: {goal}"
        return json.dumps({"objective_statement": statement, "tasks": tasks})

    @staticmethod
    def _prep_slot(deadline_raw: object, tz_name: str) -> tuple[str, str]:
        tz = ZoneInfo(tz_name)
        deadline: date | None = None
        if isinstance(deadline_raw, str):
            try:
                deadline = datetime.fromisoformat(deadline_raw).astimezone(tz).date()
            except ValueError:
                deadline = None
        day = (deadline - timedelta(days=1)) if deadline else (datetime.now(tz).date() + timedelta(days=1))
        start = datetime.combine(day, time(10, 0), tzinfo=tz)
        return start.isoformat(), (start + timedelta(minutes=90)).isoformat()

    def _interview_tasks(self, goal: str, deadline_raw: object, tz_name: str) -> list[dict]:
        start, end = self._prep_slot(deadline_raw, tz_name)
        research = _task(
            "Research the company and interview process",
            "Search the web for company background and what the interview involves.",
            priority=5, agent="research_agent", deps=[],
            inputs={
                "kind": "research",
                "query": INTERVIEW_QUERY,
                "title": "Company and interview research",
                "expected_sections": ["Company overview", "Interview process"],
            },
            permissions=["web_search"],
            expected_output="Research document with sourced claims",
        )
        prep = _task(
            "Create the interview preparation document",
            "Write a preparation guide from the research findings.",
            priority=4, agent="execution_agent", deps=[research["id"]],
            inputs={
                "kind": "document",
                "artifact_type": "preparation_guide",
                "title": "Interview preparation guide",
            },
            permissions=["document_store"],
            expected_output="Preparation guide Artifact",
        )
        schedule = _task(
            "Schedule interview preparation time on the calendar",
            "Create a calendar event for focused preparation the day before the interview.",
            priority=3, agent="execution_agent", deps=[prep["id"]],
            inputs={
                "kind": "calendar_event",
                "title": "Interview preparation",
                "start": start,
                "end": end,
                "timezone": tz_name,
            },
            permissions=["google_calendar"],
            expected_output="Calendar event",
        )
        portfolio = _task(
            "Review the portfolio",
            "Review the portfolio links and list what to highlight in the interview.",
            priority=4, agent="execution_agent", deps=[],
            inputs={
                "kind": "portfolio_review",
                "required_inputs": ["portfolio_links"],
                "artifact_type": "checklist",
                "title": "Portfolio review checklist",
            },
            permissions=["document_store"],
            expected_output="Portfolio review checklist Artifact",
        )
        verify = _task(
            "Verify all produced outcomes",
            "Confirm every produced outcome has a passing Verification_Record.",
            priority=2, agent="verification_agent",
            deps=[prep["id"], schedule["id"], portfolio["id"]],
            inputs={
                "kind": "verification",
                "artifact_type": "task_summary",
                "title": "Verification report",
            },
            permissions=["document_store"],
            expected_output="Verification report Artifact",
        )
        return [research, prep, schedule, portfolio, verify]

    @staticmethod
    def _generic_tasks(goal: str) -> list[dict]:
        research = _task(
            "Research the objective", f"Search the web for: {goal}",
            priority=3, agent="research_agent", deps=[],
            inputs={"kind": "research", "query": goal, "expected_sections": []},
            permissions=["web_search"], expected_output="Research document",
        )
        plan_doc = _task(
            "Write the action plan", "Write an action plan from the research.",
            priority=2, agent="execution_agent", deps=[research["id"]],
            inputs={"kind": "document", "artifact_type": "checklist", "title": "Action plan"},
            permissions=["document_store"], expected_output="Checklist Artifact",
        )
        verify = _task(
            "Verify all produced outcomes", "Confirm every outcome was verified.",
            priority=1, agent="verification_agent", deps=[plan_doc["id"]],
            inputs={"kind": "verification", "artifact_type": "task_summary",
                    "title": "Verification report"},
            permissions=["document_store"], expected_output="Verification report Artifact",
        )
        return [research, plan_doc, verify]

    # -- replan ---------------------------------------------------------------

    @staticmethod
    def _replan(prompt: str) -> str:
        m = re.search(r"^Triggering Task \((\w+)\): (.*)$", prompt, re.MULTILINE)
        trigger = json.loads(m.group(2)) if m else {}
        status = m.group(1) if m else "blocked"
        dependent_ids = set(_line_json(prompt, "Dependents to revise:") or [])
        plan = _line_json(prompt, "Current Plan:") or {"tasks": []}
        revised: list[dict] = []
        for t in plan["tasks"]:
            if t["id"] in dependent_ids:
                note = f" Revised: waits for '{trigger.get('title', 'a Task')}' ({status})."
                if note not in t["description"]:
                    t = {**t, "description": t["description"] + note}
                revised.append(t)
        if trigger.get("inputs", {}).get("kind") == "portfolio_review" and revised:
            last = revised[-1]
            follow_id = str(uuid5(NAMESPACE_URL, f"lifeos-demo-followup:{trigger['id']}"))
            if all(t["id"] != follow_id for t in plan["tasks"]):
                revised.append(
                    _task(
                        "Compile the interview-day agenda",
                        "Combine the preparation guide, schedule and portfolio highlights.",
                        priority=1, agent="execution_agent", deps=[last["id"]],
                        inputs={"kind": "document", "artifact_type": "agenda",
                                "title": "Interview-day agenda"},
                        permissions=["document_store"],
                        expected_output="Agenda Artifact",
                        task_id=follow_id,
                    )
                )
        return json.dumps({"tasks": revised})

    # -- research -------------------------------------------------------------

    @staticmethod
    def _research(prompt: str) -> str:
        results = _line_json(prompt, "Results:") or []
        urls = [r["url"] for r in results if isinstance(r, dict) and r.get("url")]
        pick = lambda i: [urls[i % len(urls)]] if urls else []  # noqa: E731
        return json.dumps(
            {
                "sections": [
                    {"heading": "Company overview",
                     "claims": [{"text": "Prepare by understanding the organisation and its goals.",
                                 "source_urls": pick(0)}]},
                    {"heading": "Interview process",
                     "claims": [{"text": "Reserve calendar time before the interview and verify logistics.",
                                 "source_urls": pick(1)},
                                {"text": "Gather the materials you will bring.",
                                 "source_urls": pick(2)}]},
                ],
                "open_questions": ["Who will be on the interview panel?"],
            }
        )

    # -- document -------------------------------------------------------------

    @staticmethod
    def _document(prompt: str) -> str:
        def field(name: str) -> str:
            m = re.search(rf"^{name}:\s*(.*)$", prompt, re.MULTILINE)
            return m.group(1).strip() if m else ""

        title, atype, task = field("Title"), field("Type"), field("Task")
        context = _line_json(prompt, "Context:") or {}
        lines = [f"# {title}", "", task, ""]
        for dep in context.get("dependency_artifacts", []):
            lines.append(f"- Builds on: {dep}")
        links = context.get("portfolio_links")
        if links:
            lines += ["", "## Portfolio items to highlight"]
            lines += [f"- [ ] {link}" for link in (links if isinstance(links, list) else [links])]
        if atype == "preparation_guide":
            lines += ["", "## Preparation steps",
                      "1. Review the company research.",
                      "2. Prepare answers to common questions.",
                      "3. Confirm time, place and contacts."]
        elif atype == "agenda":
            lines += ["", "## Interview-day agenda",
                      "- Morning: final review of the preparation guide.",
                      "- Before leaving: confirm logistics.",
                      "- After: send a thank-you note."]
        return "\n".join(lines)


def select_llm(settings: Settings, demo_mode: bool | None = None) -> LLMClient | None:
    """DemoLLM when Demo_Mode is on or no LLM API key is configured; otherwise None
    (no hosted-provider client is bundled, so callers inject one)."""
    demo = settings.demo_mode_default if demo_mode is None else demo_mode
    if demo or settings.llm_api_key is None:
        return DemoLLM()
    return None
