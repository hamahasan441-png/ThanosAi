"""Bounded fallback. Non-idempotent tool calls are not replayed."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from ai.core.contracts import AIRequest, AIResponse, ContractError


class ProviderCallError(ContractError):
    def __init__(
        self, message: str, *, retryable: bool, kind: str, retry_after: float | None = None
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.kind = kind
        # Seconds the provider asked us to wait (HTTP Retry-After), when it said.
        self.retry_after = retry_after


@dataclass(frozen=True)
class FallbackStep:
    provider: str
    model: str
    outcome: str
    detail: str


@dataclass(frozen=True)
class FallbackResult:
    response: AIResponse | None
    steps: tuple[FallbackStep, ...]
    error: str | None


Caller = Callable[[str, str, AIRequest], Awaitable[AIResponse]]


async def complete_with_fallback(
    request: AIRequest,
    chain: tuple[tuple[str, str], ...],
    call: Caller,
    *,
    max_attempts: int = 3,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rng: random.Random | None = None,
) -> FallbackResult:
    """Try each (provider, model) once, with bounded retries on retryable errors.

    ``request`` is not mutated. If the original request already contains a tool
    result, a later provider is not asked to repeat that tool call; the same
    messages are forwarded and the caller must not re-execute tools.
    """

    if request.stream:
        raise ContractError("fallback does not retry a stream; cancel and start a new request")
    if not chain:
        raise ContractError("fallback chain is empty")
    if max_attempts < 1:
        raise ContractError("max_attempts must be positive")
    roll = rng or random.Random(0)
    steps: list[FallbackStep] = []
    last_error = "all providers failed"
    for provider, model in chain:
        attempt_request = AIRequest(
            model=model,
            messages=request.messages,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            stream=False,
            task=request.task,
            requires_vision=request.requires_vision,
            request_id=request.request_id,
            route=False,
        )
        for attempt in range(max_attempts):
            try:
                response = await call(provider, model, attempt_request)
            except ProviderCallError as exc:
                steps.append(
                    FallbackStep(provider, model, exc.kind, str(exc)),
                )
                last_error = str(exc)
                fatal = exc.kind in {"authentication", "capability", "configuration"}
                if not exc.retryable or fatal:
                    break
                if attempt + 1 < max_attempts:
                    delay = min(2.0, 0.05 * (2**attempt)) + roll.random() * 0.01
                    await sleep(delay)
                continue
            except Exception as exc:  # noqa: BLE001 — normalized for the caller
                steps.append(FallbackStep(provider, model, "error", exc.__class__.__name__))
                last_error = exc.__class__.__name__
                break
            else:
                steps.append(FallbackStep(provider, model, "ok", "completed"))
                return FallbackResult(response=response, steps=tuple(steps), error=None)
    return FallbackResult(response=None, steps=tuple(steps), error=last_error)
