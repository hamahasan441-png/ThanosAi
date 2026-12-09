"""Execution context, input/output mappings and payload bounds.

Values in a step's ``inputs`` are literals or references:

- ``$input.<name>[.<path>]``: a workflow input;
- ``$steps.<id>.output[.<path>]``: the output of a dependency;
- ``$steps.<id>.status``: the final status of a dependency.

A literal string that must start with ``$`` is written ``$$...``. Nothing is
evaluated: a reference is a path lookup in JSON data.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

MAX_INPUT_BYTES = 64 * 1024
MAX_OUTPUT_BYTES = 256 * 1024
MAX_DEPTH = 8

_REF = re.compile(r"^\$(input|steps)\.([A-Za-z0-9_]+)((?:\.[A-Za-z0-9_-]+)*)$")
_SENSITIVE_KEY = re.compile(
    r"(pass(word)?|secret|token|api[_-]?key|authorization|credential|private[_-]?key|cookie)",
    re.I,
)
_SECRET_TEXT = re.compile(
    r"(?i)((?:api[_-]?key|token|secret|password|authorization)\s*[=:]\s*)(\S+)"
    r"|(Bearer\s+)([A-Za-z0-9._~+/=-]{8,})"
)


class PayloadError(ValueError):
    pass


@dataclass(frozen=True)
class Ref:
    root: str  # "input" or "steps"
    name: str
    path: tuple[str, ...]


def parse_ref(value: Any) -> Ref | None:
    if not isinstance(value, str) or not value.startswith("$") or value.startswith("$$"):
        return None
    m = _REF.match(value)
    if m is None:
        raise PayloadError(f"malformed reference {value!r}")
    path = tuple(p for p in m.group(3).split(".") if p)
    if m.group(1) == "steps" and (not path or path[0] not in ("output", "status")):
        raise PayloadError(f"{value!r}: a step reference must use .output or .status")
    return Ref(m.group(1), m.group(2), path)


def refs_in(value: Any) -> list[Ref]:
    """Every reference inside a (possibly nested) mapping value."""
    out: list[Ref] = []
    if isinstance(value, dict):
        for v in value.values():
            out.extend(refs_in(v))
    elif isinstance(value, list):
        for v in value:
            out.extend(refs_in(v))
    else:
        ref = parse_ref(value)
        if ref is not None:
            out.append(ref)
    return out


def _walk(data: Any, path: tuple[str, ...]) -> Any:
    for part in path:
        if isinstance(data, dict):
            data = data.get(part)
        elif isinstance(data, list) and part.isdigit() and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data


@dataclass
class ExecutionContext:
    workflow_id: str
    version: int
    execution_id: str
    correlation_id: str
    inputs: dict[str, Any]
    steps: dict[str, dict[str, Any]]  # step id -> {"status", "output"} of dependencies only
    step_id: str = ""
    attempt: int = 0
    deadline_at: float | None = None
    approval_id: str | None = None
    external_ref: dict[str, Any] | None = None
    idempotency_key: str = ""
    provenance: list[str] = field(default_factory=list)

    def resolve(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self.resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.resolve(v) for v in value]
        if isinstance(value, str) and value.startswith("$$"):
            return value[1:]
        ref = parse_ref(value)
        if ref is None:
            return value
        if ref.root == "input":
            return _walk(self.inputs.get(ref.name), ref.path)
        dep = self.steps.get(ref.name)
        if dep is None:
            raise PayloadError(f"step {ref.name!r} is not a dependency of {self.step_id!r}")
        if ref.path[0] == "status":
            return dep.get("status")
        return _walk(dep.get("output"), ref.path[1:])


def depth(value: Any, level: int = 0) -> int:
    if isinstance(value, dict):
        return max([depth(v, level + 1) for v in value.values()] or [level + 1])
    if isinstance(value, list):
        return max([depth(v, level + 1) for v in value] or [level + 1])
    return level


def check_payload(value: Any, *, limit: int, what: str) -> str:
    """JSON-encode a payload, refusing non-JSON data, oversize and deep nesting."""
    try:
        text = json.dumps(value, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise PayloadError(f"{what} is not JSON-compatible: {exc}") from exc
    if len(text.encode()) > limit:
        raise PayloadError(f"{what} is larger than {limit} bytes; store it and pass a record id")
    if depth(value) > MAX_DEPTH:
        raise PayloadError(f"{what} is nested deeper than {MAX_DEPTH} levels")
    return text


def sensitive_keys(value: Any, prefix: str = "") -> list[str]:
    """Keys that look like credentials. Workflow payloads must not carry them."""
    found: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if _SENSITIVE_KEY.search(str(k)):
                found.append(prefix + str(k))
            found.extend(sensitive_keys(v, f"{prefix}{k}."))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            found.extend(sensitive_keys(v, f"{prefix}{i}."))
    return found


def redact(text: str, limit: int = 2000) -> str:
    def sub(m: re.Match[str]) -> str:
        if m.group(1):
            return m.group(1) + "[redacted]"
        return m.group(3) + "[redacted]"

    return _SECRET_TEXT.sub(sub, str(text))[:limit]


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def evaluate(op: str, left: Any, right: Any) -> bool:
    """A condition over resolved JSON values. No expression language: one
    operator, two operands."""
    if op == "eq":
        return bool(left == right)
    if op == "ne":
        return bool(left != right)
    if op == "exists":
        return left is not None
    if op == "truthy":
        return bool(left)
    if op == "in":
        if isinstance(right, (list, str)):
            return left in right if isinstance(right, list) or isinstance(left, str) else False
        raise PayloadError("'in' needs a list or string on the right")
    if op in ("gt", "ge", "lt", "le"):
        if not (_number(left) and _number(right)):
            raise PayloadError(
                f"{op} compares numbers; got {type(left).__name__} and {type(right).__name__}"
            )
        return {
            "gt": left > right,
            "ge": left >= right,
            "lt": left < right,
            "le": left <= right,
        }[op]
    raise PayloadError(f"unknown operator {op!r}")
