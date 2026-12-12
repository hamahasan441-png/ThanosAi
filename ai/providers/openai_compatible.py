"""OpenAI-compatible chat adapter.

Used for xAI, OpenRouter, OpenAI, Ollama, and vLLM when the operator sets a
base URL. This module does not invent a completion if the endpoint is absent.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import AsyncIterator
from datetime import datetime
from email.utils import parsedate_to_datetime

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
                    raise _http_error(response.status_code, raw, response.headers)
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

    async def list_models(self) -> list[dict[str, object]]:
        """Authenticated GET /models. A listed model is *discovered*, not
        available: routing still uses only the operator's model list."""
        data = await _get_json(self._client, f"{self.base_url}/models", self._headers(),
                               self._timeout)
        rows = data.get("data") if isinstance(data.get("data"), list) else []
        out: list[dict[str, object]] = []
        for row in rows:  # type: ignore[union-attr]
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                ctx = row.get("context_length")
                out.append({"model_id": row["id"],
                            "context_window": ctx if isinstance(ctx, int) and ctx > 0 else None})
        return out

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
            raise _http_error(response.status_code, response.content, response.headers)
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


_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")
MAX_RETRY_AFTER_S = 3600.0


def _duration_s(text: str) -> float | None:
    """'37s', '1.5s', '6m0s', '20ms', '1h2m' -> seconds; anything else -> None."""
    text = text.strip()
    if not text or len(text) > 32:
        return None
    parts = _DURATION.findall(text)
    if not parts or "".join(n + u for n, u in parts) != text:
        return None
    scale = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
    return sum(float(n) * scale[u] for n, u in parts)


def _bounded(value: float | None) -> float | None:
    return value if value is not None and 0 <= value <= MAX_RETRY_AFTER_S else None


def retry_after_seconds(headers: object, now: float | None = None) -> float | None:
    """The wait a provider asked for, from its headers: ``Retry-After`` (seconds
    or an HTTP date), ``retry-after-ms``, or the ``x-ratelimit-reset-*`` and
    ``anthropic-ratelimit-*-reset`` hints. Junk and waits over an hour are ignored."""
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return None

    def get(name: str) -> str | None:
        raw = getter(name)
        return str(raw).strip() if raw else None

    raw = get("retry-after")
    if raw:
        try:
            return _bounded(float(raw))
        except ValueError:
            try:
                when = parsedate_to_datetime(raw)
            except (TypeError, ValueError, IndexError):
                when = None
            if when is not None and when.tzinfo is not None:
                current = time.time() if now is None else now
                return _bounded(max(0.0, when.timestamp() - current))
    raw = get("retry-after-ms")
    if raw:
        try:
            return _bounded(float(raw) / 1000.0)
        except ValueError:
            pass
    resets = [_duration_s(v) for v in (get("x-ratelimit-reset-requests"),
                                        get("x-ratelimit-reset-tokens")) if v]
    found = [r for r in resets if r is not None]
    if found:
        return _bounded(max(found))
    stamps = [get(f"anthropic-ratelimit-{k}-reset")
              for k in ("requests", "tokens", "input-tokens", "output-tokens")]
    current = time.time() if now is None else now
    waits = []
    for stamp in stamps:
        if not stamp:
            continue
        try:
            when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            continue
        if when.tzinfo is not None:
            waits.append(max(0.0, when.timestamp() - current))
    return _bounded(max(waits)) if waits else None


def _error_json(body: bytes) -> dict[str, object]:
    if not body or len(body) > 65_536:
        return {}
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return {}
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, list) and err and isinstance(err[0], dict):
        err = err[0].get("error", err[0])
    return err if isinstance(err, dict) else {}


def retry_delay_from_body(body: bytes) -> float | None:
    """Gemini puts the wait in the body (``google.rpc.RetryInfo.retryDelay``,
    e.g. "37s"). Only that one field is read; nothing else is kept."""
    details = _error_json(body).get("details")
    if not isinstance(details, list):
        return None
    for item in details:
        if isinstance(item, dict) and str(item.get("@type", "")).endswith("RetryInfo"):
            delay = item.get("retryDelay")
            if isinstance(delay, str):
                return _bounded(_duration_s(delay))
    return None


def _quota_exhausted(body: bytes) -> bool:
    """OpenAI answers 429 ``insufficient_quota`` when the account has no
    credit: waiting does not help, so it is a billing error, not a rate limit."""
    err = _error_json(body)
    return "insufficient_quota" in (str(err.get("code", "")), str(err.get("type", "")))


def _http_error(status: int, body: bytes, headers: object = None) -> ProviderCallError:
    # The body is never copied into the error: it can echo prompt content.
    if status in {401, 403}:
        return ProviderCallError(
            "provider rejected the credentials", retryable=False, kind="authentication"
        )
    if status == 404:
        return ProviderCallError(
            "model or endpoint was not found", retryable=False, kind="capability"
        )
    if status == 429:
        if _quota_exhausted(body):
            return ProviderCallError(
                "provider says the account's quota is used up", retryable=False, kind="billing"
            )
        wait = retry_after_seconds(headers)
        return ProviderCallError(
            "provider rate limited the request",
            retryable=True,
            kind="rate_limit",
            retry_after=wait if wait is not None else retry_delay_from_body(body),
        )
    if status == 402:
        return ProviderCallError(
            "provider refused the request for billing reasons", retryable=False, kind="billing"
        )
    if status >= 500:
        return ProviderCallError(f"provider returned {status}", retryable=True, kind="unavailable")
    return ProviderCallError(
        f"provider returned {status}", retryable=False, kind="invalid_response"
    )


async def _get_json(
    client: httpx.AsyncClient | None, url: str, headers: dict[str, str], timeout: float
) -> dict[str, object]:
    owned = client is None
    c = client or httpx.AsyncClient(timeout=timeout)
    try:
        response = await c.get(url, headers=headers)
    except httpx.TimeoutException as exc:
        raise ProviderCallError("provider timed out", retryable=True, kind="timeout") from exc
    except httpx.TransportError as exc:
        raise ProviderCallError("provider unreachable", retryable=True, kind="connection") from exc
    finally:
        if owned:
            await c.aclose()
    if response.status_code >= 400:
        raise _http_error(response.status_code, response.content, response.headers)
    try:
        parsed = response.json()
    except json.JSONDecodeError as exc:
        raise ProviderCallError("malformed provider response", retryable=False,
                                kind="invalid_response") from exc
    if not isinstance(parsed, dict):
        raise ProviderCallError("provider response was not an object", retryable=False,
                                kind="invalid_response")
    return parsed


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
