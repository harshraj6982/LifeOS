"""Minimum OAuth scopes and production storage selection (Req 13.5, 13.6)."""

from lifeos.config import Settings
from lifeos.google_scopes import CALENDAR_EVENTS_SCOPE, GMAIL_COMPOSE_SCOPE


def test_oauth_scopes_are_the_minimum_set():
    scopes = Settings().google_oauth_scopes
    assert set(scopes) == {CALENDAR_EVENTS_SCOPE, GMAIL_COMPOSE_SCOPE}
    assert not any(s.endswith(("/calendar", "/gmail.modify", "/gmail.readonly")) for s in scopes)
    assert "https://mail.google.com/" not in scopes


def test_postgres_only_in_production():
    assert not Settings(environment="development").use_postgres
    assert Settings(environment="production").use_postgres
