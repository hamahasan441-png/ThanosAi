"""Web engine wiring. Search uses Brave when its key is set and the keyless
providers named in THANOS_WEB_SEARCH_PROVIDERS; with neither it stays empty."""

from __future__ import annotations

from ai.web.fetch import fetch_page
from ai.web.research import ResearchStore
from ai.web.search import SearchRouter, build_router
from app.config.settings import Settings


def keyless_providers(settings: Settings) -> tuple[str, ...]:
    return tuple(p.strip() for p in settings.web_search_providers.split(",") if p.strip())


def brave_key(settings: Settings) -> str | None:
    if settings.brave_search_api_key is None:
        return None
    return settings.brave_search_api_key.get_secret_value().strip() or None


def search_configured(settings: Settings) -> bool:
    return bool(brave_key(settings) or keyless_providers(settings))


def build_search(settings: Settings) -> SearchRouter:
    return build_router(brave_key(settings), keyless_providers(settings),
                        per_window=settings.web_search_per_hour,
                        wikipedia_lang=settings.web_search_wikipedia_lang)


def build_research(settings: Settings, *, persist: bool = True) -> ResearchStore:
    """The worker's copy keeps research in memory (``persist=False``)."""
    state = settings.web_state_path if persist else None
    return ResearchStore(build_search(settings), fetch_page, state)
