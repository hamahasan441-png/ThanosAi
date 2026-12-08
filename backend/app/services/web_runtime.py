"""Web engine wiring. Search stays empty unless THANOS_BRAVE_SEARCH_API_KEY is set."""

from __future__ import annotations

from ai.web.fetch import fetch_page
from ai.web.research import ResearchStore
from ai.web.search import router_from_key
from app.config.settings import Settings


def build_research(settings: Settings) -> ResearchStore:
    key = None
    if settings.brave_search_api_key is not None:
        key = settings.brave_search_api_key.get_secret_value()
    return ResearchStore(router_from_key(key), fetch_page, settings.web_state_path)
