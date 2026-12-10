"""Native Anthropic Messages API adapter (raw HTTP; no SDK dependency).

The repository forbids provider SDKs as dependencies (AGENTS.md), so this
adapter speaks the documented wire format with httpx, like the
OpenAI-compatible adapter: ``POST /v1/messages`` with ``x-api-key`` and
``anthropic-version`` headers, server-sent events for streaming, and
``GET /v1/models`` for discovery. System messages become the top-level
``system`` field. ``temperature`` is not sent: the pinned API version
rejects sampling parameters on Messages requests.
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
)
from ai.providers.openai_compatible import _check_url, _get_json, _http_error, _optional_int
from ai.routing.fallback import ProviderCallError

API_VERSION = "2026-10-21"
DEFAULT_MAX_TOKENS = 4096


class AnthropicProvider:
    def __init__(
        self,
        name: str = "anthropic",
        *,
        base_url: str = "https://api.anthropic.com",
        api_key: str | None = None,
        api_key_env: str | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 120.0,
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
        return f"AnthropicProvider(name={self.name!r}, base_url={self.base_url!r})"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "anthropic-version": API_VERSION}
        key = self._api_key or (os.environ.get(self._api_key_env) if self._api_key_env else None)
        if key:
            headers["x-api-key"] = key
        return headers

    def _payload(self, request: AIRequest, *, stream: bool) -> dict[str, object]:
        system = "\n\n".join(m.content for m in request.messages if m.role == "system")
        messages = [
            {"role": m.role, "content": m.content}
            for m in request.messages
            if m.role in ("user", "assistant")
        ]
        if not messages:
            raise ContractError("a Messages request needs at least one user message")
        body: dict[str, object] = {
            "model": request.model,
            "max_tokens": request.max_tokens or DEFAULT_MAX_TOKENS,
            "messages": messages,
        }
        if system:
            body["system"] = system
        if stream:
            body["stream"] = True
        return body

    async def complete(self, request: AIRequest) -> AIResponse:
        if request.stream:
            raise ContractError("use stream() for a streaming request")
        payload = self._payload(request, stream=False)
        owned = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        try:
            response = await client.post(
                f"{self.base_url}/v1/messages", headers=self._headers(), json=payload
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
            raise _anthropic_error(response.status_code, response.content, response.headers)
        try:
            data = response.json()
        except json.JSONDecodeError as exc:
            raise ProviderCallError(
                "malformed provider response", retryable=False, kind="invalid_response"
            ) from exc
        return parse_message(self.name, request.model, data)

    async def stream(self, request: AIRequest) -> AsyncIterator[StreamingChunk]:
        payload = self._payload(request, stream=True)
        owned = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        try:
            async with client.stream(
                "POST", f"{self.base_url}/v1/messages", headers=self._headers(), json=payload
            ) as response:
                if response.status_code >= 400:
                    raw = await response.aread()
                    raise _anthropic_error(response.status_code, raw, response.headers)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line.removeprefix("data:").strip())
                    except json.JSONDecodeError as exc:
                        raise ProviderCallError(
                            "malformed stream event", retryable=False, kind="invalid_response"
                        ) from exc
                    kind = event.get("type") if isinstance(event, dict) else None
                    if kind == "content_block_delta":
                        delta = event.get("delta")
                        if isinstance(delta, dict) and delta.get("type") == "text_delta":
                            text = delta.get("text")
                            if isinstance(text, str) and text:
                                yield StreamingChunk(delta=text, done=False)
                    elif kind == "error":
                        raise ProviderCallError(
                            "provider reported an error mid-stream",
                            retryable=True,
                            kind="unavailable",
                        )
                    elif kind == "message_stop":
                        yield StreamingChunk(delta="", done=True)
                        return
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

    async def list_models(self) -> list[dict[str, object]]:
        data = await _get_json(
            self._client, f"{self.base_url}/v1/models?limit=100", self._headers(), self._timeout
        )
        rows = data.get("data") if isinstance(data.get("data"), list) else []
        out: list[dict[str, object]] = []
        for row in rows:  # type: ignore[union-attr]
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                continue
            out.append(
                {
                    "model_id": row["id"],
                    "context_window": _optional_int(row.get("max_input_tokens")) or None,
                    "max_output_tokens": _optional_int(row.get("max_tokens")) or None,
                }
            )
        return out


def _anthropic_error(status: int, body: bytes, headers: object) -> ProviderCallError:
    if status == 529:
        return ProviderCallError("provider is overloaded", retryable=True, kind="unavailable")
    return _http_error(status, body, headers)


def parse_message(provider: str, requested_model: str, data: object) -> AIResponse:
    if not isinstance(data, dict):
        raise ProviderCallError(
            "provider response was not an object", retryable=False, kind="invalid_response"
        )
    blocks = data.get("content")
    if not isinstance(blocks, list):
        raise ProviderCallError(
            "provider response had no content", retryable=False, kind="invalid_response"
        )
    text = "".join(
        b["text"]
        for b in blocks
        if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
    )
    stop = data.get("stop_reason")
    if stop == "refusal":
        # A refusal is reported as such, never as an empty answer.
        raise ProviderCallError("the model declined the request", retryable=False, kind="refusal")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    inp = _optional_int(usage.get("input_tokens"))  # type: ignore[union-attr]
    out = _optional_int(usage.get("output_tokens"))  # type: ignore[union-attr]
    model = data.get("model") if isinstance(data.get("model"), str) else requested_model
    return AIResponse(
        model=model,  # type: ignore[arg-type]
        provider=provider,
        content=text,
        finish_reason=stop if isinstance(stop, str) else None,
        usage=UsageMetadata(
            input_tokens=inp,
            output_tokens=out,
            total_tokens=(inp + out) if inp is not None and out is not None else None,
        ),
    )
