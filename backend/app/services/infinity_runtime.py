"""THANOS Infinity wiring.

Infinity uses the AMQI X knowledge store (records, lineage, trials,
decisions, negative knowledge) and the Phase 08 dataset store, so it is
configured exactly when AMQI X is. A discovery cycle runs in the Phase 10
worker as the built-in workflow ``infinity.cycle``: one call, bounded by
THANOS_INFINITY_CYCLE_SECONDS. A retried call does not repeat work, because
questions answered by an earlier call are skipped.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.config.settings import Settings
from app.services.amqi_runtime import AmqiRuntime
from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.datasets import DatasetStore
from research.infinity.engine import CycleConfig, Dataset, run_cycle

STEP_TIMEOUT_S = 120.0

CYCLE_WORKFLOW: dict[str, Any] = {
    "id": "infinity.cycle",
    "name": "THANOS Infinity discovery cycle",
    "description": "Built in. One bounded discovery cycle: questions, experiments, "
    "replication on other datasets, knowledge-graph and meta-research records.",
    "input_schema": {
        "datasets": {"type": "array", "description": "dataset_id@version; first is home"},
        "max_questions": {"type": "integer"},
        "seed": {"type": "integer"},
    },
    "steps": [
        {
            "id": "cycle",
            "type": "task",
            "task": "infinity.cycle.run",
            "inputs": {
                "datasets": "$input.datasets",
                "max_questions": "$input.max_questions",
                "seed": "$input.seed",
            },
            "timeout_s": STEP_TIMEOUT_S,
            "retry": {"max_attempts": 2, "retry_on": ["timeout", "database", "worker_lost"]},
        }
    ],
    "outputs": {"cycle": "$steps.cycle.output"},
    "timeout_s": STEP_TIMEOUT_S * 2,
}


@dataclass
class InfinityRuntime:
    store: KnowledgeStore
    datasets: DatasetStore
    cycle_seconds: float
    max_rows: int

    def resolve(self, wanted: list[str]) -> list[Dataset]:
        rows = {
            f"{d['dataset_id']}@{d['version']}": d
            for d in self.datasets.list()
            if d.get("accepted", True)
        }
        missing = [w for w in wanted if w not in rows]
        if missing:
            raise ValueError(f"datasets not stored or not accepted: {missing}")
        out = []
        for w in wanted:
            d = rows[w]
            bars = self.datasets.load(d["dataset_id"], d["version"])
            out.append(Dataset(d["dataset_id"], d["version"], bars))
        return out

    def cycle(self, datasets: list[str], *, max_questions: int, seed: int) -> dict[str, Any]:
        if not 1 <= len(datasets) <= 6:
            raise ValueError("a cycle takes 1 to 6 datasets")
        if not 1 <= max_questions <= 12:
            raise ValueError("max_questions must be 1..12")
        cfg = CycleConfig(
            max_seconds=self.cycle_seconds,
            max_questions=max_questions,
            max_rows=self.max_rows,
            seed=seed,
            gp_seconds=1.0,
        )
        return run_cycle(self.store, self.resolve(datasets), cfg)


def build_infinity(settings: Settings, amqi: AmqiRuntime | None) -> InfinityRuntime | None:
    if amqi is None:
        return None
    return InfinityRuntime(
        store=amqi.store,
        datasets=amqi.datasets,
        cycle_seconds=settings.infinity_cycle_seconds,
        max_rows=settings.infinity_max_rows,
    )


def ensure_workflows(engine: Any) -> None:
    from ai.workflows.engine import EngineError

    spec = CYCLE_WORKFLOW
    try:
        engine.get_workflow(spec["id"])
    except EngineError:
        try:
            engine.create_workflow(spec, actor="system:infinity")
            return
        except EngineError as exc:
            if exc.code != "workflow_exists":
                raise
    engine.update_workflow(spec["id"], spec, actor="system:infinity")
