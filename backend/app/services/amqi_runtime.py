"""AMQI X wiring (Phase 12).

AMQI X reuses the Phase 08 dataset store and the research database (its own
``amqi_*`` tables next to the Phase 08/09/11 ones). Negative knowledge is
written to the Phase 08 table through the discovery store. Research
programs run in the Phase 10 worker through the built-in workflow
``amqi.program``; the API creates programs and starts workflows.

No model provider is needed for any of it. The mode settings only decide
whether ``POST /amqi/narrate`` may describe a stored record with the
provider and model the user selected.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config.settings import Settings
from app.services.discovery_runtime import DiscoveryRuntime
from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars
from research.discovery.datasets import DatasetStore

STEP_TIMEOUT_S = 120.0

PROGRAM_WORKFLOW: dict[str, Any] = {
    "id": "amqi.program",
    "name": "AMQI X research program",
    "description": "Built in (Phase 12). Runs one AMQI X research program study by study.",
    "input_schema": {"program_id": {"type": "string", "max_length": 40}},
    "steps": [
        {
            "id": "research",
            "type": "task",
            "task": "amqi.research.run",
            "inputs": {"program_id": "$input.program_id"},
            "timeout_s": STEP_TIMEOUT_S,
            "retry": {
                "max_attempts": 3,
                "retry_on": ["timeout", "database", "worker_lost"],
            },
        }
    ],
    "outputs": {"program": "$steps.research.output"},
    "timeout_s": STEP_TIMEOUT_S,
}


@dataclass
class AmqiRuntime:
    store: KnowledgeStore
    datasets: DatasetStore
    mode: str
    provider: str | None
    model: str | None
    max_programs: int
    max_studies: int
    batch_seconds: float
    max_bars: int

    def load(self, dataset_id: str, version: str) -> Bars:
        bars = self.datasets.load(dataset_id, version)
        if len(bars) > self.max_bars:
            # The most recent bars; the cut is recorded in the bars' metadata.
            bars = bars.slice(len(bars) - self.max_bars, len(bars))
            bars.meta = {**bars.meta, "truncated_to": self.max_bars}
        return bars

    def others(self, item: dict[str, Any]) -> list[Bars]:
        """Other accepted datasets on the same timeframe, for cross-market and
        causal studies. Selection is the program's dataset list only."""
        program_sets = set(item.get("program_datasets") or [])
        rows = [d for d in self.datasets.list() if d.get("accepted", True)]
        me = next(
            (
                d
                for d in rows
                if d["dataset_id"] == item.get("dataset_id") and d["version"] == item.get("version")
            ),
            None,
        )
        if me is None:
            return []
        out = []
        for d in rows:
            key = f"{d['dataset_id']}@{d['version']}"
            if d is me or d["timeframe"] != me["timeframe"] or d["instrument"] == me["instrument"]:
                continue
            if program_sets and key not in program_sets:
                continue
            out.append(self.load(d["dataset_id"], d["version"]))
            if len(out) >= 3:
                break
        return out


def build_amqi(settings: Settings, discovery: DiscoveryRuntime | None) -> AmqiRuntime | None:
    if discovery is None or not settings.research_data_path:
        return None
    root = Path(settings.research_data_path)
    url = settings.research_url or f"sqlite:///{root / 'research.db'}"
    # Tables are created when missing, like the other research stores;
    # PostgreSQL deployments also have them from Alembic 0007_amqi.
    store = KnowledgeStore(url, negative=discovery.store, create=True)
    return AmqiRuntime(
        store=store,
        datasets=discovery.datasets,
        mode=settings.amqi_mode,
        provider=settings.amqi_provider,
        model=settings.amqi_model,
        max_programs=settings.amqi_max_programs,
        max_studies=settings.amqi_max_studies,
        batch_seconds=settings.amqi_batch_seconds,
        max_bars=min(settings.research_max_bars, 200_000),
    )


def ensure_workflows(engine: Any) -> None:
    from ai.workflows.engine import EngineError

    spec = PROGRAM_WORKFLOW
    try:
        engine.get_workflow(spec["id"])
    except EngineError:
        try:
            engine.create_workflow(spec, actor="system:amqi")
            return
        except EngineError as exc:
            if exc.code != "workflow_exists":
                raise
    engine.update_workflow(spec["id"], spec, actor="system:amqi")
