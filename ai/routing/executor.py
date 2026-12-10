"""Governed provider execution: the fallback chain with the operational
rules M12 needs on top of ``complete_with_fallback``.

- bounded retries with exponential backoff and full jitter;
- a per-call timeout and cooperative cancellation;
- rate limits: the provider's Retry-After starts a cooldown; a routed
  request moves to the next provider, a pinned one waits (bounded) or fails;
- a circuit breaker hook (``allow`` / ``on_success`` / ``on_failure``);
- a per-request budget: a model whose *known* estimate exceeds it is skipped;
- fatal kinds (authentication, capability, configuration, billing, refusal)
  are never retried on the same model;
- idempotency: a repeated key returns the first successful result;
- a user-pinned model is never replaced; a failure stays a failure.

Every attempt is recorded, including skipped ones, so a provider that was
not executed is never reported as consulted.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from ai.core.contracts import AIRequest, AIResponse, ContractError
from ai.routing.fallback import ProviderCallError
from ai.routing.telemetry import Telemetry

FATAL = frozenset({"authentication", "capability", "configuration", "billing", "refusal"})
STATUSES = ("succeeded", "failed", "cancelled", "budget_exceeded", "not_executed")


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay_s: float = 0.5
    max_delay_s: float = 8.0
    timeout_s: float = 60.0
    max_wait_for_rate_limit_s: float = 30.0

    def check(self) -> None:
        if not 1 <= self.max_attempts <= 6:
            raise ContractError("max_attempts must be 1..6")
        if self.base_delay_s < 0 or self.max_delay_s < self.base_delay_s:
            raise ContractError("invalid backoff delays")
        if not 0 < self.timeout_s <= 600:
            raise ContractError("timeout_s must be in (0, 600]")

    def backoff(self, attempt: int, rng: random.Random) -> float:
        # Full jitter: uniform in [0, min(cap, base * 2^attempt)].
        return rng.uniform(0, min(self.max_delay_s, self.base_delay_s * (2**attempt)))


@dataclass
class Attempt:
    provider: str
    model: str
    attempt: int
    outcome: str  # ok | <error kind> | skipped_* | cancelled
    latency_ms: float | None = None
    retry_after_s: float | None = None
    waited_s: float = 0.0


@dataclass
class ExecutionResult:
    status: str
    response: AIResponse | None
    attempts: list[Attempt] = field(default_factory=list)
    error: str | None = None
    error_kind: str | None = None
    pinned: bool = False
    idempotency_key: str | None = None
    replayed: bool = False

    @property
    def executed(self) -> bool:
        return any(a.outcome == "ok" or not a.outcome.startswith("skipped") for a in self.attempts)

    def as_dict(self) -> dict[str, Any]:
        r = self.response
        return {
            "status": self.status,
            "provider": r.provider if r else None,
            "model": r.model if r else None,
            "content": r.content if r else None,
            "finish_reason": r.finish_reason if r else None,
            "usage": (
                {"input_tokens": r.usage.input_tokens, "output_tokens": r.usage.output_tokens,
                 "total_tokens": r.usage.total_tokens}
                if r else None
            ),
            "attempts": [asdict(a) for a in self.attempts],
            "error": self.error,
            "error_kind": self.error_kind,
            "pinned": self.pinned,
            "replayed": self.replayed,
        }


Caller = Callable[[str, str, AIRequest], Awaitable[AIResponse]]


class ProviderExecutor:
    def __init__(
        self,
        call: Caller,
        *,
        telemetry: Telemetry | None = None,
        allow: Callable[[str], bool] = lambda provider: True,
        on_success: Callable[[str], None] = lambda provider: None,
        on_failure: Callable[[str], None] = lambda provider: None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.perf_counter,
        cache_size: int = 256,
    ) -> None:
        self.call = call
        self.telemetry = telemetry
        self.allow = allow
        self.on_success = on_success
        self.on_failure = on_failure
        self.sleep = sleep
        self.rng = rng or random.Random()
        self.clock = clock
        self._done: OrderedDict[str, ExecutionResult] = OrderedDict()
        self._cache_size = cache_size

    async def _wait(self, seconds: float, cancel: asyncio.Event | None) -> bool:
        """Sleep; return False if cancelled meanwhile."""
        if seconds <= 0:
            return not (cancel and cancel.is_set())
        if cancel is None:
            await self.sleep(seconds)
            return True
        try:
            await asyncio.wait_for(cancel.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return True
        return False

    async def execute(
        self,
        request: AIRequest,
        chain: tuple[tuple[str, str], ...],
        *,
        policy: RetryPolicy | None = None,
        pinned: bool = False,
        cancel: asyncio.Event | None = None,
        idempotency_key: str | None = None,
        budget_usd: float | None = None,
        estimate: Callable[[str], float | None] = lambda model: None,
    ) -> ExecutionResult:
        pol = policy or RetryPolicy()
        pol.check()
        if request.stream:
            raise ContractError("the executor does not run streams")
        if not chain:
            return ExecutionResult("not_executed", None, error="no eligible model",
                                   error_kind="no_eligible_model", pinned=pinned)
        if pinned and len(chain) > 1:
            raise ContractError("a pinned request has exactly one model")
        if idempotency_key and idempotency_key in self._done:
            prior = self._done[idempotency_key]
            return ExecutionResult(prior.status, prior.response, list(prior.attempts),
                                   prior.error, prior.error_kind, prior.pinned,
                                   idempotency_key, replayed=True)
        result = ExecutionResult("failed", None, pinned=pinned, idempotency_key=idempotency_key)
        over_budget = 0
        for provider, model in chain:
            est = estimate(model)
            if budget_usd is not None and est is not None and est > budget_usd:
                result.attempts.append(Attempt(provider, model, 0, "skipped_budget"))
                over_budget += 1
                continue
            if not self.allow(provider):
                result.attempts.append(Attempt(provider, model, 0, "skipped_circuit_open"))
                continue
            wait = self.telemetry.cooldown_remaining(provider) if self.telemetry else None
            if wait is not None:
                if not pinned or wait > pol.max_wait_for_rate_limit_s:
                    result.attempts.append(
                        Attempt(provider, model, 0, "skipped_cooldown", retry_after_s=wait)
                    )
                    continue
                if not await self._wait(wait, cancel):
                    return self._cancelled(result)
            outbound = AIRequest(
                model=model, messages=request.messages, temperature=request.temperature,
                max_tokens=request.max_tokens, stream=False, task=request.task,
                requires_vision=request.requires_vision, request_id=request.request_id,
                route=False,
            )
            for attempt in range(pol.max_attempts):
                if cancel is not None and cancel.is_set():
                    return self._cancelled(result)
                started = self.clock()
                try:
                    response = await asyncio.wait_for(
                        self.call(provider, model, outbound), timeout=pol.timeout_s
                    )
                except asyncio.TimeoutError:
                    exc: ProviderCallError = ProviderCallError(
                        "provider call timed out", retryable=True, kind="timeout"
                    )
                except ProviderCallError as err:
                    exc = err
                except asyncio.CancelledError:
                    return self._cancelled(result)
                except Exception as err:  # noqa: BLE001 - normalised, never re-labelled ok
                    exc = ProviderCallError(err.__class__.__name__, retryable=False, kind="error")
                else:
                    ms = (self.clock() - started) * 1000
                    result.attempts.append(Attempt(provider, model, attempt + 1, "ok", ms))
                    if self.telemetry:
                        self.telemetry.record_success(
                            provider, model, ms,
                            input_tokens=response.usage.input_tokens,
                            output_tokens=response.usage.output_tokens,
                        )
                    self.on_success(provider)
                    result.status, result.response = "succeeded", response
                    result.error = result.error_kind = None
                    self._remember(idempotency_key, result)
                    return result
                ms = (self.clock() - started) * 1000
                result.attempts.append(
                    Attempt(provider, model, attempt + 1, exc.kind, ms, exc.retry_after)
                )
                result.error, result.error_kind = str(exc), exc.kind
                if self.telemetry:
                    self.telemetry.record_failure(provider, model, exc.kind,
                                                  retry_after=exc.retry_after)
                self.on_failure(provider)
                if exc.kind in FATAL or not exc.retryable:
                    break
                if exc.kind == "rate_limit" and not pinned:
                    break  # cooldown started; try the next provider
                if attempt + 1 >= pol.max_attempts:
                    break
                delay = pol.backoff(attempt, self.rng)
                if exc.kind == "rate_limit" and exc.retry_after is not None:
                    if exc.retry_after > pol.max_wait_for_rate_limit_s:
                        break
                    delay = max(delay, exc.retry_after)
                result.attempts[-1].waited_s = delay
                if not await self._wait(delay, cancel):
                    return self._cancelled(result)
            if pinned:
                break
        if over_budget and over_budget == len(chain):
            result.status = "budget_exceeded"
            result.error = "every model's known estimate exceeds the request budget"
            result.error_kind = "budget_exceeded"
        elif not any(not a.outcome.startswith("skipped") for a in result.attempts):
            result.status = "not_executed"
            result.error = result.error or "no provider could be called"
            result.error_kind = result.error_kind or "not_executed"
        return result

    @staticmethod
    def _cancelled(result: ExecutionResult) -> ExecutionResult:
        result.status = "cancelled"
        result.response = None
        result.error, result.error_kind = "cancelled", "cancelled"
        return result

    def _remember(self, key: str | None, result: ExecutionResult) -> None:
        if not key:
            return
        self._done[key] = result
        while len(self._done) > self._cache_size:
            self._done.popitem(last=False)
