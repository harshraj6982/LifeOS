"""SSE Execution_Event stream tests (Requirements 9.5, 15.5, 16.2-16.5)."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from lifeos.api.events import KEEPALIVE_FRAME, event_stream, parse_last_event_id
from lifeos.main import create_app
from lifeos.models import ExecutionEvent, Objective
from lifeos.persistence.repository import in_memory_repository


def make_objective(repo):
    obj = Objective(
        id=uuid4(), text="t", created_at=datetime.now(timezone.utc),
        structured_intent=None, current_plan_version=0,
    )
    repo.save_objective(obj)
    return obj


def add_event(repo, objective_id, desc="e", fallback=False):
    return repo.append_event(
        ExecutionEvent(
            id=uuid4(), objective_id=objective_id, task_id=None, source="orchestrator",
            description=desc, is_fallback_data=fallback, occurred_at=datetime.now(timezone.utc),
        )
    )


def frames(text: str) -> list[dict]:
    out = []
    for block in text.split("\n\n"):
        if block.startswith("id: "):
            lines = dict(l.split(": ", 1) for l in block.splitlines())
            out.append({"id": lines["id"], "data": json.loads(lines["data"])})
    return out


def collect(repo, objective_id, last=None, **kw):
    async def run():
        return "".join([f async for f in event_stream(repo, objective_id, last, **kw)])
    return asyncio.run(run())


def client(repo, **cfg):
    app = create_app(repository=repo)
    app.state.sse_config = {"poll_interval": 0.02, "max_duration": 0.3, **cfg}
    return TestClient(app)


def test_backfill_has_ids_and_preserves_fallback_flag():
    repo = in_memory_repository()
    obj = make_objective(repo)
    e1 = add_event(repo, obj.id, "a", fallback=True)
    e2 = add_event(repo, obj.id, "b")
    out = frames(collect(repo, obj.id, max_duration=0.1, poll_interval=0.02))
    assert [f["id"] for f in out] == [str(e1.id), str(e2.id)]
    assert [f["data"]["is_fallback_data"] for f in out] == [True, False]


def test_resume_after_last_event_id_via_header_and_query():
    repo = in_memory_repository()
    obj = make_objective(repo)
    e1, e2, e3 = (add_event(repo, obj.id, d) for d in "abc")
    c = client(repo)
    r = c.get(f"/objectives/{obj.id}/events/stream", headers={"Last-Event-ID": str(e1.id)})
    assert r.headers["content-type"].startswith("text/event-stream")
    assert [f["id"] for f in frames(r.text)] == [str(e2.id), str(e3.id)]
    r = c.get(f"/objectives/{obj.id}/events/stream", params={"last_event_id": str(e2.id)})
    assert [f["id"] for f in frames(r.text)] == [str(e3.id)]


def test_unknown_or_malformed_last_event_id_replays_everything():
    repo = in_memory_repository()
    obj = make_objective(repo)
    e1 = add_event(repo, obj.id)
    c = client(repo)
    for bad in (str(uuid4()), "not-a-uuid"):
        r = c.get(f"/objectives/{obj.id}/events/stream", params={"last_event_id": bad})
        assert [f["id"] for f in frames(r.text)] == [str(e1.id)]
    assert parse_last_event_id("x", str(e1.id)) is None


def test_new_event_delivered_within_two_seconds():
    repo = in_memory_repository()
    obj = make_objective(repo)

    async def run():
        gen = event_stream(repo, obj.id, poll_interval=0.05)
        assert (await gen.__anext__()).startswith("retry:")
        task = asyncio.ensure_future(gen.__anext__())
        await asyncio.sleep(0.2)
        stored_at = time.monotonic()
        add_event(repo, obj.id, "live")
        frame = await asyncio.wait_for(task, 2)
        latency = time.monotonic() - stored_at
        await gen.aclose()
        return frame, latency

    frame, latency = asyncio.run(run())
    assert latency < 2
    assert frames(frame)[0]["data"]["description"] == "live"


def test_keepalive_comment_when_idle():
    repo = in_memory_repository()
    obj = make_objective(repo)
    text = collect(repo, obj.id, poll_interval=0.02, keepalive_interval=0.05, max_duration=0.2)
    assert KEEPALIVE_FRAME in text


def test_events_are_scoped_to_objective_and_unknown_objective_404():
    repo = in_memory_repository()
    a, b = make_objective(repo), make_objective(repo)
    ea = add_event(repo, a.id)
    add_event(repo, b.id)
    c = client(repo)
    assert [f["id"] for f in frames(c.get(f"/objectives/{a.id}/events/stream").text)] == [str(ea.id)]
    assert c.get(f"/objectives/{uuid4()}/events/stream").status_code == 404


def test_json_backfill_endpoint():
    repo = in_memory_repository()
    obj = make_objective(repo)
    e1, e2 = add_event(repo, obj.id), add_event(repo, obj.id, fallback=True)
    body = client(repo).get(f"/objectives/{obj.id}/events", params={"after": str(e1.id)}).json()
    assert [e["id"] for e in body] == [str(e2.id)]
    assert body[0]["is_fallback_data"] is True
