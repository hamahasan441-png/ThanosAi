"""Build the AI core from settings. No model is registered without an operator list."""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import AsyncIterator

from ai.core.budget import BudgetExceeded, enforce_request_budget, estimate_cost_usd
from ai.core.context import estimate_messages
from ai.core.contracts import AIRequest, ChatMessage, ModelCapabilities
from ai.core.registry import InMemoryModelRegistry
from ai.providers.anthropic import AnthropicProvider
from ai.providers.gemini import GeminiProvider
from ai.providers.openai_compatible import OpenAICompatibleProvider
from ai.routing.engine import RoutingPreferences, StrategyRouter
from ai.routing.fallback import ProviderCallError, complete_with_fallback
from ai.routing.telemetry import DEFAULT_COOLDOWN_S, Telemetry
from app.config.settings import Settings
from app.core.errors import AppError
from app.security.provider_guard import BREAKERS, sanitize_outbound
from app.services import model_selection


def _ids(raw: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _tags(raw: str) -> dict[str, tuple[str, ...]]:
    declared: dict[str, tuple[str, ...]] = {}
    for entry in raw.split(";"):
        model_id, sep, tags = entry.partition("=")
        if not sep or not model_id.strip():
            continue
        declared[model_id.strip()] = tuple(
            tag.strip().lower() for tag in tags.split("|") if tag.strip()
        )
    return declared


# Observed latency, failures and rate-limit cooldowns of this process.
TELEMETRY = Telemetry()
PROVIDERS = ("xai", "openrouter", "openai", "ollama", "vllm", "anthropic", "gemini")
ADAPTERS = {"anthropic": "anthropic_native", "gemini": "gemini_native"}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _entries(raw: str) -> list[tuple[str, list[str]]]:
    out = []
    for entry in raw.split(";"):
        model_id, sep, rest = entry.partition("=")
        if sep and model_id.strip():
            out.append((model_id.strip(), [x.strip() for x in rest.split("|")]))
    return out


def declared_prices(raw: str) -> tuple[dict[str, dict[str, object]], list[str]]:
    """Operator-declared prices. One without a source and a date is refused."""
    prices: dict[str, dict[str, object]] = {}
    errors: list[str] = []
    for model_id, parts in _entries(raw):
        try:
            if len(parts) != 4 or not parts[2] or not _DATE.match(parts[3]):
                raise ValueError
            pin, pout = float(parts[0]), float(parts[1])
            if pin < 0 or pout < 0:
                raise ValueError
        except ValueError:
            errors.append(f"{model_id}: price needs in|out|source|YYYY-MM-DD")
            continue
        prices[model_id] = {"input": pin, "output": pout, "source": parts[2][:200],
                            "retrieved_at": parts[3]}
    return prices, errors


def declared_limits(raw: str) -> tuple[dict[str, tuple[int | None, int | None]], list[str]]:
    limits: dict[str, tuple[int | None, int | None]] = {}
    errors: list[str] = []
    for model_id, parts in _entries(raw):
        try:
            ctx = int(parts[0]) if parts and parts[0] else None
            out = int(parts[1]) if len(parts) > 1 and parts[1] else None
            if (ctx is not None and ctx <= 0) or (out is not None and out <= 0):
                raise ValueError
        except ValueError:
            errors.append(f"{model_id}: limits need <context>|<max output> positive integers")
            continue
        limits[model_id] = (ctx, out)
    return limits, errors


def declared_priorities(raw: str) -> tuple[dict[str, int], list[str]]:
    out: dict[str, int] = {}
    errors: list[str] = []
    for model_id, parts in _entries(raw):
        try:
            out[model_id] = int(parts[0])
        except (ValueError, IndexError):
            errors.append(f"{model_id}: priority must be an integer")
    return out, errors


def _secret(value: object) -> str | None:
    if value is None:
        return None
    getter = getattr(value, "get_secret_value", None)
    if callable(getter):
        text = str(getter())
        return text or None
    text = str(value).strip()
    return text or None


def provider_specs(settings: Settings) -> list[tuple[str, str | None, str | None, str, bool]]:
    """(name, base_url, key, model list, key required). Keys stay in memory only."""
    return [
        ("xai", settings.xai_base_url, _secret(settings.xai_api_key), settings.xai_models, True),
        ("openrouter", settings.openrouter_base_url, _secret(settings.openrouter_api_key),
         settings.openrouter_models, True),
        ("openai", settings.openai_base_url, _secret(settings.openai_api_key),
         settings.openai_models, True),
        ("ollama", settings.ollama_base_url, None, settings.ollama_models, False),
        ("vllm", settings.vllm_base_url, _secret(settings.vllm_api_key), settings.vllm_models,
         False),
        ("anthropic", settings.anthropic_base_url, _secret(settings.anthropic_api_key),
         settings.anthropic_models, True),
        ("gemini", settings.gemini_base_url, _secret(settings.gemini_api_key),
         settings.gemini_models, True),
    ]


def make_provider(name: str, base_url: str, api_key: str | None) -> object:
    if name == "anthropic":
        return AnthropicProvider(name, base_url=base_url, api_key=api_key)
    if name == "gemini":
        return GeminiProvider(name, base_url=base_url, api_key=api_key)
    return OpenAICompatibleProvider(name, base_url=base_url, api_key=api_key)


def model_lists(settings: Settings) -> dict[str, tuple[tuple[str, ...], str | None]]:
    """Provider -> (model ids, where they come from): the owner's choice
    (``selection``) replaces the ``THANOS_<PROVIDER>_MODELS`` list (``settings``)."""
    chosen = model_selection.load(settings.model_selection_path)
    out: dict[str, tuple[tuple[str, ...], str | None]] = {}
    for name, _base, _key, models, _req in provider_specs(settings):
        if name in chosen:
            out[name] = (chosen[name], "selection")
        else:
            ids = _ids(models)
            out[name] = (ids, "settings" if ids else None)
    return out


def build_runtime(
    settings: Settings,
    *,
    include_unlisted: bool = False,
) -> tuple[InMemoryModelRegistry, dict[str, OpenAICompatibleProvider]]:
    """Registry and adapters. ``include_unlisted`` also returns the adapter of
    a provider that has its credential but no model yet, for discovery only;
    such a provider registers no model, so nothing routes to it."""
    streaming = set(_ids(settings.declared_streaming_models))
    tags = _tags(settings.declared_model_tags)
    prices, _ = declared_prices(settings.declared_model_prices)
    limits, _ = declared_limits(settings.declared_model_limits)
    priorities, _ = declared_priorities(settings.declared_model_priorities)
    registry = InMemoryModelRegistry()
    providers: dict[str, OpenAICompatibleProvider] = {}
    specs = provider_specs(settings)
    lists = model_lists(settings)
    for name, base_url, api_key, _models, key_required in specs:
        model_ids = lists[name][0]
        if not base_url or not (model_ids or include_unlisted):
            continue
        if key_required and not api_key:
            continue
        provider = make_provider(name, base_url, api_key)
        providers[name] = provider  # type: ignore[assignment]
        for model_id in model_ids:
            price = prices.get(model_id)
            ctx, out = limits.get(model_id, (None, None))
            declared = (model_id in streaming or model_id in tags or model_id in limits)
            registry.register(
                ModelCapabilities(
                    model_id=model_id,
                    provider=name,
                    supports_streaming=model_id in streaming,
                    supports_tools=False,
                    supports_vision=False,
                    supports_audio=False,
                    context_window=ctx,
                    max_output_tokens=out,
                    capability_source="declared" if declared else "unknown",
                    priority=priorities.get(model_id),
                    tags=tags.get(model_id, ()),
                    price_per_million_input_usd=price["input"] if price else None,  # type: ignore[arg-type]
                    price_per_million_output_usd=price["output"] if price else None,  # type: ignore[arg-type]
                    price_source=(
                        f"{price['source']} (retrieved {price['retrieved_at']})" if price else None
                    ),
                )
            )
    return registry, providers


def provider_status(settings: Settings) -> list[dict[str, object]]:
    registry, providers = build_runtime(settings)
    configured = {model.provider for model in registry.list_models()}
    rows: list[dict[str, object]] = []
    for name in PROVIDERS:
        rows.append(
            {
                "id": name,
                "configured": name in configured,
                "adapter": ADAPTERS.get(name, "openai_compatible") if name in providers else None,
                # This list is static; live-test outcomes are records (GET
                # /ai/intelligence/providers). It never claims a live test.
                "live_tested": False,
                "health": TELEMETRY.state(name) if name in configured else "not_configured",
            }
        )
    return rows


# (provider, model) pairs to try in order, and the providers by name.
Chain = tuple[tuple[tuple[str, str], ...], dict[str, object]]


def _prepare(
    settings: Settings,
    *,
    model: str,
    messages: list[dict[str, str]],
    strategy: str,
    task: str | None,
    requires_vision: bool,
    stream: bool,
) -> tuple[object, AIRequest, object, float | None, Chain]:
    registry, providers = build_runtime(settings)
    if not registry.list_models():
        raise AppError(
            "provider_not_configured",
            "No provider model is configured. Set a provider key and choose its models "
            "(Providers screen), or set a THANOS_*_MODELS list.",
            status_code=409,
        )
    # Phase 14: credential-shaped values never leave the process in a prompt.
    clean_messages, _masked = sanitize_outbound(messages)
    chat_messages = tuple(
        ChatMessage(role=item["role"], content=item["content"])  # type: ignore[arg-type]
        for item in clean_messages
    )
    request = AIRequest(
        model=model,
        messages=chat_messages,
        stream=stream,
        task=task,
        requires_vision=requires_vision,
        route=not model.strip(),
    )
    preferences = RoutingPreferences(strategy=strategy)  # type: ignore[arg-type]
    try:
        decision = StrategyRouter().select(request, registry, preferences)
    except Exception as exc:
        raise AppError("no_eligible_model", str(exc), status_code=409) from exc
    capabilities = registry.get(decision.model)
    if capabilities is None:
        raise AppError("no_eligible_model", "router selected an unknown model", status_code=409)
    if stream and not capabilities.supports_streaming:
        raise AppError(
            "streaming_not_declared",
            "Streaming is not declared for the selected model.",
            status_code=409,
        )
    estimate = estimate_cost_usd(capabilities, estimate_messages(chat_messages), request.max_tokens)
    try:
        enforce_request_budget(estimate, settings.max_request_cost_usd)
    except BudgetExceeded as exc:
        raise AppError("budget_exceeded", str(exc), status_code=402) from exc
    provider = providers.get(decision.provider)
    if provider is None:
        raise AppError(
            "provider_not_configured",
            "selected provider is not configured",
            status_code=409,
        )
    outbound = AIRequest(
        model=decision.model,
        messages=chat_messages,
        stream=stream,
        task=task,
        requires_vision=requires_vision,
    )
    # Fallback chain: the chosen model, then (for routed requests only) other
    # candidates within budget. Providers whose circuit is open are skipped.
    chain: list[tuple[str, str]] = [(decision.provider, decision.model)]
    if request.route:
        for mid in decision.candidates[1:]:  # type: ignore[attr-defined]
            cap = registry.get(mid)
            unusable = cap is None or cap.provider not in providers
            if unusable or (stream and not cap.supports_streaming):  # type: ignore[union-attr]
                continue
            est = estimate_cost_usd(cap, estimate_messages(chat_messages), request.max_tokens)
            try:
                enforce_request_budget(est, settings.max_request_cost_usd)
            except BudgetExceeded:
                continue
            chain.append((cap.provider, mid))
    open_chain = [c for c in chain if BREAKERS.get(c[0]).allow()]
    if not open_chain:
        raise AppError(
            "provider_circuit_open",
            "every eligible provider is cooling down after repeated failures",
            status_code=503,
        )
    # A provider that rate limited us is not called again before the wait it
    # asked for: calling early only earns another 429 and a longer block.
    waits = {p: TELEMETRY.cooldown_remaining(p) for p, _m in open_chain}
    ready = [c for c in open_chain if waits[c[0]] is None]
    if not ready:
        wait = min(w for w in waits.values() if w is not None)
        raise AppError(
            "provider_rate_limited",
            f"every eligible provider asked us to wait; retry in {math.ceil(wait)}s",
            status_code=429,
            details={"retry_after_s": math.ceil(wait)},
        )
    open_chain = ready
    if open_chain[0] != chain[0]:
        provider = providers[open_chain[0][0]]
        outbound = AIRequest(
            model=open_chain[0][1],
            messages=chat_messages,
            stream=stream,
            task=task,
            requires_vision=requires_vision,
        )
    return provider, outbound, decision, estimate, (tuple(open_chain), providers)


async def complete_chat(
    settings: Settings,
    *,
    model: str,
    messages: list[dict[str, str]],
    strategy: str,
    task: str | None,
    requires_vision: bool,
    stream: bool,
) -> dict[str, object]:
    provider, outbound, decision, estimate, (chain, providers) = _prepare(
        settings,
        model=model,
        messages=messages,
        strategy=strategy,
        task=task,
        requires_vision=requires_vision,
        stream=stream,
    )
    if stream:
        raise AppError(
            "use_stream_endpoint",
            "streaming uses POST /ai/chat/stream",
            status_code=400,
        )
    async def call(name: str, model_id: str, req: AIRequest) -> object:
        prov = providers.get(name, provider)
        breaker = BREAKERS.get(name)
        started = time.perf_counter()
        try:
            out = await prov.complete(req)  # type: ignore[attr-defined]
        except ProviderCallError as exc:
            breaker.failure()
            TELEMETRY.record_failure(name, model_id, exc.kind, retry_after=exc.retry_after)
            raise
        breaker.success()
        TELEMETRY.record_success(
            name, model_id, (time.perf_counter() - started) * 1000,
            input_tokens=out.usage.input_tokens, output_tokens=out.usage.output_tokens,
        )
        return out

    result = await complete_with_fallback(outbound, chain, call, max_attempts=1)  # type: ignore[arg-type]
    if result.response is None:
        last = result.steps[-1] if result.steps else None
        kind = last.outcome if last is not None and last.outcome != "error" else "provider_error"
        if result.steps and all(step.outcome == "rate_limit" for step in result.steps):
            waits = [w for w in (TELEMETRY.cooldown_remaining(s.provider) for s in result.steps)
                     if w is not None]
            wait = math.ceil(min(waits)) if waits else int(DEFAULT_COOLDOWN_S)
            raise AppError("provider_rate_limited",
                           f"the provider rate limited the request; retry in {wait}s",
                           status_code=429, details={"retry_after_s": wait})
        raise AppError(kind, result.error or "all providers failed", status_code=502)
    response = result.response
    return {
        "provider": response.provider,
        "model": response.model,
        "content": response.content,
        "finish_reason": response.finish_reason,
        "usage": {
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
            "total_tokens": response.usage.total_tokens,
            "estimated_cost_usd": estimate,
            "cost_known": estimate is not None,
        },
        "routing": {
            "strategy": decision.strategy,  # type: ignore[attr-defined]
            "rationale": decision.rationale,  # type: ignore[attr-defined]
            "candidates": list(decision.candidates),  # type: ignore[attr-defined]
            "rejected": [
                {"model": item[0], "reason": item[1]}
                for item in decision.rejected  # type: ignore[attr-defined]
            ],
        },
    }


def _sse(event: str, payload: dict[str, object]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n".encode()


def stream_events(
    settings: Settings,
    *,
    model: str,
    messages: list[dict[str, str]],
    strategy: str,
    task: str | None,
    requires_vision: bool,
) -> AsyncIterator[bytes]:
    """Route first, then return the event iterator.

    Routing and configuration errors raise ``AppError`` here, before the
    response starts, so the client receives a JSON error with a real status
    code instead of an empty 200 stream.
    """

    provider, outbound, decision, _estimate, _chain = _prepare(
        settings,
        model=model,
        messages=messages,
        strategy=strategy,
        task=task,
        requires_vision=requires_vision,
        stream=True,
    )
    # A stream is not retried on another provider once it starts.
    return _relay(provider, outbound, decision)


async def _relay(provider: object, outbound: AIRequest, decision: object) -> AsyncIterator[bytes]:
    yield _sse(
        "routing.completed",
        {"provider": decision.provider, "model": decision.model, "strategy": decision.strategy},  # type: ignore[attr-defined]
    )
    try:
        async for chunk in provider.stream(outbound):  # type: ignore[attr-defined]
            if chunk.done:
                yield _sse("response.completed", {"model": outbound.model})
            elif chunk.delta:
                yield _sse("response.delta", {"text": chunk.delta})
    except ProviderCallError as exc:
        yield _sse("response.failed", {"code": exc.kind, "message": str(exc)})
