"""Request budget checks. Unknown prices are never invented."""

from __future__ import annotations

from ai.core.contracts import ContractError, ModelCapabilities


class BudgetExceeded(ContractError):
    """Raised before a request is sent when a known estimate exceeds the limit."""


def estimate_cost_usd(
    capabilities: ModelCapabilities,
    input_tokens: int | None,
    output_tokens: int | None,
) -> float | None:
    """Return a cost only when both a token count and a sourced price exist."""

    if capabilities.price_source is None:
        return None
    total = 0.0
    known = False
    if input_tokens is not None and capabilities.price_per_million_input_usd is not None:
        total += input_tokens * capabilities.price_per_million_input_usd / 1_000_000
        known = True
    if output_tokens is not None and capabilities.price_per_million_output_usd is not None:
        total += output_tokens * capabilities.price_per_million_output_usd / 1_000_000
        known = True
    if not known:
        return None
    return total


def enforce_request_budget(estimate_usd: float | None, limit_usd: float | None) -> None:
    """Block only when the estimate is known and above the configured limit.

    A missing price is not treated as zero and is not treated as a violation.
    Callers must label that cost as unknown.
    """

    if limit_usd is None or estimate_usd is None:
        return
    if limit_usd < 0:
        raise ContractError("budget limit cannot be negative")
    if estimate_usd > limit_usd:
        raise BudgetExceeded(
            f"estimated cost {estimate_usd:.6f} USD exceeds limit {limit_usd:.6f} USD"
        )
