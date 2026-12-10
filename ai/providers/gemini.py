"""Native Google Gemini adapter (raw HTTP; no SDK dependency).

``POST {base}/v1beta/models/{model}:generateContent`` with the key in the
``x-goog-api-key`` header (never in the URL, so it cannot reach an access
log), ``:streamGenerateContent?alt=sse`` for streaming and
``GET /v1beta/models`` for discovery. System messages become
``systemInstruction``; assistant turns use the ``model`` role.

This adapter is covered by mocked contract tests only until an operator
runs a live test with a configured key; see docs/INFINITY_PROVIDER_ARCHITECTURE.md.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from urllib.parse import quote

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


class GeminiProvider:
    def __init__(
        self,
        name: str = "gemini",
        *,
        base_url: str = "https://generativelanguage.googleapis.com",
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
        return f"GeminiProvider(name={self.name!r}, base_url={self.base_url!r})"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        key = self._api_key or (os.environ.get(self._api_key_env) if self._api_key_env else None)
        if key:
            headers["x-goog-api-key"] = key
        return headers

    def _url(self, model: str, method: str) -> str:
        if not model or "/" in model or any(c.isspace() for c in model):
            raise ContractError("invalid Gemini model id")
        return f"{self.base_url}/v1beta/models/{quote(model, safe='-._')}:{method}"

    @staticmethod
    def _payload(request: AIRequest) -> dict[str, object]:
        system = "\n\n".join(m.content for m in request.messages if m.role == "system")
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in request.messages
            if m.role in ("user", "assistant")
        ]
        if not contents:
            raise ContractError("a Gemini request needs at least one user message")
        body: dict[str, object] = {"contents": contents}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        cfg: dict[str, object] = {}
        if request.max_tokens is not None:
            cfg["maxOutputTokens"] = request.max_tokens
        if request.temperature is not None:
            cfg["temperature"] = request.temperature
        if cfg:
            body["generationConfig"] = cfg
        return body

    async def complete(self, request: AIRequest) -> AIResponse:
        if request.stream:
            raise ContractError("use stream() for a streaming request")
        owned = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        try:
            response = await client.post(
                self._url(request.model, "generateContent"),
                headers=self._headers(),
                json=self._payload(request),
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
            raise _http_error(response.status_code, response.content, response.headers)
        try:
            data = response.json()
        except json.JSONDecodeError as exc:
            raise ProviderCallError(
                "malformed provider response", retryable=False, kind="invalid_response"
            ) from exc
        return parse_generation(self.name, request.model, data)

    async def stream(self, request: AIRequest) -> AsyncIterator[StreamingChunk]:
        owned = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        try:
            async with client.stream(
                "POST",
                self._url(request.model, "streamGenerateContent") + "?alt=sse",
                headers=self._headers(),
                json=self._payload(request),
            ) as response:
                if response.status_code >= 400:
                    raw = await response.aread()
                    raise _http_error(response.status_code, raw, response.headers)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line.removeprefix("data:").strip())
                    except json.JSONDecodeError as exc:
                        raise ProviderCallError(
                            "malformed stream event", retryable=False, kind="invalid_response"
                        ) from exc
                    text = _text(event)
                    if text:
                        yield StreamingChunk(delta=text, done=False)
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
            self._client, f"{self.base_url}/v1beta/models?pageSize=200", self._headers(),
            self._timeout,
        )
        rows = data.get("models") if isinstance(data.get("models"), list) else []
        out: list[dict[str, object]] = []
        for row in rows:  # type: ignore[union-attr]
            if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                continue
            methods = row.get("supportedGenerationMethods")
            if isinstance(methods, list) and "generateContent" not in methods:
                continue
            out.append(
                {
                    "model_id": row["name"].removeprefix("models/"),
                    "context_window": _optional_int(row.get("inputTokenLimit")) or None,
                    "max_output_tokens": _optional_int(row.get("outputTokenLimit")) or None,
                }
            )
        return out


def _text(data: object) -> str:
    if not isinstance(data, dict):
        return ""
    cands = data.get("candidates")
    if not isinstance(cands, list) or not cands or not isinstance(cands[0], dict):
        return ""
    content = cands[0].get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return ""
    return "".join(p["text"] for p in parts
                   if isinstance(p, dict) and isinstance(p.get("text"), str))


def parse_generation(provider: str, requested_model: str, data: object) -> AIResponse:
    if not isinstance(data, dict):
        raise ProviderCallError(
            "provider response was not an object", retryable=False, kind="invalid_response"
        )
    cands = data.get("candidates")
    if not isinstance(cands, list) or not cands or not isinstance(cands[0], dict):
        feedback = data.get("promptFeedback")
        if isinstance(feedback, dict) and feedback.get("blockReason"):
            raise ProviderCallError("the model declined the request", retryable=False,
                                    kind="refusal")
        raise ProviderCallError(
            "provider response had no candidates", retryable=False, kind="invalid_response"
        )
    finish = cands[0].get("finishReason")
    if finish in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"):
        raise ProviderCallError("the model declined the request", retryable=False, kind="refusal")
    usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
    return AIResponse(
        model=requested_model,
        provider=provider,
        content=_text(data),
        finish_reason=finish if isinstance(finish, str) else None,
        usage=UsageMetadata(
            input_tokens=_optional_int(usage.get("promptTokenCount")),  # type: ignore[union-attr]
            output_tokens=_optional_int(usage.get("candidatesTokenCount")),  # type: ignore[union-attr]
            total_tokens=_optional_int(usage.get("totalTokenCount")),  # type: ignore[union-attr]
        ),
    )
