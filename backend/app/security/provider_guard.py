"""Provider guard: the boundary between THANOS and an external model.

* Outbound: secret-shaped values are masked before any prompt leaves the
  process (sensitive-data filtering). Credentials are never part of a prompt.
* Availability: one circuit breaker per provider. After repeated failures the
  provider is skipped for a cool-down; routed requests fall back to the next
  candidate whose breaker is closed. Deterministic engines never need one.
* Inbound: model output is untrusted. A tool call a model proposes is
  validated against the agent's allowlist and the tool's argument schema; a
  model can never grant itself anything, and a provider never executes a
  privileged operation, because nothing here executes the proposal.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ai.core.governance import PROHIBITED_OPERATIONS
from app.security.redaction import contains_secret, redact_text


@dataclass
class CircuitBreaker:
    name: str
    failure_threshold: int = 5
    reset_s: float = 30.0
    clock: Callable[[], float] = time.monotonic
    state: str = "closed"  # closed | open | half_open
    failures: int = 0
    opened_at: float | None = None
    total_failures: int = 0
    total_calls: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def allow(self) -> bool:
        with self._lock:
            if self.state == "open":
                if self.opened_at is not None and self.clock() - self.opened_at >= self.reset_s:
                    self.state = "half_open"  # one trial call
                    return True
                return False
            return True

    def success(self) -> None:
        with self._lock:
            self.total_calls += 1
            self.state, self.failures, self.opened_at = "closed", 0, None

    def failure(self) -> None:
        with self._lock:
            self.total_calls += 1
            self.total_failures += 1
            self.failures += 1
            if self.state == "half_open" or self.failures >= self.failure_threshold:
                self.state, self.opened_at = "open", self.clock()

    def view(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "state": self.state,
            "consecutive_failures": self.failures,
            "failure_threshold": self.failure_threshold,
            "reset_s": self.reset_s,
            "total_calls": self.total_calls,
            "total_failures": self.total_failures,
        }


class BreakerRegistry:
    def __init__(self, failure_threshold: int = 5, reset_s: float = 30.0) -> None:
        self._b: dict[str, CircuitBreaker] = {}
        self._lock = threading.Lock()
        self.failure_threshold = failure_threshold
        self.reset_s = reset_s

    def get(self, name: str) -> CircuitBreaker:
        with self._lock:
            if name not in self._b:
                self._b[name] = CircuitBreaker(name, self.failure_threshold, self.reset_s)
            return self._b[name]

    def views(self) -> list[dict[str, Any]]:
        with self._lock:
            return [b.view() for b in self._b.values()]

    def reset(self, name: str) -> bool:
        with self._lock:
            b = self._b.get(name)
        if b is None:
            return False
        b.success()
        return True


# Process-wide: providers are shared by every request in a process.
BREAKERS = BreakerRegistry()


def sanitize_outbound(messages: list[dict[str, str]]) -> tuple[list[dict[str, str]], int]:
    """Mask credential-shaped values in prompt messages; return the count masked."""
    out, masked = [], 0
    for m in messages:
        content = m.get("content", "")
        clean = redact_text(content)
        if clean != content:
            masked += 1
        out.append({**m, "content": clean})
    return out, masked


@dataclass(frozen=True)
class ToolArg:
    type: type
    max_len: int = 2000
    required: bool = True


# Argument schemas for tools a model may propose. Unknown tools are refused.
TOOL_SCHEMAS: dict[str, dict[str, ToolArg]] = {
    "workspace.read": {},
    "workspace.write": {"text": ToolArg(str, 8000)},
    "web.fetch": {"url": ToolArg(str, 2048)},
}


class ProposalRejected(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def validate_tool_proposal(
    proposal: Any, allowed_tools: tuple[str, ...] | list[str]
) -> dict[str, Any]:
    """Return a clean ``{"tool", "args"}`` or raise. Never executes anything."""
    if not isinstance(proposal, dict):
        raise ProposalRejected("malformed", "a tool proposal must be an object")
    tool = proposal.get("tool")
    args = proposal.get("args", {})
    if not isinstance(tool, str) or not isinstance(args, dict):
        raise ProposalRejected("malformed", "tool must be a string and args an object")
    if tool in PROHIBITED_OPERATIONS or any(
        k in proposal for k in ("grant", "permissions", "role", "capability", "approved")
    ):
        raise ProposalRejected(
            "prohibited", "a model cannot propose grants, approvals or prohibited tools"
        )
    if tool not in allowed_tools:
        raise ProposalRejected("not_allowed", f"{tool} is not in this agent's allowlist")
    schema = TOOL_SCHEMAS.get(tool)
    if schema is None:
        raise ProposalRejected("unknown_tool", f"{tool} has no argument schema")
    extra = set(args) - set(schema)
    if extra:
        raise ProposalRejected("bad_args", f"unexpected arguments: {', '.join(sorted(extra))}")
    clean: dict[str, Any] = {}
    for name, spec in schema.items():
        if name not in args:
            if spec.required:
                raise ProposalRejected("bad_args", f"missing argument {name}")
            continue
        v = args[name]
        if not isinstance(v, spec.type) or (isinstance(v, str) and len(v) > spec.max_len):
            raise ProposalRejected("bad_args", f"argument {name} has the wrong type or length")
        if isinstance(v, str) and contains_secret(v):
            raise ProposalRejected(
                "sensitive", f"argument {name} carries a credential-shaped value"
            )
        clean[name] = v
    if tool == "web.fetch" and not str(clean["url"]).startswith("https://"):
        raise ProposalRejected(
            "bad_args", "web.fetch takes an https URL; the web layer applies SSRF rules"
        )
    return {"tool": tool, "args": clean, "trust": "untrusted_model_proposal"}
