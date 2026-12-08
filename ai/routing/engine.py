"""Strategy router. It only chooses models that are already registered."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ai.core.contracts import AIRequest, ContractError, ModelCapabilities, ModelRegistry

StrategyName = Literal[
    "quality",
    "cost",
    "speed",
    "balanced",
    "reasoning",
    "coding",
    "research",
    "multimodal",
    "user",
    "automatic",
]


class NoEligibleModel(ContractError):
    """Raised when no registered model meets the request."""


@dataclass(frozen=True)
class RoutingPreferences:
    strategy: StrategyName = "automatic"
    preferred_model: str | None = None
    excluded_providers: frozenset[str] = frozenset()


@dataclass(frozen=True)
class RoutingDecision:
    provider: str
    model: str
    strategy: str
    rationale: str
    candidates: tuple[str, ...]
    rejected: tuple[tuple[str, str], ...]
    estimated_cost_usd: float | None


def classify_strategy(request: AIRequest) -> StrategyName:
    if request.requires_vision:
        return "multimodal"
    task = (request.task or "").lower()
    if task in {"reasoning", "coding", "research"}:
        return task  # type: ignore[return-value]
    return "balanced"


class StrategyRouter:
    """Select a registered model. This does not call a provider."""

    def select(
        self,
        request: AIRequest,
        registry: ModelRegistry,
        preferences: RoutingPreferences | None = None,
        *,
        latency_ms: dict[str, float] | None = None,
    ) -> RoutingDecision:
        prefs = preferences or RoutingPreferences()
        strategy: StrategyName = (
            classify_strategy(request) if prefs.strategy == "automatic" else prefs.strategy
        )
        rejected: list[tuple[str, str]] = []
        eligible: list[ModelCapabilities] = []
        for model in registry.list_models():
            reason = _reject_reason(model, request, prefs, strategy)
            if reason is None:
                eligible.append(model)
            else:
                rejected.append((model.model_id, reason))
        if not eligible:
            raise NoEligibleModel("no registered model satisfies the request")
        chosen = _choose(strategy, eligible, prefs, latency_ms or {})
        others = tuple(model.model_id for model in eligible if model.model_id != chosen.model_id)
        return RoutingDecision(
            provider=chosen.provider,
            model=chosen.model_id,
            strategy=strategy,
            rationale=_rationale(strategy, chosen),
            candidates=(chosen.model_id, *others),
            rejected=tuple(rejected),
            estimated_cost_usd=None,
        )


def _reject_reason(
    model: ModelCapabilities,
    request: AIRequest,
    prefs: RoutingPreferences,
    strategy: StrategyName,
) -> str | None:
    if model.provider in prefs.excluded_providers:
        return "provider excluded"
    if request.stream and not model.supports_streaming:
        return "streaming not supported"
    if request.requires_vision and not model.supports_vision:
        return "vision not supported"
    if strategy == "multimodal" and not model.supports_vision:
        return "vision not supported"
    if strategy == "reasoning" and "reasoning" not in model.tags:
        return "reasoning tag not declared"
    if strategy == "coding" and "coding" not in model.tags:
        return "coding tag not declared"
    if strategy == "research" and "research" not in model.tags and (
        model.context_window is None or model.context_window < 32_000
    ):
        return "no research tag or known long context"
    if request.model.strip() and not request.route and model.model_id != request.model:
        return "not the requested model"
    if request.model.strip() and request.route and strategy == "user":
        if prefs.preferred_model and model.model_id != prefs.preferred_model:
            return "not the preferred model"
    return None


def _choose(
    strategy: StrategyName,
    eligible: list[ModelCapabilities],
    prefs: RoutingPreferences,
    latency_ms: dict[str, float],
) -> ModelCapabilities:
    if strategy == "user" and prefs.preferred_model:
        for model in eligible:
            if model.model_id == prefs.preferred_model:
                return model
    if strategy == "cost":
        priced = [model for model in eligible if model.price_per_million_output_usd is not None]
        if priced:
            return min(
                priced,
                key=lambda model: (model.price_per_million_output_usd, model.model_id),
            )
    if strategy == "speed":
        observed = [model for model in eligible if model.model_id in latency_ms]
        if observed:
            return min(observed, key=lambda model: (latency_ms[model.model_id], model.model_id))
    if strategy == "quality":
        ranked = [model for model in eligible if model.priority is not None]
        if ranked:
            return max(ranked, key=lambda model: (model.priority or 0, model.model_id))
    return sorted(eligible, key=lambda model: model.model_id)[0]


def _rationale(strategy: str, chosen: ModelCapabilities) -> str:
    if strategy == "cost" and chosen.price_per_million_output_usd is None:
        return "no sourced price was available; selected the stable model id"
    if strategy == "speed":
        return "selected from observed latency when present, otherwise the stable model id"
    if strategy == "quality" and chosen.priority is None:
        return "no explicit quality priority was set; selected the stable model id"
    if chosen.capability_source == "unknown":
        return f"{strategy} selected a model whose capabilities are unknown"
    return f"{strategy} selected {chosen.model_id}"
