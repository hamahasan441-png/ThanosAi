"""Fail closed. This module does not fetch a page or return a search result."""

from __future__ import annotations


class WebResearchNotEnabled(RuntimeError):
    pass


def search(query: str) -> None:
    if not query.strip():
        raise WebResearchNotEnabled("query is required")
    raise WebResearchNotEnabled(
        "Web search is not implemented. No result is returned."
    )


def browse(url: str) -> None:
    if not url.strip():
        raise WebResearchNotEnabled("url is required")
    raise WebResearchNotEnabled(
        "Playwright is not installed. This call does not open a page."
    )


def health() -> dict[str, str]:
    return {
        "search": "not_implemented",
        "browser": "not_installed",
        "playwright": "not_installed",
        "crawl4ai": "not_integrated",
    }
