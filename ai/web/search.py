"""Search providers. An unconfigured provider returns no hits.

Brave needs a paid key. DuckDuckGo Lite, Wikipedia and OpenAlex (scholarly
works) need none, so the phone can search without any key. A router tries its
providers in order: one that fails, is rate limited or asks for a human check
is skipped (a rate-limited one for the time it asked, or a minute) and the
next one answers. Every hit names the provider that returned it; nothing is
invented when all fail.
"""

from __future__ import annotations

import html
import json
import re
import threading
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Protocol
from urllib.parse import parse_qs, quote, urlparse

import httpx

from ai.web.errors import WebError

BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
DDG_LITE_URL = "https://lite.duckduckgo.com/lite/"
WIKIPEDIA_API = "https://{lang}.wikipedia.org/w/api.php"
OPENALEX_URL = "https://api.openalex.org/works"
# A plain client name: no user, project or contact detail leaves the phone.
USER_AGENT = "Mozilla/5.0 (compatible; THANOS-research/1.0)"
KEYLESS = ("duckduckgo", "wikipedia", "openalex")
SEARCHES_PER_WINDOW = 10
WINDOW_SECONDS = 3600.0
DEFAULT_COOLDOWN_S = 60.0
MAX_COOLDOWN_S = 900.0
_TAG = re.compile(r"<[^>]+>")


class SearchProviderError(WebError):
    """A provider's own failure. ``retry_after`` is the wait it asked for."""

    def __init__(self, code: str, message: str, status_code: int = 502,
                 retry_after: float | None = None) -> None:
        super().__init__(code, message, status_code)
        self.retry_after = retry_after


class SearchProvider(Protocol):
    name: str

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, object]]: ...


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    try:
        value = float(str(raw).strip()) if raw else None
    except ValueError:
        return None
    return value if value is not None and 0 <= value <= 3600 else None


def _check_status(response: httpx.Response, provider: str) -> None:
    if response.status_code == 429:
        raise SearchProviderError("search_rate_limited", f"{provider} rate limited the search",
                                  429, _retry_after(response))
    if response.status_code != 200:
        raise SearchProviderError("search_failed",
                                  f"{provider} did not return 200 ({response.status_code})")


def _plain(text: str) -> str:
    return " ".join(html.unescape(_TAG.sub("", text)).split())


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
        try:
            response = self._client.get(
                BRAVE_URL,
                params={"q": query, "count": str(max(1, min(limit, 10)))},
                headers={"X-Subscription-Token": self._key, "Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise SearchProviderError(
                "search_failed", "the search provider could not be reached", 502
            ) from exc
        _check_status(response, "Brave")
        try:
            payload = response.json()
        except json.JSONDecodeError as exc:
            raise SearchProviderError(
                "search_failed", "the search provider returned invalid JSON", 502
            ) from exc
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


class _LiteParser(HTMLParser):
    """Results of DuckDuckGo Lite: ``a.result-link`` then ``td.result-snippet``."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[dict[str, str]] = []
        self._field: str | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "a" and "result-link" in cls:
            self.items.append({"url": _ddg_target(a.get("href") or ""), "title": "",
                               "description": ""})
            self._field, self._buf = "title", []
        elif tag == "td" and "result-snippet" in cls and self.items:
            self._field, self._buf = "description", []

    def handle_endtag(self, tag: str) -> None:
        if self._field == "title" and tag == "a" or self._field == "description" and tag == "td":
            self.items[-1][self._field] = " ".join("".join(self._buf).split())
            self._field = None

    def handle_data(self, data: str) -> None:
        if self._field:
            self._buf.append(data)


def _ddg_target(href: str) -> str:
    """DuckDuckGo may wrap a result in its redirect (``/l/?uddg=<url>``)."""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if parsed.hostname and parsed.hostname.endswith("duckduckgo.com") and parsed.path == "/l/":
        target = parse_qs(parsed.query).get("uddg", [""])[0]
        return target
    return href


class DuckDuckGoLite:
    """DuckDuckGo's HTML-only page. No key and no account. It may answer with a
    human check instead of results; that is reported, never read as no hits."""

    name = "duckduckgo"

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, object]]:
        try:
            response = self._client.post(DDG_LITE_URL, data={"q": query},
                                         headers={"User-Agent": USER_AGENT})
        except httpx.HTTPError as exc:
            raise SearchProviderError("search_failed", "DuckDuckGo could not be reached") from exc
        if response.status_code == 202 or (
                response.status_code == 200 and "anomaly" in response.text[:20_000].lower()
                and "result-link" not in response.text):
            raise SearchProviderError("search_blocked",
                                      "DuckDuckGo asked for a human check; it returned no results",
                                      503, DEFAULT_COOLDOWN_S)
        _check_status(response, "DuckDuckGo")
        parser = _LiteParser()
        parser.feed(response.text)
        hits = []
        for item in parser.items:
            hit = normalize_hit(item, provider=self.name)
            if hit is not None and hit["domain"] != "duckduckgo.com":
                hits.append(hit)
        return hits[:limit]


class WikipediaSearch:
    """Wikipedia's search API: free and keyless, encyclopedic pages only."""

    name = "wikipedia"

    def __init__(self, client: httpx.Client, lang: str = "en") -> None:
        if not re.fullmatch(r"[a-z]{2,3}", lang):
            raise ValueError("a Wikipedia language code is two or three letters")
        self._client = client
        self._lang = lang

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, object]]:
        try:
            response = self._client.get(
                WIKIPEDIA_API.format(lang=self._lang),
                params={"action": "query", "list": "search", "srsearch": query,
                        "srlimit": str(max(1, min(limit, 10))), "format": "json",
                        "utf8": "1"},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise SearchProviderError("search_failed", "Wikipedia could not be reached") from exc
        _check_status(response, "Wikipedia")
        try:
            payload = response.json()
        except json.JSONDecodeError as exc:
            raise SearchProviderError("search_failed", "Wikipedia returned invalid JSON") from exc
        q = payload.get("query") if isinstance(payload, dict) else None
        raw = q.get("search") if isinstance(q, dict) else None
        if not isinstance(raw, list):
            return []
        hits = []
        for item in raw:
            if not isinstance(item, dict) or not isinstance(item.get("title"), str):
                continue
            title = item["title"]
            url = (f"https://{self._lang}.wikipedia.org/wiki/"
                   + quote(title.replace(" ", "_"), safe="_()',-"))
            snippet = item.get("snippet")
            hit = normalize_hit({"url": url, "title": title,
                                 "description": _plain(snippet) if isinstance(snippet, str) else "",
                                 "published": item.get("timestamp")}, provider=self.name)
            if hit is not None:
                hits.append(hit)
        return hits[:limit]


def _abstract(inverted: object, limit: int = 500) -> str:
    """OpenAlex stores an abstract as word -> positions."""
    if not isinstance(inverted, dict):
        return ""
    slots: dict[int, str] = {}
    for word, positions in inverted.items():
        if isinstance(word, str) and isinstance(positions, list):
            for pos in positions:
                if isinstance(pos, int) and 0 <= pos < 400:
                    slots[pos] = word
    return " ".join(slots[i] for i in sorted(slots))[:limit]


class OpenAlexSearch:
    """OpenAlex: an open index of scholarly works, searchable without a key."""

    name = "openalex"

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, object]]:
        try:
            response = self._client.get(
                OPENALEX_URL,
                params={"search": query, "per-page": str(max(1, min(limit, 10))),
                        "select": "id,display_name,doi,publication_date,primary_location,"
                                  "abstract_inverted_index"},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise SearchProviderError("search_failed", "OpenAlex could not be reached") from exc
        _check_status(response, "OpenAlex")
        try:
            payload = response.json()
        except json.JSONDecodeError as exc:
            raise SearchProviderError("search_failed", "OpenAlex returned invalid JSON") from exc
        raw = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(raw, list):
            return []
        hits = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            loc = item.get("primary_location")
            landing = loc.get("landing_page_url") if isinstance(loc, dict) else None
            url = next((u for u in (item.get("doi"), landing, item.get("id"))
                        if isinstance(u, str) and u.startswith("https://")), None)
            if url is None:
                continue
            hit = normalize_hit({"url": url, "title": item.get("display_name") or "",
                                 "description": _abstract(item.get("abstract_inverted_index")),
                                 "published": item.get("publication_date")}, provider=self.name)
            if hit is not None:
                hit["result_type"] = "scholarly"
                hits.append(hit)
        return hits[:limit]


class SearchRouter:
    def __init__(
        self,
        providers: Sequence[SearchProvider] | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        per_window: int = SEARCHES_PER_WINDOW,
    ) -> None:
        self.providers = list(providers or [])
        self.per_window = per_window
        self._cache: dict[str, tuple[str, list[dict[str, object]]]] = {}
        # Provider calls per owner inside the sliding window. Cached answers
        # do not count because they do not reach a provider.
        self._calls: dict[str, list[float]] = {}
        # A provider that rate limited us or asked for a human check is
        # skipped until this time.
        self._cooldown: dict[str, float] = {}
        self._clock = clock
        self._lock = threading.Lock()

    def names(self) -> list[str]:
        return [p.name for p in self.providers]

    def status(self) -> list[dict[str, object]]:
        now = self._clock()
        with self._lock:
            return [{"provider": p.name,
                     "cooldown_s": max(0, round(self._cooldown.get(p.name, 0.0) - now))}
                    for p in self.providers]

    def search(self, query: str, *, owner_id: str, limit: int = 5) -> dict[str, object]:
        cleaned = " ".join(query.split())
        if not cleaned:
            raise WebError("empty_query", "a search query is required", 400)
        if not self.providers:
            raise WebError(
                "search_not_configured",
                "No search provider is configured. No result is returned.",
            )
        key = f"{limit}:{cleaned}"
        with self._lock:
            if key in self._cache:
                name, cached = self._cache[key]
                return {"provider": name, "cached": True, "hits": cached}
            now = self._clock()
            recent = [t for t in self._calls.get(owner_id, []) if now - t < WINDOW_SECONDS]
            if len(recent) >= self.per_window:
                self._calls[owner_id] = recent
                wait = int(WINDOW_SECONDS - (now - recent[0])) + 1
                raise SearchProviderError(
                    "rate_limited",
                    f"search rate limit reached ({self.per_window} searches an hour); "
                    f"retry in {wait}s", 429, float(wait))
            recent.append(now)
            self._calls[owner_id] = recent
        skipped: list[dict[str, object]] = []
        errors: list[SearchProviderError | WebError] = []
        empty_from: str | None = None
        for provider in self.providers:
            now = self._clock()
            with self._lock:
                until = self._cooldown.get(provider.name, 0.0)
            if until > now:
                skipped.append({"provider": provider.name, "code": "cooling_down",
                                "retry_in_s": round(until - now)})
                continue
            try:
                hits = provider.search(cleaned, limit=limit)
            except WebError as exc:
                errors.append(exc)
                skipped.append({"provider": provider.name, "code": exc.code})
                wait = getattr(exc, "retry_after", None)
                if exc.code in ("search_rate_limited", "search_blocked"):
                    wait = min(MAX_COOLDOWN_S, wait if wait is not None else DEFAULT_COOLDOWN_S)
                    with self._lock:
                        self._cooldown[provider.name] = self._clock() + wait
                continue
            if not hits and provider is not self.providers[-1]:
                # An empty answer is an answer; a later provider may still find more.
                skipped.append({"provider": provider.name, "code": "no_hits"})
                empty_from = empty_from or provider.name
                continue
            return self._answer(key, provider.name, hits, skipped)
        if empty_from is not None:
            return self._answer(key, empty_from, [], skipped)
        raise _all_failed(errors, skipped, len(self.providers))

    def _answer(self, key: str, name: str, hits: list[dict[str, object]],
                skipped: list[dict[str, object]]) -> dict[str, object]:
        with self._lock:
            if len(self._cache) >= 32:
                self._cache.clear()
            self._cache[key] = (name, hits)
        return {"provider": name, "cached": False, "hits": hits, "fallback": skipped or None}


def _all_failed(errors: list[SearchProviderError | WebError], skipped: list[dict[str, object]],
                n: int) -> WebError:
    if n == 1 and errors:
        return errors[0]
    waits = [s["retry_in_s"] for s in skipped if s["code"] == "cooling_down"]
    waits += [getattr(e, "retry_after", None) or DEFAULT_COOLDOWN_S for e in errors
              if e.code in ("search_rate_limited", "search_blocked")]
    tried = ", ".join(f"{s['provider']} ({s['code']})" for s in skipped)
    if waits and len(waits) == n:
        wait = float(min(waits))  # type: ignore[type-var]
        return SearchProviderError("search_rate_limited",
                                   f"every search provider is rate limited: {tried}; "
                                   f"retry in {int(wait)}s", 429, wait)
    return SearchProviderError("search_failed", f"every search provider failed: {tried}", 502)


def build_router(
    brave_key: str | None = None,
    keyless: Sequence[str] = (),
    *,
    per_window: int = SEARCHES_PER_WINDOW,
    wikipedia_lang: str = "en",
    client_factory: Callable[[], httpx.Client] | None = None,
) -> SearchRouter:
    """Brave first when a key is set, then the keyless providers in order."""
    unknown = [k for k in keyless if k not in KEYLESS]
    if unknown:
        raise ValueError(f"unknown search provider: {', '.join(unknown)}")
    if not brave_key and not keyless:
        return SearchRouter([], per_window=per_window)
    client = client_factory() if client_factory else httpx.Client(
        timeout=8.0, follow_redirects=False)
    providers: list[SearchProvider] = []
    if brave_key:
        providers.append(BraveSearch(brave_key, client))
    for name in dict.fromkeys(keyless):
        if name == "duckduckgo":
            providers.append(DuckDuckGoLite(client))
        elif name == "wikipedia":
            providers.append(WikipediaSearch(client, wikipedia_lang))
        else:
            providers.append(OpenAlexSearch(client))
    return SearchRouter(providers, per_window=per_window)


def router_from_key(
    api_key: str | None,
    client_factory: Callable[[], httpx.Client] | None = None,
) -> SearchRouter:
    return build_router(api_key, (), client_factory=client_factory)
