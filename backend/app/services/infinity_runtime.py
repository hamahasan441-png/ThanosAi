"""THANOS Infinity wiring.

Infinity uses the AMQI X knowledge store (records, lineage, trials,
decisions, negative knowledge) and the Phase 08 dataset store, so it is
configured exactly when AMQI X is. A discovery cycle runs in the Phase 10
worker as the built-in workflow ``infinity.cycle``: one call, bounded by
THANOS_INFINITY_CYCLE_SECONDS. A retried call does not repeat work, because
questions answered by an earlier call are skipped.

M9 adds two resumable workflows. ``infinity.verify`` runs the verification
stages of one finding and ``infinity.calibrate`` runs the adversarial
calibration battery. Each worker call runs stages for at most
THANOS_INFINITY_VERIFY_STAGE_SECONDS and writes every finished stage as an
immutable record, so a retried, paused or recovered execution continues at
the first stage without a record. Pause, resume and cancel are the Phase 10
execution controls.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.config.settings import Settings
from app.services.amqi_runtime import AmqiRuntime
from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars
from research.discovery.datasets import DatasetStore
from research.infinity.calibration import Calibration, CalibrationConfig
from research.infinity.engine import CycleConfig, Dataset, run_cycle
from research.infinity.holdout import HoldoutRegistry
from research.infinity.verification import Verifier, VerifyConfig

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



def _poll_workflow(wid: str, name: str, task: str, inputs: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": wid,
        "name": name,
        "description": "Built in (Infinity M9). Resumable: every finished stage is an "
        "immutable record and a later call continues at the next one.",
        "input_schema": {k: {"type": t} for k, t in inputs.items()},
        "steps": [
            {
                "id": "run",
                "type": "task",
                "task": task,
                "inputs": {k: f"$input.{k}" for k in inputs},
                "timeout_s": STEP_TIMEOUT_S,
                "retry": {"max_attempts": 3, "retry_on": ["timeout", "database", "worker_lost"]},
            }
        ],
        "outputs": {"result": "$steps.run.output"},
        "timeout_s": STEP_TIMEOUT_S,
    }


VERIFY_WORKFLOW = _poll_workflow(
    "infinity.verify",
    "THANOS Infinity verification",
    "infinity.verify.run",
    {"run_id": "string", "record_id": "string", "config": "object"},
)
CALIBRATE_WORKFLOW = _poll_workflow(
    "infinity.calibrate",
    "THANOS Infinity calibration battery",
    "infinity.calibration.run",
    {"run_id": "string", "config": "object"},
)
WORKFLOWS = (CYCLE_WORKFLOW, VERIFY_WORKFLOW, CALIBRATE_WORKFLOW)


@dataclass
class InfinityRuntime:
    store: KnowledgeStore
    datasets: DatasetStore
    cycle_seconds: float
    max_rows: int
    stage_seconds: float = 45.0

    def load(self, dataset_id: str, version: str) -> Bars:
        return self.datasets.load(dataset_id, version)

    def verifier(self) -> Verifier:
        return Verifier(self.store, self.load, experiments=getattr(self.store, "negative", None))

    def holdouts(self) -> HoldoutRegistry:
        return HoldoutRegistry(self.store)

    def calibration(self) -> Calibration:
        return Calibration(self.store)

    def verify_config(self, raw: dict[str, Any] | None) -> VerifyConfig:
        raw = dict(raw or {})
        if raw.get("max_rows") is None:
            raw["max_rows"] = self.max_rows
        cfg = VerifyConfig(**raw)
        cfg.check()
        if cfg.max_rows is not None and cfg.max_rows > self.max_rows:
            raise ValueError(f"max_rows above the configured limit {self.max_rows}")
        return cfg

    @staticmethod
    def calibration_config(raw: dict[str, Any] | None) -> CalibrationConfig:
        raw = dict(raw or {})
        if "scenarios" in raw and raw["scenarios"] is not None:
            raw["scenarios"] = tuple(raw["scenarios"])
        else:
            raw.pop("scenarios", None)
        cfg = CalibrationConfig(**raw)
        cfg.check()
        return cfg

    def verify_step(self, run_id: str, record_id: str, raw: dict[str, Any],
                    actor: str = "system:infinity") -> dict[str, Any]:
        return self.verifier().step(run_id, record_id, self.verify_config(raw),
                                    budget_seconds=self.stage_seconds, actor=actor)

    def calibration_step(self, run_id: str, raw: dict[str, Any],
                         actor: str = "system:infinity") -> dict[str, Any]:
        return self.calibration().step(run_id, self.calibration_config(raw),
                                       budget_seconds=self.stage_seconds, actor=actor)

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
        stage_seconds=settings.infinity_verify_stage_seconds,
    )


def ensure_workflows(engine: Any) -> None:
    from ai.workflows.engine import EngineError

    for spec in WORKFLOWS:
        try:
            engine.get_workflow(spec["id"])
        except EngineError:
            try:
                engine.create_workflow(spec, actor="system:infinity")
                continue
            except EngineError as exc:
                if exc.code != "workflow_exists":
                    raise
        engine.update_workflow(spec["id"], spec, actor="system:infinity")
