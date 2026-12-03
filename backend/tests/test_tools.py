from uuid import uuid4

import pytest

from lifeos.tools import (
    GMAIL_DRAFTS, GOOGLE_CALENDAR, WEB_SEARCH, ToolAuthorizationError, ToolError,
    UnsupportedOperationError, blocker_from_authorization_error, build_default_registry,
    call_with_fallback,
)


class FailingClient:
    def search(self, **kw):
        raise ToolError("boom")

    def create_event(self, **kw):
        return {"event_id": "live-1", **kw}


def test_demo_mode_uses_fallback_and_labels():
    reg = build_default_registry()
    out = call_with_fallback(reg, WEB_SEARCH, "search", {"query": "x"}, demo_mode=True)
    assert out.used_fallback_data and out.result["results"]
    assert out.live_failure_before_fallback is None


def test_live_success_unlabeled():
    reg = build_default_registry({GOOGLE_CALENDAR: FailingClient()})
    out = call_with_fallback(reg, GOOGLE_CALENDAR, "create_event", {"title": "t"}, demo_mode=False)
    assert not out.used_fallback_data and out.result["event_id"] == "live-1"


def test_live_failure_recorded_before_fallback():
    reg = build_default_registry({WEB_SEARCH: FailingClient()})
    order = []
    fb = reg.fallback_for(WEB_SEARCH)
    orig = fb._call
    fb._call = lambda op, p: (order.append("fallback"), orig(op, p))[1]
    out = call_with_fallback(reg, WEB_SEARCH, "search", {"query": "q"}, False,
                             lambda f: order.append("record"))
    assert order == ["record", "fallback"]
    assert out.used_fallback_data and out.live_failure_before_fallback["error_message"] == "boom"


def test_authorization_error_not_masked_and_makes_blocker():
    reg = build_default_registry()  # live adapters have no client
    with pytest.raises(ToolAuthorizationError) as ei:
        call_with_fallback(reg, GMAIL_DRAFTS, "read_draft", {"draft_id": "d"}, False)
    b = blocker_from_authorization_error(uuid4(), ei.value)
    assert "gmail_drafts" in b.missing_information


def test_gmail_has_no_send():
    reg = build_default_registry()
    for demo in (True, False):
        with pytest.raises(UnsupportedOperationError):
            reg.get(GMAIL_DRAFTS, demo).call("send_draft", {})
    assert reg.get(GMAIL_DRAFTS, True).supported_operations() == ("create_draft", "read_draft")


def test_fallback_create_then_fetch_roundtrip():
    reg = build_default_registry()
    cal = reg.get(GOOGLE_CALENDAR, True)
    ev = cal.call("create_event", {"title": "T", "start": "s", "end": "e", "timezone": "UTC"})
    assert cal.call("get_event", {"event_id": ev["event_id"]}) == ev
    dr = reg.get(GMAIL_DRAFTS, True)
    d = dr.call("create_draft", {"to": "a@b.c", "subject": "s", "body": "b"})
    assert dr.call("read_draft", {"draft_id": d["draft_id"]}) == d
    with pytest.raises(ToolError):
        dr.call("read_draft", {"draft_id": "nope"})
