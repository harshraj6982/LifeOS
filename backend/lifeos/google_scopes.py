"""Minimum Google OAuth scopes (Requirement 13.6).

Only calendar event creation/reading and Gmail draft creation/reading are needed.
Never request broader scopes (full calendar, mail read/modify, ``mail.google.com``).

``gmail.compose`` is the narrowest Google scope that covers creating and reading
drafts. It also permits sending at the Google API level, so sending is excluded by
construction in the tool layer (no send operation exists, Requirement 7.3).
"""

from __future__ import annotations

CALENDAR_EVENTS_SCOPE = "https://www.googleapis.com/auth/calendar.events"
GMAIL_COMPOSE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"

GOOGLE_OAUTH_SCOPES: tuple[str, ...] = (CALENDAR_EVENTS_SCOPE, GMAIL_COMPOSE_SCOPE)
