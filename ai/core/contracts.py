from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable
from urllib.parse import urlparse

_ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,79}")
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class ContractError(ValueError):
    """Raised when a caller breaks an AI contract."""


@dataclass(frozen=True)
class UsageMetadata:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None

    def __post_init__(self) -> None:
        for name in ("input_tokens", "output_tokens", "total_tokens"):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ContractError(f"{name} cannot be negative")
        if self.estimated_cost_usd is not None and self.estimated_cost_usd < 0:
            raise ContractError("estimated_cost_usd cannot be negative")


CapabilitySource = Literal["verified", "declared", "unknown"]


@dataclass(frozen=True)
class ModelCapabilities:
    model_id: str
    provider: str
    supports_streaming: bool
    supports_tools: bool
    supports_vision: bool
    supports_audio: bool
    context_window: int | None = None
    max_output_tokens: int | None = None
    capability_source: CapabilitySource = "declared"
    priority: int | None = None
    tags: tuple[str, ...] = ()
    price_per_million_input_usd: float | None = None
    price_per_million_output_usd: float | None = None
    price_source: str | None = None

    def __post_init__(self) -> None:
        if not self.model_id.strip() or any(char.isspace() for char in self.model_id):
            raise ContractError("model_id must be a non-empty token")
        if not self.provider.strip():
            raise ContractError("provider is required")
        if self.context_window is not None and self.context_window <= 0:
            raise ContractError("context_window must be positive")
        if self.max_output_tokens is not None and self.max_output_tokens <= 0:
            raise ContractError("max_output_tokens must be positive")
        if self.capability_source not in {"verified", "declared", "unknown"}:
            raise ContractError("capability_source is invalid")
        prices = (self.price_per_million_input_usd, self.price_per_million_output_usd)
        if any(price is not None and price < 0 for price in prices):
            raise ContractError("price cannot be negative")
        if any(price is not None for price in prices) and not self.price_source:
            raise ContractError("price_source is required when a price is set")


@dataclass(frozen=True)
class ProviderConfiguration:
    """Non-secret provider settings.

    ``api_key_env`` is the name of an environment variable. The secret value
    must never be stored on this object.
    """

    provider: str
    api_key_env: str | None = None
    base_url: str | None = None
    timeout_seconds: float = 60.0

    def __post_init__(self) -> None:
        if not self.provider.strip():
            raise ContractError("provider is required")
        if self.timeout_seconds <= 0:
            raise ContractError("timeout_seconds must be positive")
        if self.api_key_env is not None and not _ENV_NAME.fullmatch(self.api_key_env):
            raise ContractError(
                "api_key_env must be an uppercase environment variable name, not a secret"
            )
        if self.base_url is not None:
            _validate_base_url(self.base_url)


def _validate_base_url(base_url: str) -> None:
    parsed = urlparse(base_url)
    host = parsed.hostname or ""
    if parsed.username or parsed.password:
        raise ContractError("base_url must not contain credentials")
    local = host in _LOCAL_HOSTS
    if parsed.scheme == "https":
        return
    if parsed.scheme == "http" and local:
        return
    raise ContractError("base_url must be https, or http only for localhost")


ChatRole = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class ChatMessage:
    role: ChatRole
    content: str

    def __post_init__(self) -> None:
        if self.content == "":
            raise ContractError("message content cannot be empty")


@dataclass(frozen=True)
class AIRequest:
    model: str
    messages: tuple[ChatMessage, ...]
    temperature: float | None = None
    max_tokens: int | None = None
    stream: bool = False
    task: str | None = None
    requires_vision: bool = False
    request_id: str | None = None
    route: bool = False

    def __post_init__(self) -> None:
        if not self.model.strip() and not self.route:
            raise ContractError("model is required")
        if not self.messages:
            raise ContractError("at least one message is required")
        if self.temperature is not None and not 0 <= self.temperature <= 2:
            raise ContractError("temperature must be between 0 and 2")
        if self.max_tokens is not None and self.max_tokens <= 0:
            raise ContractError("max_tokens must be positive")


@dataclass(frozen=True)
class AIResponse:
    model: str
    provider: str
    content: str
    finish_reason: str | None
    usage: UsageMetadata = field(default_factory=UsageMetadata)


@dataclass(frozen=True)
class StreamingChunk:
    delta: str
    done: bool = False


@runtime_checkable
class AIProvider(Protocol):
    """A model provider. No adapter in this repository implements it yet."""

    name: str

    async def complete(self, request: AIRequest) -> AIResponse:
        """Return one normalized completion."""

    def stream(self, request: AIRequest) -> AsyncIterator[StreamingChunk]:
        """Yield normalized chunks."""


@runtime_checkable
class ModelRegistry(Protocol):
    def register(self, capabilities: ModelCapabilities) -> None:
        """Store capabilities for one model id."""

    def get(self, model_id: str) -> ModelCapabilities | None:
        """Return capabilities, or None when the model is unknown."""

    def list_models(self) -> tuple[ModelCapabilities, ...]:
        """Return registered models in stable order."""


@runtime_checkable
class ModelRouter(Protocol):
    def select(self, request: AIRequest, registry: ModelRegistry) -> ModelCapabilities:
        """Choose registered model metadata. Must not call a provider."""
