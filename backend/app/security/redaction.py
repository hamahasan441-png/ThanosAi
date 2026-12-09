"""Redaction for logs, audit details, events, reports and provider prompts."""

from __future__ import annotations

import re
from typing import Any

from app.core.logging import redact as redact_assignments

SENSITIVE_KEY = re.compile(
    r"(?i)(pass(word|wd)?|secret|token|api[_-]?key|authorization|cookie|credential|"
    r"private[_-]?key|recovery[_-]?code|totp|mfa[_-]?secret|session[_-]?token|hmac|signature)"
)
# Value shapes that are credentials whatever key they sit under.
_PATTERNS = (
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),  # OpenAI-style keys
    re.compile(r"\bsk-or-[A-Za-z0-9_-]{16,}\b"),  # OpenRouter
    re.compile(r"\bxai-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),  # GitHub tokens
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),  # AWS access key id
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\bthn_[a-z]{2,8}_[A-Za-z0-9_-]{20,}"),  # THANOS session/service tokens
    re.compile(r"(?i)(postgres(ql)?(\+\w+)?|redis|mysql)://[^:@/\s]+:[^@/\s]+@"),
)
MARK = "[redacted]"


def redact_text(text: str) -> str:
    out = redact_assignments(text)
    for p in _PATTERNS:
        out = p.sub(MARK, out)
    return out


def contains_secret(text: str) -> bool:
    return redact_text(text) != text


def redact_obj(value: Any, depth: int = 0) -> Any:
    """Copy of ``value`` with sensitive keys and credential-shaped strings masked."""
    if depth > 12:
        return MARK
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            key = str(k)
            out[key] = (
                MARK
                if SENSITIVE_KEY.search(key) and v not in (None, "", False)
                else redact_obj(v, depth + 1)
            )
        return out
    if isinstance(value, (list, tuple)):
        return [redact_obj(v, depth + 1) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
