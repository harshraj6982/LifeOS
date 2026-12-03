"""Secret redaction (Requirements 13.1, 13.2, 13.4).

A recursive redactor for nested dicts, lists, tuples and strings, plus helpers
for each write boundary: prompt building, logging, Execution_Events,
Audit_Records and Artifacts. Persistence layers call these helpers before
storing or displaying data.
"""

from __future__ import annotations

import logging
import re
from typing import Any

REDACTION_MARKER = "[REDACTED]"

# Dict keys whose values are always treated as Secrets.
_SENSITIVE_KEY = re.compile(
    r"(pass(word|wd)?|secret|token|api[_-]?key|apikey|authorization|"
    r"credential|private[_-]?key|client[_-]?secret|access[_-]?key)",
    re.IGNORECASE,
)

# Patterns for Secret-shaped values inside strings.
_SECRET_PATTERNS: list[re.Pattern[str]] = [
    # PEM private key blocks
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
        re.DOTALL,
    ),
    # Bearer / Basic authorization values
    re.compile(r"\b(?:Bearer|Basic)\s+[A-Za-z0-9\-._~+/]{8,}=*", re.IGNORECASE),
    # JSON Web Tokens
    re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"),
    # Google OAuth access / refresh tokens and API keys
    re.compile(r"\bya29\.[A-Za-z0-9_\-.]{10,}"),
    re.compile(r"\b1//[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bAIza[A-Za-z0-9_\-]{30,}"),
    re.compile(r"\bGOCSPX-[A-Za-z0-9_\-]{10,}"),
    # Common vendor API keys
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    # key=value / key: value assignments of sensitive names
    re.compile(
        r"""(?ix)
        \b(?:password|passwd|pwd|secret|client[_-]?secret|api[_-]?key|apikey|
             access[_-]?token|refresh[_-]?token|auth[_-]?token|token)
        (["']?\s*[:=]\s*["']?)
        [^\s"',;&]{3,}
        """
    ),
]

# The final pattern keeps the "key=" prefix; handled via a function below.
_ASSIGNMENT_PATTERN = _SECRET_PATTERNS[-1]


def redact_string(text: str) -> str:
    """Replace every Secret-shaped substring of ``text`` with the marker."""
    for pattern in _SECRET_PATTERNS:
        if pattern is _ASSIGNMENT_PATTERN:
            text = pattern.sub(
                lambda m: m.group(0)[: m.start(1) - m.start(0)] + m.group(1) + REDACTION_MARKER,
                text,
            )
        else:
            text = pattern.sub(REDACTION_MARKER, text)
    return text


def contains_secret(value: Any) -> bool:
    """Return True if ``value`` (at any depth) changes under redaction."""
    return redact(value) != value


def redact(value: Any) -> Any:
    """Return a copy of ``value`` with Secrets replaced by the redaction marker.

    Handles nested dicts, lists, tuples, sets and strings. Values under
    sensitive-looking dict keys are replaced wholesale. Other types pass
    through unchanged. The input is never mutated.
    """
    if isinstance(value, str):
        return redact_string(value)
    if isinstance(value, dict):
        out: dict[Any, Any] = {}
        for k, v in value.items():
            if isinstance(k, str) and _SENSITIVE_KEY.search(k) and v is not None:
                out[redact_string(k)] = REDACTION_MARKER
            else:
                out[redact_string(k) if isinstance(k, str) else k] = redact(v)
        return out
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, tuple):
        return tuple(redact(v) for v in value)
    if isinstance(value, (set, frozenset)):
        return type(value)(redact(v) for v in value)
    # pydantic SecretStr and similar never expose their value.
    if type(value).__name__ in {"SecretStr", "SecretBytes"}:
        return REDACTION_MARKER
    return value


# --- Boundary helpers -------------------------------------------------------


def redact_prompt(prompt: str) -> str:
    """Prompt-building boundary (13.1): call on final prompt text."""
    return redact_string(prompt)


def redact_prompt_context(context: Any) -> Any:
    """Prompt-building boundary (13.1): call on context objects before serialising."""
    return redact(context)


def redact_tool_params(params: Any) -> Any:
    """Tool call parameter boundary (13.4)."""
    return redact(params)


def redact_tool_response(response: Any) -> Any:
    """Tool response boundary (13.4)."""
    return redact(response)


def redact_event_payload(payload: Any) -> Any:
    """Execution_Event boundary (13.2)."""
    return redact(payload)


def redact_audit_record(record: Any) -> Any:
    """Audit_Record boundary (13.2)."""
    return redact(record)


def redact_artifact_content(content: Any) -> Any:
    """Artifact boundary (13.2): applies to content and metadata alike."""
    return redact(content)


class RedactingFilter(logging.Filter):
    """Logging boundary (13.2): scrubs message, args and extra string fields."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # malformed format/args; fall back to raw msg
            message = str(record.msg)
        record.msg = redact_string(message)
        record.args = None
        if record.exc_text:
            record.exc_text = redact_string(record.exc_text)
        return True


def install_log_redaction(logger: logging.Logger | None = None) -> RedactingFilter:
    """Attach a RedactingFilter to the root logger's handlers (or ``logger``)."""
    flt = RedactingFilter()
    target = logger if logger is not None else logging.getLogger()
    target.addFilter(flt)
    for handler in target.handlers:
        handler.addFilter(flt)
    return flt
