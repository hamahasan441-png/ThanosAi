import pytest

from ai.core.contracts import (
    AIProvider,
    AIRequest,
    AIResponse,
    ChatMessage,
    ContractError,
    ModelCapabilities,
    ProviderConfiguration,
    StreamingChunk,
    UsageMetadata,
)
from ai.core.registry import DuplicateModelError, InMemoryModelRegistry
from ai.providers import IMPLEMENTED_PROVIDERS
from ai.routing import CapabilityModelRouter, ModelNotRegistered


def _message() -> ChatMessage:
    return ChatMessage(role="user", content="hello")


def _capabilities(**overrides: object) -> ModelCapabilities:
    data: dict[str, object] = {
        "model_id": "example-model",
        "provider": "example",
        "supports_streaming": False,
        "supports_tools": False,
        "supports_vision": False,
        "supports_audio": False,
    }
    data.update(overrides)
    return ModelCapabilities(**data)  # type: ignore[arg-type]


def test_request_requires_model_and_messages() -> None:
    with pytest.raises(ContractError):
        AIRequest(model=" ", messages=(_message(),))
    with pytest.raises(ContractError):
        AIRequest(model="example-model", messages=())


def test_usage_rejects_negative_tokens() -> None:
    with pytest.raises(ContractError):
        UsageMetadata(input_tokens=-1)


def test_provider_configuration_stores_env_name_not_secret() -> None:
    config = ProviderConfiguration(provider="example", api_key_env="THANOS_EXAMPLE_API_KEY")
    assert config.api_key_env == "THANOS_EXAMPLE_API_KEY"
    with pytest.raises(ContractError):
        ProviderConfiguration(provider="example", api_key_env="sk-" + ("a" * 24))
    with pytest.raises(ContractError):
        ProviderConfiguration(
            provider="example",
            base_url="http://user:password@example.com",
        )
    with pytest.raises(ContractError):
        ProviderConfiguration(provider="example", base_url="http://example.com")


def test_registry_and_router_do_not_invent_models() -> None:
    registry = InMemoryModelRegistry()
    router = CapabilityModelRouter()
    request = AIRequest(model="missing", messages=(_message(),))
    with pytest.raises(ModelNotRegistered):
        router.select(request, registry)

    registry.register(_capabilities())
    with pytest.raises(DuplicateModelError):
        registry.register(_capabilities())
    selected = router.select(
        AIRequest(model="example-model", messages=(_message(),)),
        registry,
    )
    assert selected.provider == "example"


def test_router_rejects_unsupported_streaming() -> None:
    registry = InMemoryModelRegistry()
    registry.register(_capabilities(supports_streaming=False))
    request = AIRequest(model="example-model", messages=(_message(),), stream=True)
    with pytest.raises(ContractError, match="does not support streaming"):
        CapabilityModelRouter().select(request, registry)


def test_provider_protocol_is_explicit() -> None:
    class EchoProvider:
        name = "echo"

        async def complete(self, request: AIRequest) -> AIResponse:
            return AIResponse(
                model=request.model,
                provider=self.name,
                content="not-used",
                finish_reason="stop",
            )

        async def stream(self, request: AIRequest):
            yield StreamingChunk(delta="", done=True)

    assert isinstance(EchoProvider(), AIProvider)
    assert IMPLEMENTED_PROVIDERS == ("openai_compatible",)
