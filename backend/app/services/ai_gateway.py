"""Build the AI core from settings. No model is registered without an operator list."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from ai.core.budget import BudgetExceeded, enforce_request_budget, estimate_cost_usd
from ai.core.context import estimate_messages
from ai.core.contracts import AIRequest, ChatMessage, ModelCapabilities
from ai.core.registry import InMemoryModelRegistry
from ai.providers.openai_compatible import OpenAICompatibleProvider
from ai.routing.engine import RoutingPreferences, StrategyRouter
from ai.routing.fallback import ProviderCallError, complete_with_fallback
from app.config.settings import Settings
from app.core.errors import AppError
from app.security.provider_guard import BREAKERS, sanitize_outbound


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


def _secret(value: object) -> str | None:
    if value is None:
        return None
    getter = getattr(value, "get_secret_value", None)
    if callable(getter):
        text = str(getter())
        return text or None
    text = str(value).strip()
    return text or None


def build_runtime(
    settings: Settings,
) -> tuple[InMemoryModelRegistry, dict[str, OpenAICompatibleProvider]]:
    streaming = set(_ids(settings.declared_streaming_models))
    tags = _tags(settings.declared_model_tags)
    registry = InMemoryModelRegistry()
    providers: dict[str, OpenAICompatibleProvider] = {}
    specs = (
        ("xai", settings.xai_base_url, _secret(settings.xai_api_key), settings.xai_models, True),
        (
            "openrouter",
            settings.openrouter_base_url,
            _secret(settings.openrouter_api_key),
            settings.openrouter_models,
            True,
        ),
        (
            "openai",
            settings.openai_base_url,
            _secret(settings.openai_api_key),
            settings.openai_models,
            True,
        ),
        ("ollama", settings.ollama_base_url, None, settings.ollama_models, False),
        (
            "vllm",
            settings.vllm_base_url,
            _secret(settings.vllm_api_key),
            settings.vllm_models,
            False,
        ),
    )
    for name, base_url, api_key, models, key_required in specs:
        model_ids = _ids(models)
        if not base_url or not model_ids:
            continue
        if key_required and not api_key:
            continue
        provider = OpenAICompatibleProvider(name, base_url=base_url, api_key=api_key)
        providers[name] = provider
        for model_id in model_ids:
            registry.register(
                ModelCapabilities(
                    model_id=model_id,
                    provider=name,
                    supports_streaming=model_id in streaming,
                    supports_tools=False,
                    supports_vision=False,
                    supports_audio=False,
                    capability_source=(
                        "declared" if model_id in streaming or model_id in tags else "unknown"
                    ),
                    tags=tags.get(model_id, ()),
                )
            )
    return registry, providers


def provider_status(settings: Settings) -> list[dict[str, object]]:
    registry, providers = build_runtime(settings)
    configured = {model.provider for model in registry.list_models()}
    rows: list[dict[str, object]] = []
    for name in ("xai", "openrouter", "openai", "ollama", "vllm"):
        rows.append(
            {
                "id": name,
                "configured": name in configured,
                "adapter": "openai_compatible" if name in providers else None,
                "live_tested": False,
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
            "No provider model is configured. Set a THANOS_*_MODELS list and its credential.",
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
        try:
            out = await prov.complete(req)  # type: ignore[attr-defined]
        except ProviderCallError:
            breaker.failure()
            raise
        breaker.success()
        return out

    result = await complete_with_fallback(outbound, chain, call, max_attempts=1)  # type: ignore[arg-type]
    if result.response is None:
        last = result.steps[-1] if result.steps else None
        kind = last.outcome if last is not None and last.outcome != "error" else "provider_error"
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
