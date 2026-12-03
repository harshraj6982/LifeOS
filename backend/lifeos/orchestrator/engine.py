"""Orchestrator execution loop (Requirements 4.x, 8.x, 10.x, 11.x, 21.1-21.6).

``OrchestratorEngine`` connects the scheduler, agents, Approval_Manager and
Verification_Agent into one runnable loop. It is started from the API's
``on_plan_start`` hook and re-entered (``kick``) after an approval decision or
after the User supplies Blocker information.

One pass (``_step``) does the first applicable thing and reports progress:

1. resume a Task whose Approval_Request was approved;
2. replan once for every blocked or failed Task that has dependents;
3. start the highest-priority eligible Task, or block it when a required input
   is missing.

Tasks that wait (blocked, awaiting approval, failed) never stop unrelated Tasks.
Only Tasks of the Objective's current Plan_Version are considered. All status
changes go through ``TaskStateMachine``; a Task completes only through the
verification gate.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from lifeos.agents.execution_agent import ExecutionAgent, ExecutionOutcome, apply_result
from lifeos.agents.replanning_agent import ReplanningAgent
from lifeos.agents.research_agent import ResearchAgent
from lifeos.agents.verification_agent import VerificationAgent
from lifeos.approval import ApprovalManager
from lifeos.config import get_settings
from lifeos.llm import LLMClient
from lifeos.models import (
    ActionDescription,
    AgentRole,
    Artifact,
    AuditRecord,
    ExecutionEvent,
    Plan,
    Task,
    TaskStatus,
    VerificationRecord,
)
from lifeos.orchestrator.recovery import current_plan_tasks
from lifeos.orchestrator.scheduler import Scheduler, eligible_tasks, missing_required_inputs
from lifeos.orchestrator.state_machine import TaskStateMachine
from lifeos.orchestrator.verification_gate import VerificationGate
from lifeos.persistence.repository import Repository
from lifeos.plan_validation import dependents_of
from lifeos.redaction import redact_prompt
from lifeos.tools import (
    GOOGLE_CALENDAR,
    ToolAuthorizationError,
    ToolRegistry,
    blocker_from_authorization_error,
    build_default_registry,
)

log = logging.getLogger(__name__)

ENGINE_SOURCE = "orchestrator"
MAX_STEPS = 500

KIND_RESEARCH = "research"
KIND_DOCUMENT = "document"
KIND_CALENDAR = "calendar_event"
KIND_PORTFOLIO = "portfolio_review"
KIND_VERIFICATION = "verification"
KINDS = (KIND_RESEARCH, KIND_DOCUMENT, KIND_CALENDAR, KIND_PORTFOLIO, KIND_VERIFICATION)

PORTFOLIO_LINKS = "portfolio_links"
CALENDAR_FIELDS = ("title", "start", "end", "timezone")

VerifyFn = Callable[[Task, dict], VerificationRecord]


class VerificationIncompleteError(Exception):
    """A verification Task found a dependency without a passing Verification_Record."""


def task_kind(task: Task) -> str:
    """Which handler runs a Task: the planner's ``inputs.kind`` when valid, else the
    kind implied by the assigned agent and permissions."""
    kind = task.inputs.get("kind")
    if kind in KINDS:
        return kind
    if task.assigned_agent is AgentRole.RESEARCH_AGENT:
        return KIND_RESEARCH
    if task.assigned_agent is AgentRole.VERIFICATION_AGENT:
        return KIND_VERIFICATION
    if GOOGLE_CALENDAR in task.execution_permissions:
        return KIND_CALENDAR
    return KIND_DOCUMENT


def required_inputs(task: Task) -> Sequence[str]:
    """Input names a Task needs before it can run (supplied to the Scheduler)."""
    names = [str(n) for n in task.inputs.get("required_inputs") or []]
    if task_kind(task) == KIND_PORTFOLIO and PORTFOLIO_LINKS not in names:
        names.append(PORTFOLIO_LINKS)
    return names


@dataclass
class _Work:
    """Result of a Task's work, handed to the verification gate."""

    outputs: dict
    verify: VerifyFn
    audit_record_id: UUID | None = None
    artifact: Artifact | None = None


class OrchestratorEngine:
    def __init__(
        self,
        repository: Repository,
        llm: LLMClient,
        registry: ToolRegistry | None = None,
        *,
        inline: bool = False,
        max_workers: int = 4,
    ) -> None:
        self._repo = repository
        self._llm = llm
        self._registry = registry or build_default_registry()
        self._inline = inline
        self._sm = TaskStateMachine(repository)
        self._scheduler = Scheduler(repository, self._sm, required_inputs=required_inputs)
        self._gate = VerificationGate(repository, self._sm)
        self._verifier = VerificationAgent(repository, self._registry)
        self._approvals = ApprovalManager(repository)
        self._executor = ExecutionAgent(repository, self._registry, self._approvals)
        self._replanner = ReplanningAgent(llm, repository)
        self._replanned: set[tuple] = set()
        self._locks: dict[UUID, threading.RLock] = {}
        self._guard = threading.Lock()
        self._pool = None if inline else ThreadPoolExecutor(max_workers=max_workers)

    # -- entry points -----------------------------------------------------------

    def kick(self, objective_id: UUID) -> None:
        """Drive the Objective now (inline) or on a worker thread."""
        if self._inline or self._pool is None:
            self.run(objective_id)
        else:
            self._pool.submit(self._safe_run, objective_id)

    def _safe_run(self, objective_id: UUID) -> None:
        try:
            self.run(objective_id)
        except Exception:  # noqa: BLE001 - a worker must never die silently
            log.exception("orchestrator loop failed for objective %s", objective_id)

    def run(self, objective_id: UUID) -> None:
        """Step until nothing can progress. Serialized per Objective."""
        with self._lock_for(objective_id):
            for _ in range(MAX_STEPS):
                if not self._step(objective_id):
                    return

    def _lock_for(self, objective_id: UUID) -> threading.RLock:
        with self._guard:
            return self._locks.setdefault(objective_id, threading.RLock())

    # -- one pass ---------------------------------------------------------------

    def _tasks(self, objective_id: UUID) -> tuple[list[Task], Plan | None]:
        objective = self._repo.get_objective(objective_id)
        if objective is None:
            return [], None
        stored = {t.id for t in self._repo.list_tasks(objective_id)}
        if not stored:  # execution not started
            return [], None
        plan = self._repo.get_plan(objective_id, objective.current_plan_version)
        tasks = [t for t in current_plan_tasks(self._repo, objective) if t.id in stored]
        return tasks, plan

    def _step(self, objective_id: UUID) -> bool:
        tasks, plan = self._tasks(objective_id)
        if not tasks or plan is None:
            return False

        for task in tasks:  # 1. approved -> resume
            if task.task_status is TaskStatus.AWAITING_APPROVAL and self._approved(task):
                self._execute(objective_id, task)
                return True

        for task in tasks:  # 2. blocked / failed -> replan once
            if task.task_status in (TaskStatus.BLOCKED, TaskStatus.FAILED):
                key = self._trigger_key(task)
                if key in self._replanned:
                    continue
                self._replanned.add(key)
                if self._replan(objective_id, plan, tasks, task):
                    return True

        for task in eligible_tasks(tasks):  # 3. highest-priority eligible Task
            missing = missing_required_inputs(task, required_inputs(task))
            if missing:
                self._scheduler.block_for_missing_inputs(objective_id, task, missing)
            else:
                self._execute(objective_id, task)
            return True
        return False

    def _approved(self, task: Task) -> bool:
        requests = self._repo.list_approval_requests(task_id=task.id)
        return bool(requests) and requests[-1].decision == "approved"

    def _trigger_key(self, task: Task) -> tuple:
        if task.task_status is TaskStatus.BLOCKED:
            ids = tuple(sorted(str(b.id) for b in self._repo.list_blockers(task.id)))
            return (task.id, "blocked", ids)
        stamp = task.error.occurred_at.isoformat() if task.error else ""
        return (task.id, "failed", stamp)

    def _replan(self, objective_id: UUID, plan: Plan, tasks: list[Task], trigger: Task) -> bool:
        live = plan.model_copy(update={"tasks": tasks})
        if not dependents_of(live, trigger.id, transitive=True):
            return False
        if trigger.task_status is TaskStatus.BLOCKED:
            reason = "; ".join(
                b.missing_information for b in self._repo.list_blockers(trigger.id, unresolved_only=True)
            ) or "blocked"
            reason = f"Missing information: {reason}"
        else:
            reason = trigger.error.error_message if trigger.error else "failed"
        return self._replanner.replan(objective_id, trigger.id, reason).adopted

    # -- running one Task ---------------------------------------------------------

    def _execute(self, objective_id: UUID, task: Task) -> None:
        demo = self._demo_mode()
        try:
            task = self._sm.transition(objective_id, task.id, TaskStatus.IN_PROGRESS)
            work = self._work(objective_id, task, demo)
            if work is None:  # parked: awaiting approval, blocked or failed
                return
            final = self._gate.finalize(
                objective_id, task.id, work.outputs, work.verify,
                (lambda _t, _o: work.audit_record_id) if work.audit_record_id else None,
            )
            self._emit_verification(objective_id, final, demo)
            if final.task_status is TaskStatus.COMPLETED and work.artifact is not None:
                self._link_artifact(work.artifact, final)
        except ToolAuthorizationError as exc:
            self._block_for_authorization(objective_id, task, exc)
        except Exception as exc:  # noqa: BLE001 - any Task error becomes `failed`
            current = self._repo.get_task(task.id)
            if current is not None and current.task_status is TaskStatus.IN_PROGRESS:
                self._sm.fail_from_exception(objective_id, task.id, exc, task.assigned_agent)
            else:
                raise

    def _work(self, objective_id: UUID, task: Task, demo: bool) -> _Work | None:
        kind = task_kind(task)
        if kind == KIND_RESEARCH:
            return self._research(objective_id, task, demo)
        if kind == KIND_CALENDAR:
            return self._calendar(objective_id, task, demo)
        if kind == KIND_VERIFICATION:
            return self._verification_report(objective_id, task, demo)
        return self._document(objective_id, task, demo)

    def _research(self, objective_id: UUID, task: Task, demo: bool) -> _Work:
        query = str(task.inputs.get("query") or task.title)
        agent = ResearchAgent(self._llm, self._registry, self._repo)
        outcome = agent.run(
            objective_id, task.id, query, title=task.inputs.get("title"), demo_mode=demo
        )
        artifact = outcome.artifact
        audit_id = self._audit(
            task,
            ActionDescription(tool="web_search", operation="search", parameters={"query": query}),
            AgentRole.RESEARCH_AGENT,
            {"status": "succeeded", "artifact_id": str(artifact.id)},
            outcome.used_fallback_data,
        )
        self._event(objective_id, task, "research_agent",
                    f"Research saved as Artifact '{artifact.title}'", outcome.used_fallback_data)
        sections = [str(s) for s in task.inputs.get("expected_sections") or []]
        fb = outcome.used_fallback_data
        return _Work(
            outputs=self._artifact_outputs(task, artifact, fb),
            verify=lambda t, _o: self._verifier.verify_research_artifact(
                t.id, artifact.id, sections, used_fallback_data=fb
            ),
            audit_record_id=audit_id,
            artifact=artifact,
        )

    def _document(self, objective_id: UUID, task: Task, demo: bool) -> _Work:
        content = self._write_document(task, self._document_context(task))
        return self._save_document(objective_id, task, content, self._inherits_fallback(task))

    def _verification_report(self, objective_id: UUID, task: Task, demo: bool) -> _Work:
        """Report built from the dependencies' own Verification_Records, re-read from
        the store, so every produced outcome must already have a passing record."""
        lines = [f"# {task.inputs.get('title') or task.title}", ""]
        for dep_id in task.dependencies:
            dep = self._repo.get_task(dep_id)
            record = (
                self._repo.get_verification_record(dep.verification_record_id)
                if dep is not None and dep.verification_record_id
                else None
            )
            if dep is None or dep.task_status is not TaskStatus.COMPLETED or record is None \
                    or record.outcome != "pass":
                name = dep.title if dep else str(dep_id)
                raise VerificationIncompleteError(f"'{name}' has no passing Verification_Record")
            lines.append(f"- {dep.title}: {record.method} -> pass")
        return self._save_document(
            objective_id, task, "\n".join(lines), self._inherits_fallback(task)
        )

    def _save_document(
        self, objective_id: UUID, task: Task, content: str, fallback: bool
    ) -> _Work:
        title = str(task.inputs.get("title") or task.title)
        artifact = Artifact(
            id=uuid4(),
            objective_id=objective_id,
            source_task_id=task.id,
            type=task.inputs.get("artifact_type") or "task_summary",
            title=title,
            content=content,
            evidence=[],
            version=1,
            created_at=datetime.now(timezone.utc),
        )
        saved = self._repo.save_artifact(artifact)
        audit_id = self._audit(
            task,
            ActionDescription(
                tool="document_store", operation="save_artifact",
                parameters={"title": title, "type": artifact.type},
            ),
            task.assigned_agent,
            {"status": "succeeded", "artifact_id": str(saved.id)},
            fallback,
        )
        self._event(objective_id, task, "document_store",
                    f"Saved Artifact '{title}' ({artifact.type})", fallback)
        return _Work(
            outputs=self._artifact_outputs(task, saved, fallback),
            verify=lambda t, _o: self._verifier.verify_artifact_save(
                t.id, saved.id, content, used_fallback_data=fallback
            ),
            audit_record_id=audit_id,
            artifact=saved,
        )

    def _calendar(self, objective_id: UUID, task: Task, demo: bool) -> _Work | None:
        missing = [f for f in CALENDAR_FIELDS if not task.inputs.get(f)]
        if missing:
            raise ValueError(f"calendar Task is missing inputs: {missing}")
        params = {f: task.inputs[f] for f in CALENDAR_FIELDS}
        action = ActionDescription(tool=GOOGLE_CALENDAR, operation="create_event", parameters=params)
        result = self._executor.execute_action(task.id, action, demo)
        apply_result(self._sm, self._repo, objective_id, task.id, result)
        if result.outcome is ExecutionOutcome.AWAITING_APPROVAL:
            self._event(objective_id, task, "approval_manager",
                        "Approval requested before creating the calendar event")
            return None
        if result.outcome is not ExecutionOutcome.SUCCEEDED:
            return None
        self._event(objective_id, task, "execution_agent",
                    f"Created calendar event {result.external_ids.get('event_id', '')}",
                    result.used_fallback_data)
        stored = self._repo.get_task(task.id)
        event_id = str(result.external_ids["event_id"])
        return _Work(
            outputs=dict(stored.outputs) if stored else dict(result.outputs),
            verify=lambda t, _o: self._verifier.verify_calendar_event(
                t.id, event_id, params, demo_mode=demo
            ),
            audit_record_id=result.audit_record_id,
        )

    # -- helpers ------------------------------------------------------------------

    def _document_context(self, task: Task) -> dict:
        titles: list[str] = []
        for dep_id in task.dependencies:
            dep = self._repo.get_task(dep_id)
            art_id = (dep.outputs or {}).get("artifact_id") if dep else None
            art = self._repo.get_artifact(UUID(art_id)) if art_id else None
            if art is not None:
                titles.append(art.title)
        context: dict = {"dependency_artifacts": titles}
        if PORTFOLIO_LINKS in task.inputs:
            context[PORTFOLIO_LINKS] = task.inputs[PORTFOLIO_LINKS]
        return context

    def _write_document(self, task: Task, context: dict) -> str:
        import json

        prompt = redact_prompt(
            "Write the document.\n"
            f"Title: {task.inputs.get('title') or task.title}\n"
            f"Type: {task.inputs.get('artifact_type') or 'task_summary'}\n"
            f"Task: {task.description}\n"
            f"Context: {json.dumps(context)}"
        )
        return self._llm.complete(prompt)

    def _inherits_fallback(self, task: Task) -> bool:
        for dep_id in task.dependencies:
            dep = self._repo.get_task(dep_id)
            if dep is not None and dep.outputs.get("used_fallback_data"):
                return True
        return False

    @staticmethod
    def _artifact_outputs(task: Task, artifact: Artifact, fallback: bool) -> dict:
        return {
            **task.outputs,
            "artifact_id": str(artifact.id),
            "artifact_type": artifact.type,
            "used_fallback_data": fallback,
        }

    def _link_artifact(self, artifact: Artifact, task: Task) -> None:
        """Store the passing Verification_Record id on a new Artifact version (Req 17.3)."""
        self._repo.save_artifact(
            artifact.model_copy(
                update={"version": artifact.version + 1,
                        "verification_record_id": task.verification_record_id}
            )
        )

    def _block_for_authorization(
        self, objective_id: UUID, task: Task, exc: ToolAuthorizationError
    ) -> None:
        blocker = blocker_from_authorization_error(task.id, exc)
        self._repo.save_blocker(blocker)
        self._sm.transition(
            objective_id, task.id, TaskStatus.BLOCKED, detail=blocker.missing_information
        )

    def _audit(
        self,
        task: Task,
        action: ActionDescription,
        agent: AgentRole,
        result: dict,
        fallback: bool,
    ) -> UUID:
        audit_id = uuid4()
        self._repo.append_audit_record(
            AuditRecord(
                id=audit_id,
                task_id=task.id,
                requested_action=action,
                responsible_agent=agent,
                approval_request_id=None,
                result=result,
                verification_record_id=None,
                used_fallback_data=fallback,
                created_at=datetime.now(timezone.utc),
            )
        )
        return audit_id

    def _emit_verification(self, objective_id: UUID, task: Task, fallback: bool) -> None:
        records = self._repo.list_verification_records(task.id)
        if not records:
            return
        rec = records[-1]
        self._event(objective_id, task, "verification_agent",
                    f"Verification {rec.outcome} for '{task.title}' ({rec.method})",
                    rec.used_fallback_data)

    def _event(
        self, objective_id: UUID, task: Task, source: str, description: str, fallback: bool = False
    ) -> None:
        self._repo.append_event(
            ExecutionEvent(
                id=uuid4(),
                objective_id=objective_id,
                task_id=task.id,
                source=source,
                description=description,
                is_fallback_data=fallback,
                occurred_at=datetime.now(timezone.utc),
            )
        )

    def _demo_mode(self) -> bool:
        prefs = self._repo.get_preferences()
        return prefs.demo_mode_enabled if prefs else get_settings().demo_mode_default
