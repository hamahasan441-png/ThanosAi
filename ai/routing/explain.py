"""Explained routing: every registered model, why it is or is not eligible,
what was selected, why, its cost estimate (or ``unknown``) and the fallback
sequence that would be tried.

It reuses the strategy router's capability rules (``engine._reject_reason``)
and its choice (``engine._choose``) and adds the operational rules the
router does not know: provider not configured, known context window too
small, circuit open, rate-limit cooldown, known cost over budget. No quality
score is invented: "quality" uses only an operator-declared priority.

A user-pinned model is never silently replaced: its fallback sequence is the
pinned model alone, and if it is not eligible the explanation says so.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from ai.core.budget import estimate_cost_usd
from ai.core.contracts import AIRequest, ModelCapabilities, ModelRegistry
from ai.routing.engine import RoutingPreferences, _choose, _reject_reason, classify_strategy
from ai.routing.telemetry import Telemetry

# The directive's names for the strategies the router already implements.
STRATEGY_ALIASES = {
    "best_quality": "quality",
    "lowest_cost": "cost",
    "lowest_latency": "speed",
    "user_selected": "user",
}
STRATEGIES = (
    "best_quality", "lowest_cost", "lowest_latency", "balanced", "reasoning", "research",
    "coding", "user_selected", "automatic", "quality", "cost", "speed", "user", "multimodal",
)


def canonical_strategy(name: str) -> str:
    if name not in STRATEGIES:
        raise ValueError(f"unknown routing strategy {name!r}; use one of {list(STRATEGIES)}")
    return STRATEGY_ALIASES.get(name, name)


@dataclass(frozen=True)
class RouteCandidate:
    provider: str
    model: str
    eligible: bool
    reasons: tuple[str, ...]
    capability_source: str
    estimated_cost_usd: float | None
    cost: str  # "known" | "unknown"
    observed_latency_ms: float | None
    health: str


@dataclass(frozen=True)
class RouteExplanation:
    strategy: str
    requested_model: str | None
    pinned: bool
    selected: tuple[str, str] | None
    rationale: str
    candidates: tuple[RouteCandidate, ...]
    fallback: tuple[tuple[str, str], ...]
    estimated_prompt_tokens: int
    estimated_cost_usd: float | None
    notes: tuple[str, ...] = field(default=())

    def as_dict(self) -> dict[str, object]:
        d = asdict(self)
        d["selected"] = (
            {"provider": self.selected[0], "model": self.selected[1]} if self.selected else None
        )
        d["fallback"] = [{"provider": p, "model": m} for p, m in self.fallback]
        d["cost"] = "known" if self.estimated_cost_usd is not None else "unknown"
        return d


def explain_route(
    request: AIRequest,
    registry: ModelRegistry,
    preferences: RoutingPreferences | None = None,
    *,
    prompt_tokens: int,
    configured_providers: set[str],
    telemetry: Telemetry | None = None,
    circuit_open: Callable[[str], bool] = lambda provider: False,
    max_cost_usd: float | None = None,
) -> RouteExplanation:
    prefs = preferences or RoutingPreferences()
    strategy = canonical_strategy(prefs.strategy)
    if strategy == "automatic":
        strategy = classify_strategy(request)
    prefs = RoutingPreferences(
        strategy=strategy,  # type: ignore[arg-type]
        preferred_model=prefs.preferred_model,
        excluded_providers=prefs.excluded_providers,
    )
    pinned = bool(request.model.strip()) and not request.route
    latency = telemetry.latencies() if telemetry else {}
    out_tokens = request.max_tokens
    rows: list[RouteCandidate] = []
    eligible: list[ModelCapabilities] = []
    costs: dict[str, float | None] = {}
    for model in registry.list_models():
        reasons: list[str] = []
        base = _reject_reason(model, request, prefs, strategy)  # type: ignore[arg-type]
        if base:
            reasons.append(base)
        if model.provider not in configured_providers:
            reasons.append("provider not configured")
        need = prompt_tokens + (out_tokens or 0)
        if model.context_window is not None and need > model.context_window:
            reasons.append(f"estimated {need} tokens exceed the known context window")
        if (
            out_tokens is not None
            and model.max_output_tokens is not None
            and out_tokens > model.max_output_tokens
        ):
            reasons.append("requested output exceeds the known output limit")
        if circuit_open(model.provider):
            reasons.append("circuit open after repeated failures")
        wait = telemetry.cooldown_remaining(model.provider) if telemetry else None
        if wait is not None:
            reasons.append(f"rate-limit cooldown for {wait:.0f}s more")
        cost = estimate_cost_usd(model, prompt_tokens, out_tokens)
        costs[model.model_id] = cost
        if cost is not None and max_cost_usd is not None and cost > max_cost_usd:
            reasons.append(f"known estimate {cost:.6f} USD exceeds the budget")
        ok = not reasons
        if ok:
            eligible.append(model)
        rows.append(
            RouteCandidate(
                provider=model.provider,
                model=model.model_id,
                eligible=ok,
                reasons=tuple(reasons) or ("eligible",),
                capability_source=model.capability_source,
                estimated_cost_usd=cost,
                cost="known" if cost is not None else "unknown",
                observed_latency_ms=latency.get(model.model_id),
                health=telemetry.state(model.provider, model.model_id) if telemetry else "unknown",
            )
        )
    notes: list[str] = []
    if pinned:
        notes.append("user-pinned model: no automatic fallback to another model")
    if not eligible:
        return RouteExplanation(
            strategy=strategy,
            requested_model=request.model or None,
            pinned=pinned,
            selected=None,
            rationale="no registered model is eligible; nothing will be called",
            candidates=tuple(rows),
            fallback=(),
            estimated_prompt_tokens=prompt_tokens,
            estimated_cost_usd=None,
            notes=tuple(notes),
        )
    chosen = _choose(strategy, eligible, prefs, latency)  # type: ignore[arg-type]
    if pinned:
        fallback: tuple[tuple[str, str], ...] = ((chosen.provider, chosen.model_id),)
    else:
        rest = [m for m in eligible if m.model_id != chosen.model_id]
        if strategy == "cost":
            rest.sort(key=lambda m: (costs[m.model_id] is None, costs[m.model_id] or 0, m.model_id))
        elif strategy == "speed":
            rest.sort(key=lambda m: (m.model_id not in latency, latency.get(m.model_id, 0),
                                     m.model_id))
        else:
            rest.sort(key=lambda m: m.model_id)
        fallback = ((chosen.provider, chosen.model_id), *((m.provider, m.model_id) for m in rest))
    rationale = _rationale(strategy, chosen, costs[chosen.model_id], latency)
    if any(costs[m.model_id] is None for m in eligible):
        notes.append("at least one eligible model has no sourced price; its cost is unknown")
    return RouteExplanation(
        strategy=strategy,
        requested_model=request.model or None,
        pinned=pinned,
        selected=(chosen.provider, chosen.model_id),
        rationale=rationale,
        candidates=tuple(rows),
        fallback=fallback,
        estimated_prompt_tokens=prompt_tokens,
        estimated_cost_usd=costs[chosen.model_id],
        notes=tuple(notes),
    )


def _rationale(
    strategy: str, chosen: ModelCapabilities, cost: float | None, latency: dict[str, float]
) -> str:
    if strategy == "cost":
        if cost is None:
            return "no eligible model has a sourced price; selected the stable model id"
        return f"lowest known estimated cost ({cost:.6f} USD) among priced eligible models"
    if strategy == "speed":
        if chosen.model_id in latency:
            return f"lowest observed latency ({latency[chosen.model_id]:.0f} ms) in this process"
        return "no latency has been observed yet; selected the stable model id"
    if strategy == "quality":
        if chosen.priority is None:
            return "no operator-declared quality priority exists; selected the stable model id"
        return f"highest operator-declared priority ({chosen.priority}); not a measured score"
    if strategy in ("reasoning", "coding", "research"):
        return f"the operator declared the {strategy} tag (or a known long context) for this model"
    if strategy == "user":
        return "the user selected this model"
    return "balanced: first eligible model by stable id (no quality or cost evidence is invented)"
