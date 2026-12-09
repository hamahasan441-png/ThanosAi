"""Failure classification and retry backoff."""

from __future__ import annotations

import random
from dataclasses import dataclass

from ai.workflows.context import redact
from ai.workflows.contracts import TRANSIENT, RetryPolicy
from ai.workflows.registry import TaskError


@dataclass(frozen=True)
class Failure:
    category: str
    code: str
    message: str
    retry_after_s: float | None = None

    @property
    def transient(self) -> bool:
        return self.category in TRANSIENT

    def as_dict(self) -> dict[str, object]:
        return {
            "category": self.category,
            "code": self.code,
            "message": self.message,
            "retry_after_s": self.retry_after_s,
        }


def classify(exc: BaseException) -> Failure:
    """Map an exception to a category. Unknown exceptions are not transient:
    retrying a bug only repeats it."""
    if isinstance(exc, TaskError):
        return Failure(exc.category, exc.code, redact(str(exc)), exc.retry_after_s)
    if isinstance(exc, TimeoutError):
        return Failure("timeout", "timeout", redact(str(exc) or "timed out"))
    if isinstance(exc, ConnectionError):
        return Failure("connection", "connection", redact(str(exc) or "connection failed"))
    if isinstance(exc, ValueError):
        return Failure("invalid_input", "invalid_input", redact(str(exc)))
    return Failure("internal", type(exc).__name__, redact(str(exc) or type(exc).__name__))


def should_retry(policy: RetryPolicy, failure: Failure, attempt: int, retryable: bool) -> bool:
    return (
        retryable
        and failure.transient
        and failure.category in policy.retry_on
        and attempt < policy.max_attempts
    )


def backoff(
    policy: RetryPolicy,
    attempt: int,
    retry_after_s: float | None = None,
    rng: random.Random | None = None,
) -> float:
    """Delay before attempt ``attempt + 1``. ``attempt`` counts from 1."""
    delay = policy.initial_delay_s * policy.multiplier ** max(attempt - 1, 0)
    delay = min(delay, policy.max_delay_s)
    if policy.jitter and delay > 0:
        # Full jitter over the upper half keeps a floor while spreading retries.
        delay = (rng or random).uniform(delay / 2, delay)
    if retry_after_s is not None:
        delay = max(delay, min(retry_after_s, policy.max_delay_s))
    return delay
