"""Discovery engine wiring. No THANOS_RESEARCH_DATA_PATH means not_configured."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.config.settings import Settings
from research.discovery.datasets import DatasetStore
from research.discovery.engine import DiscoveryEngine, Limits
from research.discovery.store import ResearchStore


@dataclass
class DiscoveryRuntime:
    datasets: DatasetStore
    store: ResearchStore
    engine: DiscoveryEngine
    max_bars: int


def build_discovery(settings: Settings) -> DiscoveryRuntime | None:
    if not settings.research_data_path:
        return None
    root = Path(settings.research_data_path)
    root.mkdir(parents=True, exist_ok=True)
    url = settings.research_url or f"sqlite:///{root / 'research.db'}"
    datasets = DatasetStore(root / "datasets")
    store = ResearchStore(url)
    limits = Limits(max_bars=settings.research_max_bars, parallel=settings.research_parallel)
    return DiscoveryRuntime(
        datasets, store, DiscoveryEngine(datasets, store, limits), settings.research_max_bars
    )
