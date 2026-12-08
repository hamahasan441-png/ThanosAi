"""Web entry points. Search without a provider returns nothing. Playwright is absent."""

from __future__ import annotations

from ai.web.errors import WebError


def search(query: str) -> None:
    if not query.strip():
        raise WebError("empty_query", "a search query is required", 400)
    raise WebError(
        "search_not_configured",
        "No search provider is configured. No result is returned.",
    )


def browse(url: str) -> None:
    if not url.strip():
        raise WebError("bad_url", "a URL is required", 400)
    raise WebError(
        "playwright_not_installed",
        "Playwright is not installed. This call does not open a page.",
    )


def health() -> dict[str, object]:
    return {
        "search": "not_configured",
        "browser": "http_read",
        "playwright": "not_installed",
        "crawl4ai": "not_integrated",
        "browser_use": "not_integrated",
        "live_search_tested": False,
    }
