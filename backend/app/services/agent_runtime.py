"""Wires the agent orchestrator to the Phase 03 gateway. No fake completion."""

from __future__ import annotations

from pathlib import Path

from ai.agents.engine import AgentModelError, Limits, Orchestrator
from ai.agents.store import RunStore
from app.config.settings import Settings
from app.core.errors import AppError
from app.services.ai_gateway import complete_chat

# ProviderCallError kinds that may succeed on a later attempt.
_RETRYABLE = {"timeout", "connection", "unavailable", "rate_limit"}


class GatewayCaller:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def complete(
        self,
        *,
        agent_id: str,
        strategy: str,
        messages: list[dict[str, str]],
    ) -> dict[str, object]:
        try:
            result = await complete_chat(
                self._settings,
                model="",
                messages=messages,
                strategy=strategy,
                task=agent_id,
                requires_vision=False,
                stream=False,
            )
        except AppError as exc:
            raise AgentModelError(
                exc.code, exc.message, retryable=exc.code in _RETRYABLE
            ) from exc
        routing = result.get("routing")
        chosen = ""
        if isinstance(routing, dict):
            chosen = str(routing.get("strategy") or "")
        return {
            "content": result.get("content"),
            "model": result.get("model"),
            "provider": result.get("provider"),
            "strategy": chosen or strategy,
        }


def build_orchestrator(settings: Settings) -> Orchestrator:
    raw = settings.agent_state_path
    path = Path(raw) if raw else None
    return Orchestrator(RunStore(path), GatewayCaller(settings), Limits())
