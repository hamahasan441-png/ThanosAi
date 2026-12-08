from __future__ import annotations

from ai.core.contracts import ContractError, ModelCapabilities


class DuplicateModelError(ContractError):
    """Raised when a model id is registered twice."""


class InMemoryModelRegistry:
    """Process-local registry. It does not contact a provider to discover models."""

    def __init__(self) -> None:
        self._models: dict[str, ModelCapabilities] = {}

    def register(self, capabilities: ModelCapabilities) -> None:
        if capabilities.model_id in self._models:
            raise DuplicateModelError(capabilities.model_id)
        self._models[capabilities.model_id] = capabilities

    def get(self, model_id: str) -> ModelCapabilities | None:
        return self._models.get(model_id)

    def list_models(self) -> tuple[ModelCapabilities, ...]:
        return tuple(self._models[key] for key in sorted(self._models))
