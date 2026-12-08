"""OpenAI-compatible chat adapter.

Used for xAI, OpenRouter, OpenAI, Ollama, and vLLM when the operator sets a
base URL. This module does not invent a completion if the endpoint is absent.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator

import httpx

from ai.core.contracts import (
    AIRequest,
    AIResponse,
    ContractError,
    ProviderConfiguration,
    StreamingChunk,
    UsageMetadata,
    _validate_base_url,
)
from ai.routing.fallback import ProviderCallError

_BLOCKED_HOSTS = {"169.254.169.254", "metadata.google.internal"}


def _check_url(base_url: str) -> str:
    _validate_base_url(base_url)
    from urllib.parse import urlparse

    host = (urlparse(base_url).hostname or "").lower()
    if host in _BLOCKED_HOSTS:
        raise ContractError("base_url host is not allowed")
    return base_url.rstrip("/")


class OpenAICompatibleProvider:
    """Chat completions against an OpenAI-compatible `/chat/completions` path."""

    def __init__(
        self,
        name: str,
        *,
        base_url: str,
        api_key: str | None = None,
        api_key_env: str | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.name = name
        self.base_url = _check_url(base_url)
        self._api_key = api_key
        self._api_key_env = api_key_env
        self._client = client
        self._timeout = timeout_seconds
        if api_key_env is not None:
            ProviderConfiguration(provider=name, api_key_env=api_key_env, base_url=self.base_url)

    def __repr__(self) -> str:
        return f"OpenAICompatibleProvider(name={self.name!r}, base_url={self.base_url!r})"

    def _key(self) -> str | None:
        if self._api_key:
            return self._api_key
        if self._api_key_env:
            return os.environ.get(self._api_key_env) or None
        return None

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        key = self._key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _payload(self, request: AIRequest, *, stream: bool) -> dict[str, object]:
        messages = [
            {"role": message.role, "content": message.content} for message in request.messages
        ]
        body: dict[str, object] = {
            "model": request.model,
            "messages": messages,
            "stream": stream,
        }
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.max_tokens is not None:
            body["max_tokens"] = request.max_tokens
        return body

    async def complete(self, request: AIRequest) -> AIResponse:
        if request.stream:
            raise ContractError("use stream() for a streaming request")
        data = await self._post(self._payload(request, stream=False))
        return _parse_completion(self.name, request.model, data)

    async def stream(self, request: AIRequest) -> AsyncIterator[StreamingChunk]:
        payload = self._payload(request, stream=True)
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        owned = self._client is None
        try:
            async with client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            ) as response:
                if response.status_code >= 400:
                    raw = await response.aread()
                    raise _http_error(response.status_code, raw)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line.removeprefix("data:").strip()
                    if data == "[DONE]":
                        yield StreamingChunk(delta="", done=True)
                        return
                    try:
                        parsed = json.loads(data)
                    except json.JSONDecodeError as exc:
                        raise ProviderCallError(
                            "malformed stream event",
                            retryable=False,
                            kind="invalid_response",
                        ) from exc
                    delta = _delta_text(parsed)
                    if delta:
                        yield StreamingChunk(delta=delta, done=False)
                yield StreamingChunk(delta="", done=True)
        except httpx.TimeoutException as exc:
            raise ProviderCallError("provider timed out", retryable=True, kind="timeout") from exc
        except httpx.TransportError as exc:
            raise ProviderCallError(
                "provider unreachable", retryable=True, kind="connection"
            ) from exc
        finally:
            if owned:
                await client.aclose()

    async def _post(self, payload: dict[str, object]) -> dict[str, object]:
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        owned = self._client is None
        try:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
        except httpx.TimeoutException as exc:
            raise ProviderCallError("provider timed out", retryable=True, kind="timeout") from exc
        except httpx.TransportError as exc:
            raise ProviderCallError(
                "provider unreachable", retryable=True, kind="connection"
            ) from exc
        finally:
            if owned:
                await client.aclose()
        if response.status_code >= 400:
            raise _http_error(response.status_code, response.content)
        try:
            parsed = response.json()
        except json.JSONDecodeError as exc:
            raise ProviderCallError(
                "malformed provider response",
                retryable=False,
                kind="invalid_response",
            ) from exc
        if not isinstance(parsed, dict):
            raise ProviderCallError(
                "provider response was not an object",
                retryable=False,
                kind="invalid_response",
            )
        return parsed


def _http_error(status: int, body: bytes) -> ProviderCallError:
    if status in {401, 403}:
        return ProviderCallError(
            "provider rejected the credentials", retryable=False, kind="authentication"
        )
    if status == 404:
        return ProviderCallError(
            "model or endpoint was not found", retryable=False, kind="capability"
        )
    if status == 429:
        return ProviderCallError(
            "provider rate limited the request", retryable=True, kind="rate_limit"
        )
    if status >= 500:
        return ProviderCallError(f"provider returned {status}", retryable=True, kind="unavailable")
    return ProviderCallError(
        f"provider returned {status}", retryable=False, kind="invalid_response"
    )


def _parse_completion(provider: str, requested_model: str, data: dict[str, object]) -> AIResponse:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ProviderCallError(
            "provider response had no choices", retryable=False, kind="invalid_response"
        )
    message = choices[0].get("message")
    content = ""
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        content = message["content"]
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    model = data.get("model") if isinstance(data.get("model"), str) else requested_model
    finish = choices[0].get("finish_reason")
    return AIResponse(
        model=model,
        provider=provider,
        content=content,
        finish_reason=finish if isinstance(finish, str) else None,
        usage=UsageMetadata(
            input_tokens=_optional_int(usage.get("prompt_tokens")),
            output_tokens=_optional_int(usage.get("completion_tokens")),
            total_tokens=_optional_int(usage.get("total_tokens")),
        ),
    )


def _delta_text(payload: dict[str, object]) -> str:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    delta = choices[0].get("delta")
    if isinstance(delta, dict) and isinstance(delta.get("content"), str):
        return delta["content"]
    return ""


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0:
        return None
    return value
