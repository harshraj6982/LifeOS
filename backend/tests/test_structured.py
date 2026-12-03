import pytest

from lifeos.models import StructuredIntent
from lifeos.structured import (
    RetriesExhaustedError,
    StructuredParseError,
    parse_structured,
    print_structured,
    with_retry,
)

GOOD = '{"goal": "g", "constraints": [], "deadline": null, "missing_information": []}'


def test_parse_print_roundtrip_and_fence():
    obj = parse_structured("```json\n" + GOOD + "\n```", StructuredIntent)
    assert parse_structured(print_structured(obj), StructuredIntent) == obj


def test_parse_invalid_raises():
    with pytest.raises(StructuredParseError):
        parse_structured("not json", StructuredIntent)


def test_with_retry_succeeds_after_failures_and_records():
    outputs = ["bad", "{}", GOOD]
    seen = []
    result = with_retry(lambda i: parse_structured(outputs[i], StructuredIntent), on_failure=seen.append)
    assert result.goal == "g"
    assert [f.attempt for f in seen] == [0, 1]
    assert seen[0].payload()["kind"] == "validation_failure"


def test_with_retry_exhausts_after_three_attempts():
    calls = []

    def fn(i):
        calls.append(i)
        return parse_structured("bad", StructuredIntent)

    with pytest.raises(RetriesExhaustedError) as ei:
        with_retry(fn)
    assert calls == [0, 1, 2]
    assert len(ei.value.failures) == 3
