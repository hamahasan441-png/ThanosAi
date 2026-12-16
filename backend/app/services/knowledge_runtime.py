"""Runtime for the market-science knowledge base (master prompt sections 3, 4, 10).

The knowledge base is a file-backed append-only JSON-lines log, so it needs
no database migration. ``THANOS_KNOWLEDGE_PATH`` is the file path. Unset
leaves document storage ``not_configured``; the read-only catalogue, the
fundamentals point-in-time check and the reasoning engine are pure and keep
working without a file.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config.settings import Settings
from research.knowledge.documents import KnowledgeBase


@dataclass
class KnowledgeRuntime:
    path: str | None = None
    base: KnowledgeBase | None = None


def build_knowledge(settings: Settings) -> KnowledgeRuntime:
    path = settings.knowledge_path
    return KnowledgeRuntime(path=path, base=KnowledgeBase(path) if path else None)
