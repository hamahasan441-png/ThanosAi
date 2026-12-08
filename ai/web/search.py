"""Search providers. An unconfigured provider returns no hits."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from ai.web.errors import WebError

BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def plan_queries(objective: str, *, mode: str = "standard") -> list[str]:
    text = " ".join(objective.split())
    if not text:
        raise WebError("empty_objective", "a research objective is required", 400)
    cap = 1 if mode == "quick" else 3
    queries = [text]
    words = text.split()
    if len(words) > 6:
        queries.append(" ".join(words[:6]))
    if mode == "technical":
        queries.append(f"{words[0]} documentation")
    return queries[:cap]


def normalize_hit(item: dict[str, object], *, provider: str) -> dict[str, object] | None:
    url = item.get("url")
    title = item.get("title")
    if not isinstance(url, str) or not url.startswith("https://"):
        return None
    host = urlparse(url).hostname or ""
    snippet = item.get("description") or item.get("snippet") or ""
    if not isinstance(snippet, str):
        snippet = ""
    published = item.get("page_age") or item.get("published")
    if not isinstance(published, str):
        published = None
    return {
        "title": title if isinstance(title, str) else "",
        "url": url,
        "domain": host.lower(),
        "snippet": snippet[:500],
        "published_at": published,
        "retrieved_at": utc_now(),
        "provider": provider,
        "result_type": "web",
        "score": None,
        "source_id": None,
        "inspected": False,
    }


class BraveSearch:
    name = "brave"

    def __init__(self, api_key: str, client: httpx.Client) -> None:
        self._key = api_key
        self._client = client

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, object]]:
        response = self._client.get(
            BRAVE_URL,
            params={"q": query, "count": str(max(1, min(limit, 10)))},
            headers={"X-Subscription-Token": self._key, "Accept": "application/json"},
        )
        if response.status_code != 200:
            raise WebError("search_failed", "the search provider did not return 200", 502)
        payload = response.json()
        web = payload.get("web") if isinstance(payload, dict) else None
        raw = web.get("results") if isinstance(web, dict) else None
        if not isinstance(raw, list):
            return []
        hits = []
        for item in raw:
            if isinstance(item, dict):
                hit = normalize_hit(item, provider=self.name)
                if hit is not None:
                    hits.append(hit)
        return hits[:limit]


class SearchRouter:
    def __init__(self, providers: list[BraveSearch] | None = None) -> None:
        self.providers = list(providers or [])
        self._cache: dict[str, list[dict[str, object]]] = {}
        self._counts: dict[str, int] = {}

    def search(self, query: str, *, owner_id: str, limit: int = 5) -> dict[str, object]:
        cleaned = " ".join(query.split())
        if not cleaned:
            raise WebError("empty_query", "a search query is required", 400)
        if not self.providers:
            raise WebError(
                "search_not_configured",
                "No search provider is configured. No result is returned.",
            )
        count = self._counts.get(owner_id, 0)
        if count >= 10:
            raise WebError("rate_limited", "search rate limit reached", 429)
        if cleaned in self._cache:
            cached = self._cache[cleaned]
            return {"provider": self.providers[0].name, "cached": True, "hits": cached}
        hits = self.providers[0].search(cleaned, limit=limit)
        self._counts[owner_id] = count + 1
        if len(self._cache) >= 32:
            self._cache.clear()
        self._cache[cleaned] = hits
        return {"provider": self.providers[0].name, "cached": False, "hits": hits, "fallback": None}


def router_from_key(
    api_key: str | None,
    client_factory: Callable[[], httpx.Client] | None = None,
) -> SearchRouter:
    if not api_key:
        return SearchRouter([])
    client = client_factory() if client_factory else httpx.Client(timeout=8.0)
    return SearchRouter([BraveSearch(api_key, client)])
