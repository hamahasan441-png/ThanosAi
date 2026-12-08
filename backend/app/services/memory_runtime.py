"""Memory engine wiring. Unset THANOS_MEMORY_URL leaves the store unconfigured."""

from __future__ import annotations

from ai.memory.engine import MemoryEngine
from app.config.settings import Settings


def build_memory(settings: Settings) -> MemoryEngine | None:
    if not settings.memory_url:
        return None
    return MemoryEngine(settings.memory_url)
