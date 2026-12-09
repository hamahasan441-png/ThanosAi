"""Discovery and chart-intelligence wiring.

No THANOS_RESEARCH_DATA_PATH means not_configured. Phase 08 and Phase 09
share one dataset store and one research database: ``IntelligenceStore``
extends ``ResearchStore`` with the Phase 09 tables.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.config.settings import Settings
from research.discovery.datasets import DatasetStore
from research.discovery.engine import DiscoveryEngine, Limits
from research.intelligence.memory import IntelligenceStore
from research.intelligence.orchestrator import Limits as JobLimits
from research.intelligence.orchestrator import Orchestrator


@dataclass
class DiscoveryRuntime:
    datasets: DatasetStore
    store: IntelligenceStore
    engine: DiscoveryEngine
    max_bars: int
    intelligence: Orchestrator


def build_discovery(settings: Settings) -> DiscoveryRuntime | None:
    if not settings.research_data_path:
        return None
    root = Path(settings.research_data_path)
    root.mkdir(parents=True, exist_ok=True)
    url = settings.research_url or f"sqlite:///{root / 'research.db'}"
    datasets = DatasetStore(root / "datasets")
    store = IntelligenceStore(url)
    limits = Limits(max_bars=settings.research_max_bars, parallel=settings.research_parallel)
    jobs = JobLimits(
        max_workers=settings.research_max_jobs,
        max_bars=settings.research_max_bars,
        max_job_seconds=float(settings.research_job_seconds),
        max_rss_mb=settings.research_max_rss_mb,
    )
    return DiscoveryRuntime(
        datasets,
        store,
        DiscoveryEngine(datasets, store, limits),
        settings.research_max_bars,
        Orchestrator(datasets, store, jobs, data_root=root),
    )
