"""Quantitative research lab wiring (Phase 11).

The lab needs THANOS_RESEARCH_DATA_PATH (the Phase 08 dataset store) and
uses the research database. Acquisitions and experiment runs are executed
by the Phase 10 worker through the built-in workflows ``quant.acquire`` and
``quant.experiment``; the API only creates records and starts workflows.
Live feeds (M19) are polled by ``quant.follow``, fired by one interval
schedule per feed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config.settings import Settings
from app.services.discovery_runtime import DiscoveryRuntime
from research.discovery.datasets import DatasetStore
from research.quant.acquisition import AcquisitionLimits, AcquisitionService
from research.quant.experiments import ExperimentLimits, ExperimentService
from research.quant.feeds import FeedService
from research.quant.providers import Provider, default_providers
from research.quant.store import QuantStore
from research.quant.testbench import TestBench

# Each worker call does up to quant_batch_seconds of work, then returns
# Pending; the step timeout below caps one call, the task timeout the total.
STEP_TIMEOUT_S = 120.0

ACQUIRE_WORKFLOW: dict[str, Any] = {
    "id": "quant.acquire",
    "name": "Quant data acquisition",
    "description": "Built in (Phase 11). Fetches, checkpoints and registers one acquisition.",
    "input_schema": {"acquisition_id": {"type": "string", "max_length": 40}},
    "steps": [
        {
            "id": "acquire",
            "type": "task",
            "task": "market_data.acquire",
            "inputs": {"acquisition_id": "$input.acquisition_id"},
            "timeout_s": STEP_TIMEOUT_S,
            "retry": {
                "max_attempts": 3,
                "retry_on": ["connection", "timeout", "unavailable", "database", "worker_lost"],
            },
        }
    ],
    "outputs": {"acquisition": "$steps.acquire.output"},
    "timeout_s": STEP_TIMEOUT_S,
}

EXPERIMENT_WORKFLOW: dict[str, Any] = {
    "id": "quant.experiment",
    "name": "Quant experiment run",
    "description": "Built in (Phase 11). Runs one experiment run through the discovery engine.",
    "input_schema": {"run_id": {"type": "string", "max_length": 40}},
    "steps": [
        {
            "id": "run",
            "type": "task",
            "task": "quant.experiment.run",
            "inputs": {"run_id": "$input.run_id"},
            "timeout_s": STEP_TIMEOUT_S,
            "retry": {
                "max_attempts": 3,
                "retry_on": ["timeout", "database", "worker_lost"],
            },
        }
    ],
    "outputs": {"run": "$steps.run.output"},
    "timeout_s": STEP_TIMEOUT_S,
}


FOLLOW_WORKFLOW: dict[str, Any] = {
    "id": "quant.follow",
    "name": "Quant live feed poll",
    "description": (
        "Built in (M19). Records a feed's newest closed bars as a checkpointed segment, "
        "writes its gaps, and registers a snapshot when one is due."
    ),
    "input_schema": {"feed_id": {"type": "string", "max_length": 40}},
    "steps": [
        {
            "id": "follow",
            "type": "task",
            "task": "market_data.follow",
            "inputs": {"feed_id": "$input.feed_id"},
            "timeout_s": STEP_TIMEOUT_S,
            "retry": {
                "max_attempts": 3,
                "retry_on": ["connection", "timeout", "unavailable", "database", "worker_lost"],
            },
        }
    ],
    "outputs": {"feed": "$steps.follow.output"},
    "timeout_s": STEP_TIMEOUT_S,
}


TEST_WORKFLOW: dict[str, Any] = {
    "id": "quant.test",
    "name": "Quant test bench",
    "description": (
        "Built in (Master Plan v1 WP2). Resolves the source, acquires and registers data, "
        "runs the Phase 08 backtester on a named strategy and writes one immutable, hashed "
        "test report. A data-only request writes a data report with no PnL."
    ),
    "input_schema": {"test_id": {"type": "string", "max_length": 40}},
    "steps": [
        {
            "id": "test",
            "type": "task",
            "task": "quant.test.run",
            "inputs": {"test_id": "$input.test_id"},
            "timeout_s": STEP_TIMEOUT_S,
            "retry": {
                "max_attempts": 3,
                "retry_on": ["connection", "timeout", "unavailable", "database", "worker_lost"],
            },
        }
    ],
    "outputs": {"test": "$steps.test.output"},
    "timeout_s": STEP_TIMEOUT_S,
}


@dataclass
class QuantRuntime:
    store: QuantStore
    datasets: DatasetStore
    providers: dict[str, Provider]
    acquisitions: AcquisitionService
    experiments: ExperimentService
    batch_seconds: float
    import_configured: bool
    feeds: FeedService
    tests: TestBench


def build_quant(settings: Settings, discovery: DiscoveryRuntime | None) -> QuantRuntime | None:
    if discovery is None or not settings.research_data_path:
        return None
    root = Path(settings.research_data_path)
    url = settings.research_url or f"sqlite:///{root / 'research.db'}"
    # Like the Phase 08/09 research store, tables are created when missing;
    # PostgreSQL deployments also have them from Alembic 0006_quant.
    store = QuantStore(url, create=True)
    providers = default_providers(settings.quant_import_path)
    acq = AcquisitionService(
        store,
        discovery.datasets,
        root / "quant",
        providers,
        AcquisitionLimits(
            max_concurrent=settings.quant_max_acquisitions,
            max_bars=settings.quant_max_bars,
            max_raw_bytes=settings.quant_raw_max_mb * 1024 * 1024,
            batch_seconds=settings.quant_batch_seconds,
        ),
    )
    exp = ExperimentService(
        store,
        discovery.datasets,
        ExperimentLimits(
            max_concurrent_runs=settings.quant_max_runs,
            max_bars_per_dataset=settings.quant_max_bars,
            batch_seconds=settings.quant_batch_seconds,
        ),
        ledger=discovery.store,
    )
    feeds = FeedService(store, discovery.datasets, acq)
    tests = TestBench(
        store,
        discovery.datasets,
        providers,
        acq,
        batch_seconds=settings.quant_batch_seconds,
    )
    return QuantRuntime(
        store,
        discovery.datasets,
        providers,
        acq,
        exp,
        settings.quant_batch_seconds,
        bool(settings.quant_import_path),
        feeds,
        tests,
    )


def ensure_workflows(engine: Any) -> None:
    """Create or update the built-in definitions; an unchanged one is left alone."""
    from ai.workflows.engine import EngineError

    for spec in (ACQUIRE_WORKFLOW, EXPERIMENT_WORKFLOW, FOLLOW_WORKFLOW, TEST_WORKFLOW):
        try:
            engine.get_workflow(spec["id"])
        except EngineError:
            try:
                engine.create_workflow(spec, actor="system:quant")
                continue
            except EngineError as exc:
                if exc.code != "workflow_exists":
                    raise
        engine.update_workflow(spec["id"], spec, actor="system:quant")
