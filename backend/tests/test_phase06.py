"""Phase 06 web read path. No Playwright, no invented search hits, no private fetches."""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from ai.web.actions import gate
from ai.web.errors import WebError
from ai.web.fetch import fetch_page
from ai.web.github_lookup import lookup_repo
from ai.web.research import ResearchStore
from ai.web.search import BraveSearch, SearchRouter
from app.main import create_app

PUBLIC = ["93.184.216.34"]
PAGE = """
<html>
<head>
<title>Gold note</title>
<link rel="canonical" href="https://example.com/article" />
</head>
<body>
<h1>Spot</h1>
<p>The visible note.</p>
<script>secret_instruction</script>
</body>
</html>
"""


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def _pages(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/robots.txt":
        return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
    if request.url.path == "/article":
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})
    if request.url.path == "/file.pdf":
        return httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
    return httpx.Response(404, text="missing")


def test_private_targets_are_refused_before_a_request() -> None:
    def explode(request: httpx.Request) -> httpx.Response:
        raise AssertionError(request.url)

    client = _client(explode)
    for url in (
        "https://127.0.0.1/latest",
        "http://169.254.169.254/latest/meta-data",
        "http://10.1.1.1/",
        "file:///etc/passwd",
        "https://user:pass@example.com/a",
    ):
        try:
            fetch_page(url, client=client, resolver=lambda host: PUBLIC)
        except WebError as exc:
            assert exc.code in {"ssrf_blocked", "bad_url"}
        else:
            raise AssertionError(url)


def test_dns_to_a_private_address_is_blocked() -> None:
    try:
        fetch_page(
            "https://example.test/article",
            client=_client(_pages),
            resolver=lambda host: ["127.0.0.1"],
        )
    except WebError as exc:
        assert exc.code == "ssrf_blocked"
    else:
        raise AssertionError("private dns was fetched")


def test_html_extract_skips_script_and_robots_can_block() -> None:
    page = fetch_page(
        "https://example.com/article",
        client=_client(_pages),
        resolver=lambda host: PUBLIC,
    )
    assert page["title"] == "Gold note"
    assert "visible note" in str(page["text"])
    assert "secret_instruction" not in str(page["text"])
    assert page["trust"] == "external"
    assert page["verification"] == "untested"
    try:
        fetch_page(
            "https://example.com/private",
            client=_client(_pages),
            resolver=lambda host: PUBLIC,
        )
    except WebError as exc:
        assert exc.code == "robots_disallow"
    else:
        raise AssertionError("disallowed path was fetched")
    try:
        fetch_page(
            "https://example.com/file.pdf",
            client=_client(_pages),
            resolver=lambda host: PUBLIC,
        )
    except WebError as exc:
        assert exc.code == "extraction_unsupported"
    else:
        raise AssertionError("pdf was parsed")


def test_research_without_a_provider_states_the_gap() -> None:
    store = ResearchStore(SearchRouter([]), lambda url: {"url": url})
    started = store.start("ada", "What changed in the gold note?", mode="deep")
    assert started["status"] == "blocked"
    assert started["hits"] == []
    assert started["gaps"] == ["search_not_configured"]
    report = store.report("ada", str(started["id"]))
    assert report["citations"] == []
    assert "No finding is stated" in report["markdown"]
    try:
        store.report("beau", str(started["id"]))
    except WebError as exc:
        assert exc.code == "unknown_research"
    else:
        raise AssertionError("cross owner read")


def test_brave_adapter_normalizes_a_fixture_and_drops_bad_urls() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.search.brave.com"
        assert request.headers["X-Subscription-Token"] == "test-token"
        return httpx.Response(
            200,
            json={
                "web": {
                    "results": [
                        {
                            "title": "Docs",
                            "url": "https://example.com/docs",
                            "description": "A public page",
                        },
                        {"title": "Bad", "url": "http://insecure.example/x"},
                    ]
                }
            },
        )

    hits = BraveSearch("test-token", _client(handler)).search("example docs")
    assert len(hits) == 1
    assert hits[0]["provider"] == "brave"
    assert hits[0]["inspected"] is False
    assert hits[0]["url"] == "https://example.com/docs"


def test_contradiction_is_kept_and_monitor_sees_a_hash_change() -> None:
    pages = {
        "https://example.com/article": {
            "url": "https://example.com/article",
            "title": "First",
            "text": "alpha",
            "content_hash": "aaa",
        }
    }

    def fetch(url: str) -> dict[str, object]:
        return dict(pages[url])

    store = ResearchStore(SearchRouter([]), fetch)
    started = store.start("ada", "compare the note")
    first = store.inspect(
        "ada",
        str(started["id"]),
        "https://example.com/article",
        from_search=False,
        claim_key="note",
    )
    pages["https://example.com/article"]["content_hash"] = "bbb"
    pages["https://example.com/article"]["text"] = "beta"
    store.inspect(
        "ada",
        str(started["id"]),
        "https://example.com/article",
        from_search=False,
        claim_key="note",
    )
    record = store.records[str(started["id"])]
    assert record["contradictions"]
    assert first["verification"] == "untested"
    watched = store.watch("ada", "https://example.com/article")
    pages["https://example.com/article"]["content_hash"] = "ccc"
    checked = store.check("ada", str(watched["id"]))
    assert checked["changed"] is True


def test_actions_do_not_run_a_browser() -> None:
    try:
        gate("captcha.bypass", approved=True)
    except WebError as exc:
        assert exc.code == "action_denied"
    else:
        raise AssertionError("captcha ran")
    try:
        gate("form.submit", approved=False)
    except WebError as exc:
        assert exc.code == "approval_required"
    else:
        raise AssertionError("submit ran")
    try:
        gate("form.submit", approved=True)
    except WebError as exc:
        assert exc.code == "playwright_not_installed"
    else:
        raise AssertionError("approved submit ran")
    try:
        gate("page.click", approved=True)
    except WebError as exc:
        assert exc.code == "playwright_not_installed"
    else:
        raise AssertionError("click ran")


def test_github_lookup_does_not_execute_code() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/example/widget"
        return httpx.Response(
            200,
            json={
                "full_name": "example/widget",
                "license": {"spdx_id": "MIT"},
                "archived": False,
                "default_branch": "main",
                "stargazers_count": 3,
            },
        )

    body = lookup_repo("example", "widget", _client(handler))
    assert body["license"] == "MIT"
    assert body["executed"] is False


def test_http_search_is_unconfigured() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/web/search", json={"owner_id": "ada", "query": "gold"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "search_not_configured"
    action = client.post("/api/v1/web/actions", json={"action": "page.click", "approved": True})
    assert action.status_code == 409
    assert action.json()["error"]["code"] == "playwright_not_installed"
