"""SSE Execution_Event stream (Requirements 9.5, 15.5, 16.2-16.5).

The stream is a read-only view over the append-only ``execution_events`` store.
It never creates events: every event it delivers was appended by the
Orchestrator, an agent, a Tool adapter or the API on a real occurrence (Req 16.2).
Events are sent exactly as stored, so ``is_fallback_data`` is preserved and the
client can render the Fallback_Data label (Req 16.4).

* Each message carries ``id: <event uuid>``. A reconnecting client sends it back in
  the ``Last-Event-ID`` header (browser EventSource default) or the
  ``last_event_id`` query parameter, and the server backfills everything stored
  after it (Req 16.5).
* The store is polled every ``poll_interval`` seconds (default 0.25 s), so a stored
  event is delivered well within 2 seconds (Req 9.5, 15.5, 16.3).
* A ``: keep-alive`` comment is sent after ``keepalive_interval`` seconds of
  silence so proxies keep the connection open and clients can detect a dead one.
"""
from __future__ import annotations

import asyncio
import time
from typing import AsyncIterator, Awaitable, Callable
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from lifeos.api.deps import get_repository
from lifeos.models import ExecutionEvent
from lifeos.persistence.repository import NotFoundError, Repository

router = APIRouter()

POLL_INTERVAL_SECONDS = 0.25
KEEPALIVE_INTERVAL_SECONDS = 15.0
RETRY_MILLISECONDS = 2000
SSE_EVENT_TYPE = "execution_event"
KEEPALIVE_FRAME = ": keep-alive\n\n"


def format_sse(event: ExecutionEvent) -> str:
    """One SSE frame for a stored event; the event id is the SSE ``id`` field."""
    data = event.model_dump_json()  # single line, no raw newlines
    return f"id: {event.id}\nevent: {SSE_EVENT_TYPE}\ndata: {data}\n\n"


def parse_last_event_id(header: str | None, query: str | None) -> UUID | None:
    """Header wins over query. Malformed ids are ignored (full replay)."""
    for raw in (header, query):
        if raw and raw.strip():
            try:
                return UUID(raw.strip())
            except ValueError:
                return None
    return None


def _fetch(repo: Repository, objective_id: UUID, after: UUID | None) -> list[ExecutionEvent]:
    try:
        return repo.list_events(objective_id, after)
    except NotFoundError:
        # Unknown resume id: replay from the start rather than lose events.
        return repo.list_events(objective_id, None)


async def event_stream(
    repo: Repository,
    objective_id: UUID,
    last_event_id: UUID | None = None,
    *,
    poll_interval: float = POLL_INTERVAL_SECONDS,
    keepalive_interval: float = KEEPALIVE_INTERVAL_SECONDS,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
    max_duration: float | None = None,
) -> AsyncIterator[str]:
    """Yield SSE frames: backfill after ``last_event_id``, then new events as stored."""
    yield f"retry: {RETRY_MILLISECONDS}\n\n"
    cursor = last_event_id
    started = last_sent = time.monotonic()
    while True:
        if is_disconnected is not None and await is_disconnected():
            return
        events = await asyncio.to_thread(_fetch, repo, objective_id, cursor)
        for ev in events:
            yield format_sse(ev)
            cursor = ev.id
        now = time.monotonic()
        if events:
            last_sent = now
        elif now - last_sent >= keepalive_interval:
            yield KEEPALIVE_FRAME
            last_sent = now
        if max_duration is not None and now - started >= max_duration:
            return
        await asyncio.sleep(poll_interval)


@router.get("/objectives/{objective_id}/events/stream")
async def stream_events(
    request: Request,
    objective_id: UUID,
    last_event_id: str | None = Query(default=None),
    header_last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    repo: Repository = Depends(get_repository),
) -> StreamingResponse:
    if repo.get_objective(objective_id) is None:
        raise HTTPException(status_code=404, detail="Objective not found.")
    cfg = getattr(request.app.state, "sse_config", None) or {}
    stream = event_stream(
        repo,
        objective_id,
        parse_last_event_id(header_last_event_id, last_event_id),
        is_disconnected=request.is_disconnected,
        **cfg,
    )
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("/objectives/{objective_id}/events", response_model=list[ExecutionEvent])
def list_events(
    objective_id: UUID,
    after: UUID | None = None,
    repo: Repository = Depends(get_repository),
) -> list[ExecutionEvent]:
    """Non-streaming backfill, e.g. for clients without EventSource support."""
    if repo.get_objective(objective_id) is None:
        raise HTTPException(status_code=404, detail="Objective not found.")
    return _fetch(repo, objective_id, after)
