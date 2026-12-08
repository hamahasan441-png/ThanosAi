from __future__ import annotations

from ai.core.contracts import (
    AIRequest,
    ContractError,
    ModelCapabilities,
    ModelRegistry,
)


class ModelNotRegistered(ContractError):
    """Raised when a request names a model the registry does not know."""


class CapabilityModelRouter:
    """Resolve a requested model id against the registry.

    This is not a provider fallback chain. Fallback, cost, and rate limits are
    later components and are intentionally absent.
    """

    def select(self, request: AIRequest, registry: ModelRegistry) -> ModelCapabilities:
        capabilities = registry.get(request.model)
        if capabilities is None:
            raise ModelNotRegistered(request.model)
        if request.stream and not capabilities.supports_streaming:
            raise ContractError(f"{request.model} does not support streaming")
        return capabilities
