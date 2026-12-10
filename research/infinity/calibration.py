"""THANOS Infinity M9: resumable calibration of the verification battery.

A calibration run executes the adversarial scenarios of
``research.infinity.controls`` one at a time and writes each scenario's
result as an immutable ``calibration`` record. A run interrupted at any
point resumes at the first scenario without a record; the summary is a
``calibration_report`` record. Synthetic series only: the records measure
the false-positive rate and power of the pipeline, never a market.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from research.amqi_x.knowledge import KnowledgeStore, RecordRow, _record, digest
from research.infinity import controls

CODE_VERSION = "infinity-calibrate-1"
SOURCE = "infinity.calibrate"
MAX_SEEDS = 50
MAX_ROWS = 50_000


class CalibrationError(ValueError):
    pass


@dataclass(frozen=True)
class CalibrationConfig:
    scenarios: tuple[str, ...] = field(default_factory=lambda: tuple(controls.SCENARIOS))
    seeds: int = 10
    n: int = 6000
    alpha: float = 0.05
    permutations: int = 99
    base_seed: int = 0

    def check(self) -> None:
        unknown = [s for s in self.scenarios if s not in controls.ALL_SCENARIOS]
        if unknown or not self.scenarios:
            raise CalibrationError(
                f"unknown scenarios {unknown}; use {list(controls.ALL_SCENARIOS)}"
            )
        if not 3 <= self.seeds <= MAX_SEEDS:
            raise CalibrationError(f"seeds must be 3..{MAX_SEEDS}")
        if not 1500 <= self.n <= MAX_ROWS:
            raise CalibrationError(f"n must be 1500..{MAX_ROWS}")
        if not 0 < self.alpha < 0.5:
            raise CalibrationError("alpha must be in (0, 0.5)")
        if not 29 <= self.permutations <= 999:
            raise CalibrationError("permutations must be 29..999")

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["scenarios"] = list(self.scenarios)
        return d


def _find(store: KnowledgeStore, kind: str, config: dict[str, Any]) -> dict[str, Any] | None:
    h = digest({"kind": kind, "config": config, "code": CODE_VERSION})
    with Session(store.engine) as s:
        r = s.scalars(
            select(RecordRow).where(RecordRow.kind == kind, RecordRow.config_hash == h)
        ).first()
        return None if r is None else _record(r)


def _common(run_id: str) -> dict[str, Any]:
    return {
        "source": SOURCE,
        "dataset": f"synthetic:calibration:{run_id}",
        "instrument": "SYNTHETIC",
        "timeframe": "H1",
        "series": "synthetic",
        "data_end": 0,
        "code_version": CODE_VERSION,
    }


class Calibration:
    def __init__(self, store: KnowledgeStore) -> None:
        self.store = store

    def report(self, run_id: str) -> dict[str, Any] | None:
        return _find(self.store, "calibration_report", {"run": run_id})

    def scenario_records(self, run_id: str, cfg: CalibrationConfig) -> dict[str, dict[str, Any]]:
        out = {}
        for name in cfg.scenarios:
            r = _find(self.store, "calibration", {"run": run_id, "scenario": name})
            if r is not None:
                out[name] = r
        return out

    def step(
        self,
        run_id: str,
        cfg: CalibrationConfig,
        *,
        budget_seconds: float = 60.0,
        actor: str = "system",
        stop: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Run the next scenarios until the budget is spent (at least one per
        call); write the report when every scenario has a record."""
        cfg.check()
        rep = self.report(run_id)
        if rep is not None:
            return {"done": True, "run_id": run_id, "report": rep}
        done = self.scenario_records(run_id, cfg)
        started = time.monotonic()
        ran = 0
        for name in cfg.scenarios:
            if name in done:
                continue
            if stop is not None and stop():
                break
            # At least one scenario per call, so a resumed run always progresses.
            if ran and time.monotonic() - started > budget_seconds:
                break
            ran += 1
            res = controls.run_scenario(name, seeds=cfg.seeds, n=cfg.n, alpha=cfg.alpha,
                                        permutations=cfg.permutations, base_seed=cfg.base_seed)
            done[name] = self.store.add(
                kind="calibration",
                **_common(run_id),
                config={"run": run_id, "scenario": name},
                evidence_grade="not_graded",
                confidence={"passed": res["passed"]},
                limitations=["synthetic calibration material, not market evidence",
                             f"{cfg.seeds} seeds of {cfg.n} rows"],
                title=f"calibration {name}: {'passed' if res['passed'] else 'FAILED'}",
                payload={"epistemic": "observation", "run_id": run_id, "actor": actor[:120],
                         "config": cfg.as_dict(), **res},
            )
        if all(s in done for s in cfg.scenarios):
            return {"done": True, "run_id": run_id, "report": self._finish(run_id, cfg, done,
                                                                           actor)}
        return {"done": False, "run_id": run_id,
                "scenarios_done": [s for s in cfg.scenarios if s in done],
                "next_scenario": next(s for s in cfg.scenarios if s not in done)}

    def _finish(self, run_id: str, cfg: CalibrationConfig, done: dict[str, dict[str, Any]],
                actor: str) -> dict[str, Any]:
        rows = []
        for name in cfg.scenarios:
            p = done[name]["payload"]
            rows.append({"scenario": name, "passed": p["passed"], "checks": p["checks"],
                         "record_id": done[name]["record_id"], "seconds": p["seconds"]})
        passed = all(r["passed"] for r in rows)
        return self.store.add(
            kind="calibration_report",
            **_common(run_id),
            config={"run": run_id},
            evidence_grade="not_graded",
            confidence={"passed": passed},
            limitations=["synthetic calibration material, not market evidence",
                         "power is measured at the planted effect sizes only"],
            title=f"calibration run {run_id}: {'passed' if passed else 'FAILED'}",
            payload={"epistemic": "observation", "run_id": run_id, "actor": actor[:120],
                     "config": cfg.as_dict(), "passed": passed, "scenarios": rows,
                     "rules": {"power_floor": controls.POWER_FLOOR,
                               "false_positive_tail": controls.FPR_TAIL, "alpha": cfg.alpha}},
            parents=[(done[n]["record_id"], "derived_from") for n in cfg.scenarios],
        )

    def progress(self, run_id: str, cfg: CalibrationConfig) -> dict[str, Any]:
        done = self.scenario_records(run_id, cfg)
        rep = self.report(run_id)
        return {"run_id": run_id, "done": rep is not None,
                "scenarios": [{"scenario": s, "done": s in done,
                               "passed": done[s]["payload"]["passed"] if s in done else None}
                              for s in cfg.scenarios],
                "report_id": rep["record_id"] if rep else None,
                "passed": rep["payload"]["passed"] if rep else None}

    def reports(self, limit: int = 50) -> list[dict[str, Any]]:
        return [r for r in self.store.records(kind="calibration_report", limit=limit)
                if r["source"] == SOURCE]
