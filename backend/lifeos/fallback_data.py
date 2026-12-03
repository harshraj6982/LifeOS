"""Fallback_Data fixtures used by FallbackToolAdapter (Demo_Mode / live failure)."""

from __future__ import annotations

SEARCH_RESULTS: list[dict] = [
    {
        "url": "https://example.com/fallback/guide-1",
        "title": "Fallback guide: planning and preparation basics",
        "snippet": "Pre-recorded result: break the goal into steps, set a deadline, and verify each outcome.",
    },
    {
        "url": "https://example.com/fallback/guide-2",
        "title": "Fallback article: scheduling and time-boxing",
        "snippet": "Pre-recorded result: reserve calendar time for focused preparation before the deadline.",
    },
    {
        "url": "https://example.com/fallback/guide-3",
        "title": "Fallback checklist: what to prepare",
        "snippet": "Pre-recorded result: gather materials, confirm logistics, and send a follow-up draft.",
    },
]

CALENDAR_EVENT_FIXTURE: dict = {
    "event_id": "fallback-event-0001",
    "title": "Fallback event",
    "start": "2030-01-01T10:00:00",
    "end": "2030-01-01T11:00:00",
    "timezone": "UTC",
}

GMAIL_DRAFT_FIXTURE: dict = {
    "draft_id": "fallback-draft-0001",
    "to": "demo@example.com",
    "subject": "Fallback draft",
    "body": "Pre-recorded draft body.",
}
