"""HTTP 429: providers' wait hints are read, THANOS says the wait in
``Retry-After``, and a rate-limited provider is not called again early."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from test_infinity_m12_api import KEY, LOCAL, _app

from ai.providers.openai_compatible import _http_error, retry_after_seconds, retry_delay_from_body
from ai.web.errors import WebError
from app.config.settings import Settings
from app.main import create_app

NOW = 1_800_000_000.0
GEMINI_429 = json.dumps({"error": {
    "code": 429, "message": "Quota exceeded for metric generate_content_free_tier_requests",
    "status": "RESOURCE_EXHAUSTED",
    "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": []},
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "37s"}],
}}).encode()


def test_every_wait_hint_a_provider_sends_is_read() -> None:
    assert retry_after_seconds({"retry-after": "3"}) == 3.0
    date = format_datetime(datetime.fromtimestamp(NOW + 42, timezone.utc), usegmt=True)
    assert retry_after_seconds({"retry-after": date}, now=NOW) == pytest.approx(42.0)
    assert retry_after_seconds({"retry-after-ms": "1500"}) == 1.5
    assert retry_after_seconds({"x-ratelimit-reset-requests": "1s",
                                "x-ratelimit-reset-tokens": "6m0s"}) == 360.0
    assert retry_after_seconds({"x-ratelimit-reset-tokens": "20ms"}) == pytest.approx(0.02)
    stamp = datetime.fromtimestamp(NOW + 15, timezone.utc).isoformat().replace("+00:00", "Z")
    assert retry_after_seconds({"anthropic-ratelimit-requests-reset": stamp}, now=NOW) == \
        pytest.approx(15.0)
    for junk in ({"retry-after": "soon"}, {"retry-after": "99999"}, {"retry-after-ms": "x"},
                 {"x-ratelimit-reset-requests": "1 minute"}, {}):
        assert retry_after_seconds(junk, now=NOW) is None
    assert retry_delay_from_body(GEMINI_429) == 37.0
    assert retry_delay_from_body(b"not json") is None
    too_long = b'{"error":{"details":[{"@type":"x.RetryInfo","retryDelay":"2h"}]}}'
    assert retry_delay_from_body(too_long) is None  # over an hour: not trusted


def test_a_429_keeps_the_body_out_of_the_error_and_spots_a_used_up_quota() -> None:
    err = _http_error(429, GEMINI_429, httpx.Headers())
    assert (err.kind, err.retryable, err.retry_after) == ("rate_limit", True, 37.0)
    assert "Quota" not in str(err) and "generate_content" not in str(err)
    # A header wins over the body.
    assert _http_error(429, GEMINI_429, httpx.Headers({"retry-after": "5"})).retry_after == 5.0
    quota = json.dumps({"error": {"message": "You exceeded your current quota",
                                  "type": "insufficient_quota", "code": "insufficient_quota"}})
    err = _http_error(429, quota.encode(), httpx.Headers())
    assert (err.kind, err.retryable) == ("billing", False)


def test_a_search_429_carries_retry_after() -> None:
    app = create_app(Settings(web_search_providers="wikipedia", web_search_per_hour=1))
    c = TestClient(app)

    class Limited:
        name = "wikipedia"

        def search(self, query: str, *, limit: int = 5) -> list[dict[str, object]]:
            from ai.web.search import SearchProviderError
            raise SearchProviderError("search_rate_limited", "Wikipedia rate limited the search",
                                      429, 51.0)

    app.state.web.router.providers = [Limited()]
    r = c.post("/api/v1/web/search", json={"owner_id": "ada", "query": "gold"})
    assert r.status_code == 429 and r.headers["retry-after"] == "51"
    assert r.json()["error"]["details"] == {"retry_after_s": 51}
    r = c.post("/api/v1/web/search", json={"owner_id": "ada", "query": "silver"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert 3500 <= int(r.headers["retry-after"]) <= 3601


def test_the_api_limiter_says_when_to_retry(tmp_path: Path) -> None:
    from test_phase14_api import Env

    env = Env(tmp_path, rate_limit_per_minute=10)
    codes = [env.client.get("/api/v1/ai/providers", headers=env.h("observer")) for _ in range(12)]
    limited = [r for r in codes if r.status_code == 429]
    assert limited, [r.status_code for r in codes]
    assert int(limited[0].headers["retry-after"]) >= 1
    assert limited[0].json()["error"]["code"] == "rate_limited"


def test_a_rate_limited_provider_is_not_called_again_before_its_wait(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ai.providers.anthropic import AnthropicProvider
    from app.security.provider_guard import BREAKERS
    from app.services import ai_gateway

    calls: list[Any] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(429, headers={"retry-after": "20"},
                              json={"type": "error", "error": {"type": "rate_limit_error",
                                                               "message": "secret prompt echo"}})

    real = ai_gateway.make_provider

    def make(name: str, base_url: str, key: str | None) -> object:
        if name != "anthropic":
            return real(name, base_url, key)
        return AnthropicProvider(name, base_url=base_url, api_key=key,
                                 client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(ai_gateway, "make_provider", make)
    ai_gateway.TELEMETRY.reset()
    BREAKERS.reset("anthropic")
    try:
        c = TestClient(_app(tmp_path, anthropic_api_key=KEY, anthropic_models="claude-test"),
                       client=LOCAL)
        body = {"model": "claude-test", "messages": [{"role": "user", "content": "hi"}]}
        r = c.post("/api/v1/ai/chat", json=body)
        assert r.status_code == 429, r.text
        assert r.json()["error"]["code"] == "provider_rate_limited"
        assert 19 <= int(r.headers["retry-after"]) <= 20
        assert "secret prompt echo" not in r.text
        assert len(calls) == 1
        again = c.post("/api/v1/ai/chat", json=body)
        assert again.status_code == 429 and len(calls) == 1  # refused here, not sent
        assert int(again.headers["retry-after"]) <= 20
    finally:
        ai_gateway.TELEMETRY.reset()
        BREAKERS.reset("anthropic")


def test_web_errors_without_a_wait_have_no_header() -> None:
    from app.api.v1.web import _guard
    from app.core.errors import AppError

    with pytest.raises(AppError) as exc:
        _guard(WebError("search_failed", "down", 502))
    assert exc.value.details is None
