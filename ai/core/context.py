"""Context fitting. Token counts from this module are estimates, not provider usage."""

from __future__ import annotations

from ai.core.contracts import ChatMessage, ContractError


class ContextOverflow(ContractError):
    """Raised when protected system messages alone exceed the input budget."""


def estimate_tokens(text: str) -> int:
    """Rough estimate. Not a provider tokenizer."""

    return max(1, (len(text) + 3) // 4)


def estimate_messages(messages: tuple[ChatMessage, ...] | list[ChatMessage]) -> int:
    return sum(estimate_tokens(message.content) + 4 for message in messages)


def fit_messages(
    messages: tuple[ChatMessage, ...],
    max_input_tokens: int,
) -> tuple[tuple[ChatMessage, ...], bool]:
    """Drop oldest non-system messages until the estimate fits.

    System messages are never discarded. If they alone exceed the budget, raise.
    """

    if max_input_tokens <= 0:
        raise ContractError("max_input_tokens must be positive")
    system = tuple(message for message in messages if message.role == "system")
    rest = [message for message in messages if message.role != "system"]
    if estimate_messages(system) > max_input_tokens:
        raise ContextOverflow("system messages exceed the input budget")
    truncated = False
    while rest and estimate_messages((*system, *rest)) > max_input_tokens:
        rest.pop(0)
        truncated = True
    return (*system, *rest), truncated
