"""Tool adapters, registry keyed by (tool, demo_mode), and ``call_with_fallback``.

Requirements: 5.7, 7.3, 7.6, 7.7, 7.8, 13.6, 21.7.

Live adapters delegate to an injected ``client`` object (the real Google/search
API wrapper). With no client (missing/expired credentials) they raise
``ToolAuthorizationError``, which the Orchestrator turns into a Blocker via
``blocker_from_authorization_error``.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Protocol
from uuid import UUID, uuid4

from lifeos import fallback_data
from lifeos.models import Blocker
from lifeos.redaction import redact

WEB_SEARCH = "web_search"
GOOGLE_CALENDAR = "google_calendar"
GMAIL_DRAFTS = "gmail_drafts"
TOOL_NAMES = (WEB_SEARCH, GOOGLE_CALENDAR, GMAIL_DRAFTS)

OPERATIONS: dict[str, tuple[str, ...]] = {
    WEB_SEARCH: ("search",),
    GOOGLE_CALENDAR: ("create_event", "get_event"),
    # No send operation exists, by construction (Requirement 7.3).
    GMAIL_DRAFTS: ("create_draft", "read_draft"),
}


class ToolError(Exception):
    """A tool call failed (non-authorization)."""


class UnsupportedOperationError(ToolError):
    """The operation is not exposed by the adapter."""


class ToolAuthorizationError(Exception):
    """Credentials missing/expired/revoked. Distinct from ToolError: no fallback,
    results in a Blocker asking the User to reconnect the Tool (7.6)."""

    def __init__(self, tool: str, message: str = "") -> None:
        self.tool = tool
        self.message = message or f"{tool} authorization is missing or expired"
        super().__init__(self.message)


def blocker_from_authorization_error(task_id: UUID, err: ToolAuthorizationError) -> Blocker:
    return Blocker(
        id=uuid4(),
        task_id=task_id,
        missing_information=f"Reconnect {err.tool}: {err.message}",
        created_at=datetime.now(timezone.utc),
    )


class ToolAdapter:
    """Interface: ``call(operation, params) -> dict``."""

    tool: str
    is_fallback: bool = False

    def supported_operations(self) -> tuple[str, ...]:
        return OPERATIONS[self.tool]

    def call(self, operation: str, params: dict) -> dict:
        if operation not in self.supported_operations():
            raise UnsupportedOperationError(f"{self.tool} does not support '{operation}'")
        return self._call(operation, params)

    def _call(self, operation: str, params: dict) -> dict:  # pragma: no cover - abstract
        raise NotImplementedError


class LiveToolAdapter(ToolAdapter):
    """Delegates ``operation`` to a same-named method on the injected client."""

    def __init__(self, tool: str, client: Any | None = None) -> None:
        if tool not in OPERATIONS:
            raise ValueError(f"unknown tool: {tool}")
        self.tool = tool
        self._client = client

    def _call(self, operation: str, params: dict) -> dict:
        if self._client is None:
            raise ToolAuthorizationError(self.tool)
        fn = getattr(self._client, operation, None)
        if fn is None:
            raise UnsupportedOperationError(f"client lacks '{operation}'")
        return fn(**params)


class FallbackToolAdapter(ToolAdapter):
    """Returns pre-recorded Fallback_Data. Created items are remembered so a later
    fetch returns what was created (independent re-fetch for verification)."""

    is_fallback = True

    def __init__(self, tool: str) -> None:
        if tool not in OPERATIONS:
            raise ValueError(f"unknown tool: {tool}")
        self.tool = tool
        self._items: dict[str, dict] = {}
        if tool == GOOGLE_CALENDAR:
            fx = fallback_data.CALENDAR_EVENT_FIXTURE
            self._items[fx["event_id"]] = copy.deepcopy(fx)
        elif tool == GMAIL_DRAFTS:
            fx = fallback_data.GMAIL_DRAFT_FIXTURE
            self._items[fx["draft_id"]] = copy.deepcopy(fx)

    @staticmethod
    def _digest(prefix: str, params: dict) -> str:
        raw = json.dumps(params, sort_keys=True, default=str).encode()
        return f"{prefix}-{hashlib.sha256(raw).hexdigest()[:12]}"

    def _call(self, operation: str, params: dict) -> dict:
        if operation == "search":
            return {"results": copy.deepcopy(fallback_data.SEARCH_RESULTS)}
        if operation == "create_event":
            item = {"event_id": self._digest("fallback-event", params), **copy.deepcopy(params)}
            self._items[item["event_id"]] = item
            return copy.deepcopy(item)
        if operation == "create_draft":
            item = {"draft_id": self._digest("fallback-draft", params), **copy.deepcopy(params)}
            self._items[item["draft_id"]] = item
            return copy.deepcopy(item)
        key = params.get("event_id") if operation == "get_event" else params.get("draft_id")
        if key not in self._items:
            raise ToolError(f"no fallback data for {operation} id={key!r}")
        return copy.deepcopy(self._items[key])


class ToolRegistry:
    """Maps (tool, demo_mode) -> adapter. Agents never branch on demo_mode inline."""

    def __init__(self) -> None:
        self._adapters: dict[tuple[str, bool], ToolAdapter] = {}

    def register(self, tool: str, demo_mode: bool, adapter: ToolAdapter) -> None:
        self._adapters[(tool, demo_mode)] = adapter

    def get(self, tool: str, demo_mode: bool) -> ToolAdapter:
        try:
            return self._adapters[(tool, demo_mode)]
        except KeyError:
            raise ToolError(f"no adapter registered for ({tool}, demo_mode={demo_mode})") from None

    def fallback_for(self, tool: str) -> ToolAdapter | None:
        a = self._adapters.get((tool, True))
        return a if a is not None and a.is_fallback else None


def build_default_registry(clients: dict[str, Any] | None = None) -> ToolRegistry:
    """Live adapters at (tool, False), fallback adapters at (tool, True)."""
    clients = clients or {}
    reg = ToolRegistry()
    for tool in TOOL_NAMES:
        reg.register(tool, False, LiveToolAdapter(tool, clients.get(tool)))
        reg.register(tool, True, FallbackToolAdapter(tool))
    return reg


@dataclass(frozen=True)
class ToolCallOutcome:
    """Fields map directly onto AuditRecord / Evidence labels."""

    result: dict
    used_fallback_data: bool
    live_failure_before_fallback: dict | None = None


class _Recorder(Protocol):
    def __call__(self, failure: dict) -> None: ...


def call_with_fallback(
    registry: ToolRegistry,
    tool: str,
    operation: str,
    params: dict,
    demo_mode: bool,
    record_live_failure: Callable[[dict], None] | None = None,
) -> ToolCallOutcome:
    """Call the adapter for (tool, demo_mode).

    * Fallback adapter selected (Demo_Mode): result labeled used_fallback_data=True.
    * Live adapter fails with ToolError and Fallback_Data exists: the failure is
      passed to ``record_live_failure`` (which must persist it to the Audit_Record)
      BEFORE the fallback is invoked; the result is labeled as fallback (7.8).
    * ToolAuthorizationError always propagates (no fallback) so a Blocker is made.
    """
    adapter = registry.get(tool, demo_mode)
    if adapter.is_fallback:
        return ToolCallOutcome(adapter.call(operation, params), True)
    try:
        return ToolCallOutcome(adapter.call(operation, params), False)
    except ToolAuthorizationError:
        raise
    except UnsupportedOperationError:
        raise
    except ToolError as live_err:
        fb = registry.fallback_for(tool)
        if fb is None:
            raise
        failure = redact(
            {"error_type": type(live_err).__name__, "error_message": str(live_err),
             "tool": tool, "operation": operation}
        )
        if record_live_failure is not None:
            record_live_failure(failure)
        return ToolCallOutcome(fb.call(operation, params), True, failure)
