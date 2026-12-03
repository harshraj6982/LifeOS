import json
from datetime import datetime, timezone

import pytest
from hypothesis import given, strategies as st

from lifeos.agents.intent_interpreter import (
    EmptyObjectiveError, IntentInterpreter, create_objective, resolve_relative_date,
)

NOW = datetime(2026, 10, 12, 3, 0, tzinfo=timezone.utc)  # Monday; Sunday 11th in New York


class FakeLLM:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0

    def complete(self, prompt):
        self.calls += 1
        return self.responses.pop(0)


GOOD = json.dumps({"goal": "g", "constraints": [], "deadline": "2000-01-01T10:00:00+00:00",
                   "missing_information": []})


@given(st.text(alphabet=" \t\n\r\u00a0"))
def test_whitespace_rejected(t):
    with pytest.raises(EmptyObjectiveError):
        create_objective(t)


@given(st.text(min_size=1).filter(lambda s: s.strip()))
def test_text_preserved(t):
    o = create_objective(t, NOW)
    assert o.text == t and o.created_at == NOW


def test_relative_dates_use_user_time_zone():
    assert str(resolve_relative_date("interview next Thursday", NOW, "America/New_York")) == "2026-10-15"
    assert str(resolve_relative_date("next Monday", NOW, "UTC")) == "2026-10-19"
    assert str(resolve_relative_date("next Monday", NOW, "America/New_York")) == "2026-10-12"
    assert resolve_relative_date("no date", NOW, "UTC") is None


def test_interpret_overrides_llm_date():
    r = IntentInterpreter(FakeLLM(GOOD), lambda: NOW).submit("job interview next Thursday", "UTC")
    assert r.success and r.objective.structured_intent.deadline.date().isoformat() == "2026-10-15"


def test_failure_keeps_editable_and_resubmittable():
    llm = FakeLLM("bad", "bad", "bad", GOOD)
    ii = IntentInterpreter(llm, lambda: NOW)
    r = ii.submit("do thing", "UTC")
    assert not r.success and r.editable and r.failure_reason and llm.calls == 3
    r2 = ii.resubmit(r.objective, "do other thing", "UTC")
    assert r2.success and r2.objective.id == r.objective.id
