# ruff: noqa: E501  (the HTML fixture keeps one result row per line)
"""Keyless web search (DuckDuckGo Lite, Wikipedia, OpenAlex) and the fallback router.

No test reaches the network: every provider gets a mocked transport.
"""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from ai.web.errors import WebError
from ai.web.search import (
    BraveSearch,
    DuckDuckGoLite,
    OpenAlexSearch,
    SearchRouter,
    WikipediaSearch,
    build_router,
)
from app.config.settings import Settings
from app.embedded import build_settings
from app.main import create_app
from app.services.web_runtime import search_configured

LITE = """<html><body><table>
<tr><td>1.&nbsp;</td><td><a rel="nofollow" href="https://example.org/spread" class='result-link'>Bid&ndash;ask <b>spread</b></a></td></tr>
<tr><td>&nbsp;</td><td class='result-snippet'>The <b>spread</b> is ask minus bid.</td></tr>
<tr><td>2.&nbsp;</td><td><a href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpaper&amp;rut=x" class='result-link'>A paper</a></td></tr>
<tr><td>&nbsp;</td><td class='result-snippet'>Redirect-wrapped result.</td></tr>
<tr><td>3.&nbsp;</td><td><a href="http://insecure.example/x" class='result-link'>Plain HTTP</a></td></tr>
<tr><td>4.&nbsp;</td><td><a href="https://duckduckgo.com/settings" class='result-link'>Settings</a></td></tr>
</table></body></html>"""

WIKI = {"query": {"search": [
    {"title": "Bid–ask spread", "snippet": "The <span class=\"searchmatch\">spread</span> &amp; more",
     "timestamp": "2026-11-02T10:00:00Z"},
    {"title": 42},
]}}

OPENALEX = {"results": [
    {"id": "https://openalex.org/W1", "display_name": "A Simple Way to Estimate Bid-Ask Spreads",
     "doi": "https://doi.org/10.1111/j.1540-6261.2012.01729.x", "publication_date": "2012-03-26",
     "abstract_inverted_index": {"We": [0], "estimate": [1], "spreads": [2]}},
    {"id": "https://openalex.org/W2", "display_name": "No DOI", "doi": None,
     "primary_location": {"landing_page_url": "https://example.net/w2"}},
    {"id": "openalex:W3", "display_name": "No usable URL"},
]}


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


class Fake:
    def __init__(self, name: str, result=None, error: WebError | None = None) -> None:
        self.name = name
        self.result = result if result is not None else []
        self.error = error
        self.calls = 0

    def search(self, query: str, *, limit: int = 5):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


def _hit(url: str, provider: str) -> dict[str, object]:
    return {"url": url, "title": "t", "provider": provider}


def test_duckduckgo_lite_is_parsed_without_a_key() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"], seen["host"] = request.method, request.url.host
        seen["body"], seen["ua"] = request.content, request.headers["user-agent"]
        return httpx.Response(200, text=LITE)

    hits = DuckDuckGoLite(_client(handler)).search("bid ask spread", limit=5)
    assert seen["method"] == "POST" and seen["host"] == "lite.duckduckgo.com"
    assert seen["body"] == b"q=bid+ask+spread"
    assert "THANOS-research" in seen["ua"] and "@" not in seen["ua"]
    assert [h["url"] for h in hits] == ["https://example.org/spread", "https://example.com/paper"]
    assert hits[0]["title"] == "Bid–ask spread" and hits[0]["snippet"] == "The spread is ask minus bid."
    assert all(h["provider"] == "duckduckgo" for h in hits)


def test_a_human_check_is_reported_not_read_as_no_hits() -> None:
    page = "<html><body>Unfortunately, bots use DuckDuckGo too. anomaly-modal</body></html>"
    ddg = DuckDuckGoLite(_client(lambda r: httpx.Response(202, text=page)))
    with pytest.raises(WebError) as exc:
        ddg.search("x")
    assert exc.value.code == "search_blocked" and exc.value.status_code == 503


def test_wikipedia_and_openalex_hits_are_normalized() -> None:
    wiki = WikipediaSearch(_client(lambda r: httpx.Response(200, json=WIKI)))
    w = wiki.search("spread")
    assert len(w) == 1
    assert w[0]["url"] == "https://en.wikipedia.org/wiki/Bid%E2%80%93ask_spread"
    assert w[0]["snippet"] == "The spread & more" and w[0]["provider"] == "wikipedia"
    with pytest.raises(ValueError):
        WikipediaSearch(_client(lambda r: httpx.Response(200)), lang="../x")

    seen = {}

    def oa(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        return httpx.Response(200, json=OPENALEX)

    o = OpenAlexSearch(_client(oa)).search("bid ask spread estimator", limit=3)
    assert seen["search"] == "bid ask spread estimator" and seen["per-page"] == "3"
    assert [h["url"] for h in o] == ["https://doi.org/10.1111/j.1540-6261.2012.01729.x",
                                     "https://example.net/w2"]
    assert o[0]["snippet"] == "We estimate spreads" and o[0]["result_type"] == "scholarly"
    assert o[0]["published_at"] == "2012-03-26"


def test_the_router_falls_back_and_cools_down_a_rate_limited_provider() -> None:
    now = [0.0]

    def limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "120"})

    ddg = DuckDuckGoLite(_client(limited))
    wiki = Fake("wikipedia", [_hit("https://en.wikipedia.org/wiki/A", "wikipedia")])
    router = SearchRouter([ddg, wiki], clock=lambda: now[0], per_window=50)
    out = router.search("q1", owner_id="ada")
    assert out["provider"] == "wikipedia" and out["cached"] is False
    assert out["fallback"] == [{"provider": "duckduckgo", "code": "search_rate_limited"}]
    now[0] = 30.0
    out = router.search("q2", owner_id="ada")
    assert out["fallback"] == [{"provider": "duckduckgo", "code": "cooling_down", "retry_in_s": 90}]
    assert router.status()[0] == {"provider": "duckduckgo", "cooldown_s": 90}
    # A cached answer names the provider that gave it.
    assert router.search("q1", owner_id="ada") == {"provider": "wikipedia", "cached": True,
                                                   "hits": wiki.result}


def test_when_every_provider_is_limited_the_error_says_when_to_retry() -> None:
    blocked = WebError("search_blocked", "human check", 503)
    router = SearchRouter([Fake("duckduckgo", error=blocked),
                           Fake("wikipedia", error=WebError("search_rate_limited", "x", 429))],
                          clock=lambda: 0.0, per_window=50)
    with pytest.raises(WebError) as exc:
        router.search("q", owner_id="ada")
    assert exc.value.code == "search_rate_limited" and exc.value.status_code == 429
    assert "retry in 60s" in str(exc.value)

    failing = SearchRouter([Fake("a", error=WebError("search_failed", "down", 502)),
                            Fake("b", error=WebError("search_failed", "down", 502))])
    with pytest.raises(WebError) as exc:
        failing.search("q", owner_id="ada")
    assert exc.value.code == "search_failed" and "a (search_failed), b (search_failed)" in str(exc.value)


def test_an_empty_answer_falls_through_but_is_kept() -> None:
    first, second = Fake("duckduckgo"), Fake("wikipedia", [_hit("https://w.org/a", "wikipedia")])
    out = SearchRouter([first, second]).search("q", owner_id="ada")
    assert out["provider"] == "wikipedia"
    assert out["fallback"] == [{"provider": "duckduckgo", "code": "no_hits"}]
    both = SearchRouter([Fake("duckduckgo"), Fake("openalex", error=WebError("search_failed", "x", 502))])
    out = both.search("q", owner_id="ada")
    assert out["provider"] == "duckduckgo" and out["hits"] == []


def test_the_owner_window_says_when_to_retry() -> None:
    now = [0.0]
    router = SearchRouter([Fake("wikipedia", [_hit("https://w.org/a", "wikipedia")])],
                          clock=lambda: now[0], per_window=2)
    router.search("a", owner_id="ada")
    now[0] = 100.0
    router.search("b", owner_id="ada")
    with pytest.raises(WebError) as exc:
        router.search("c", owner_id="ada")
    assert exc.value.code == "rate_limited" and exc.value.status_code == 429
    assert "2 searches an hour" in str(exc.value) and "retry in 3501s" in str(exc.value)
    assert getattr(exc.value, "retry_after") == 3501.0


def test_build_router_orders_brave_first_and_refuses_unknown_names() -> None:
    client = _client(lambda r: httpx.Response(200, json={}))
    r = build_router("k", ("duckduckgo", "openalex", "duckduckgo"), client_factory=lambda: client)
    assert r.names() == ["brave", "duckduckgo", "openalex"]
    assert isinstance(r.providers[0], BraveSearch)
    assert build_router(None, ()).names() == []
    with pytest.raises(ValueError):
        build_router(None, ("google",))


def test_settings_and_the_phone_defaults() -> None:
    assert not search_configured(Settings())
    assert search_configured(Settings(web_search_providers="wikipedia"))
    with pytest.raises(ValueError):
        Settings(web_search_providers="duckduckgo,bing")
    with pytest.raises(ValueError):
        Settings(web_search_wikipedia_lang="EN")


def test_the_phone_searches_without_a_key(tmp_path) -> None:
    s = build_settings(tmp_path)
    assert s.web_search_providers == "duckduckgo,wikipedia,openalex"
    assert s.web_search_per_hour == 60 and s.brave_search_api_key is None
    assert s.model_selection_path == str(tmp_path.resolve() / "state" / "models.json")
    assert search_configured(s)


def test_the_api_reports_providers_and_answers_through_the_fallback() -> None:
    app = create_app(Settings(web_search_providers="duckduckgo,wikipedia"))
    client = TestClient(app)
    health = client.get("/api/v1/web/health").json()
    assert health["search"] == "duckduckgo,wikipedia" and health["searches_per_hour"] == 10
    assert [p["provider"] for p in health["search_providers"]] == ["duckduckgo", "wikipedia"]
    router = app.state.web.router
    router.providers = [Fake("duckduckgo", error=WebError("search_blocked", "check", 503)),
                        Fake("wikipedia", [_hit("https://en.wikipedia.org/wiki/B", "wikipedia")])]
    out = client.post("/api/v1/web/search", json={"owner_id": "ada", "query": "gold"}).json()
    assert out["provider"] == "wikipedia" and out["fallback"][0]["code"] == "search_blocked"
    started = client.post("/api/v1/web/research", json={"owner_id": "ada", "objective": "gold"}).json()
    assert started["status"] == "sources_listed"
    assert started["search"]["provider"] == "wikipedia"
