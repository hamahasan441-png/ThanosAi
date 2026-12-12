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

M12 adds the Idea & Hypothesis Lab (``idea_runtime``): the governed council
runs as the resumable workflow ``infinity.idea_review`` and the provider
benchmark as ``infinity.provider_benchmark``. An approved research proposal
starts ``infinity.cycle``.

M16 adds self-improvement proposals (``research.infinity.improve``). The
regression gate of one proposal runs as ``infinity.improvement`` in the
Docker sandbox (``THANOS_IMPROVEMENT_SANDBOX_IMAGE``); with no reachable
daemon or image it is recorded as blocked. The source checkout
(``THANOS_IMPROVEMENT_SOURCE_PATH``) is only read.
"""

from __future__ import annotations

import hashlib
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai.compute import isolation as iso
from ai.compute.pool import shared_pool
from ai.compute.quota import QuotaPolicy, admit, usage_of
from ai.compute.resources import ResourceRequest, host_capacity
from ai.engineering.sandbox import DisabledRunner, DockerRunner, Limits, WorkspaceManager
from app.config.settings import Settings
from app.services.amqi_runtime import AmqiRuntime
from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars
from research.discovery.datasets import DatasetStore
from research.infinity import improve as im
from research.infinity import program as pg
from research.infinity import strategy_dna as sd
from research.infinity import templates as tp
from research.infinity.calibration import Calibration, CalibrationConfig
from research.infinity.engine import KINDS, CycleCompute, CycleConfig, Dataset, run_cycle
from research.infinity.holdout import HoldoutRegistry
from research.infinity.template_verify import TemplateVerifier, is_template_record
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
        "kinds": {"type": "array", "required": False,
                  "description": "question kinds; absent = the default set"},
        "cross_sources": {"type": "array", "required": False,
                          "description": "dataset_id@version of other instruments for "
                          "cross_asset questions"},
        # M14: model templates the template kind offers (absent = all testable).
        "templates": {"type": "array", "required": False},
        # M13: how experiments run, and the admission ledger (who started the
        # cycle, the CPU seconds it was charged, the admission key).
        "parallelism": {"type": "integer", "required": False},
        "isolation": {"type": "string", "required": False, "enum": ["none", "process"]},
        "principal": {"type": "string", "required": False, "max_length": 200},
        "charge_cpu_s": {"type": "number", "required": False},
        "admission": {"type": "string", "required": False, "max_length": 64},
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
                "kinds": "$input.kinds",
                "cross_sources": "$input.cross_sources",
                "templates": "$input.templates",
                "parallelism": "$input.parallelism",
                "isolation": "$input.isolation",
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
# M15: strategy invention from one M9-verified finding. One bounded call: a
# pre-declared grid of at most 36 trials through the Phase 08 ladder.
INVENT_WORKFLOW: dict[str, Any] = {
    "id": "infinity.strategy",
    "name": "THANOS Infinity strategy invention",
    "description": "Built in (Infinity M15). Strategy DNA from one finding that passed M9 "
    "as robust_under_stress, through the Phase 08 backtest, validation and adversarial "
    "ladder. Never registers, evaluates or trades a Phase 13 package.",
    "input_schema": {"run_id": {"type": "string"}, "record_id": {"type": "string"},
                     "config": {"type": "object"}},
    "steps": [
        {
            "id": "invent",
            "type": "task",
            "task": "infinity.strategy.invent",
            "inputs": {"run_id": "$input.run_id", "record_id": "$input.record_id",
                       "config": "$input.config"},
            "timeout_s": STEP_TIMEOUT_S,
            "retry": {"max_attempts": 2, "retry_on": ["timeout", "database", "worker_lost"]},
        }
    ],
    "outputs": {"result": "$steps.invent.output"},
    "timeout_s": STEP_TIMEOUT_S * 2,
}
# M16: the sandbox regression gate of one self-improvement proposal. One call:
# base and patched test runs, ruff and the benchmark, each bounded by the
# sandbox timeout. Not retried: a second gate is a new, separate evaluation.
IMPROVE_STEP_TIMEOUT_S = 3600
IMPROVE_WORKFLOW: dict[str, Any] = {
    "id": "infinity.improvement",
    "name": "THANOS Infinity improvement gate",
    "description": "Built in (Infinity M16). Runs the Infinity tests, ruff and a fixed-seed "
    "calibration benchmark on the base and the patched commit of one proposal in the Docker "
    "sandbox and records the comparison. Never writes to the source tree or applies a patch.",
    "input_schema": {"proposal_id": {"type": "string"}},
    "steps": [
        {
            "id": "gate",
            "type": "task",
            "task": "infinity.improvement.evaluate",
            "inputs": {"proposal_id": "$input.proposal_id"},
            "timeout_s": IMPROVE_STEP_TIMEOUT_S,
            "retry": {"max_attempts": 1},
        }
    ],
    "outputs": {"result": "$steps.gate.output"},
    "timeout_s": IMPROVE_STEP_TIMEOUT_S + 60,
}
# M25: one step of a research programme on a live feed, started by the
# programme's subscription to its feed's snapshots (or POST
# /infinity/programs/{id}/step). Resumable like verification: a round in
# verification continues at its next stage on the next poll.
PROGRAM_WORKFLOW: dict[str, Any] = {
    "id": "infinity.program",
    "name": "THANOS Infinity research programme step",
    "description": "Built in (Infinity M25). One step of a research programme on a live feed: "
    "a discovery cycle and a pre-registration of its candidates, a forward holdout once enough "
    "later bars exist, then verification. Never promotes, invents a strategy, retires a "
    "holdout or trades.",
    "input_schema": {"program_id": {"type": "string"},
                     "dataset": {"type": "string", "required": False}},
    "steps": [
        {
            "id": "step",
            "type": "task",
            "task": "infinity.program.step",
            "inputs": {"program_id": "$input.program_id", "dataset": "$input.dataset"},
            "timeout_s": STEP_TIMEOUT_S,
            "retry": {"max_attempts": 3, "retry_on": ["timeout", "database", "worker_lost"]},
        }
    ],
    "outputs": {"result": "$steps.step.output"},
    "timeout_s": STEP_TIMEOUT_S,
}
from app.services.idea_runtime import (  # noqa: E402 - after the M9 specs it extends
    BENCHMARK_WORKFLOW,
    IDEA_REVIEW_WORKFLOW,
    IdeaService,
)

LEDGER_ROWS = 500


class AdmissionRefused(Exception):
    def __init__(self, code: str, message: str, status: int, details: dict[str, Any]) -> None:
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


WORKFLOWS = (CYCLE_WORKFLOW, VERIFY_WORKFLOW, CALIBRATE_WORKFLOW, IDEA_REVIEW_WORKFLOW,
             BENCHMARK_WORKFLOW, INVENT_WORKFLOW, IMPROVE_WORKFLOW, PROGRAM_WORKFLOW)


@dataclass
class InfinityRuntime:
    store: KnowledgeStore
    datasets: DatasetStore
    cycle_seconds: float
    max_rows: int
    stage_seconds: float = 45.0
    settings: Settings | None = None
    # Phase 14 AgentRegistry, attached by the API and the worker after build.
    governor: Any = None
    # M15: the Phase 08 ResearchStore (strategy DNA ladder, negative knowledge);
    # None when the discovery runtime is not configured.
    research: Any = None
    # M16: the sandbox runner for improvement gates; built from settings when
    # None (tests inject one that records runs without executing them).
    improvement_runner: Any = None
    # M25: the Phase 11 feed service (programmes follow a feed) and the
    # workflow engine (its cycle ledger counts toward the same quota); None
    # when not configured or not attached.
    feeds: Any = None
    workflows: Any = None

    def ideas(self) -> IdeaService:
        if self.settings is None:
            raise ValueError("the Idea Lab needs settings")
        return IdeaService(self, self.settings, self.governor)

    def idea_review_step(self, session_id: str, idea_id: str) -> dict[str, Any]:
        return self.ideas().review_step(session_id, idea_id, self.stage_seconds)

    def benchmark_step(self, run_id: str, models: list[dict[str, str]],
                       version: str) -> dict[str, Any]:
        return self.ideas().providers.benchmark_step(run_id, models, version,
                                                     self.stage_seconds)

    def load(self, dataset_id: str, version: str) -> Bars:
        return self.datasets.load(dataset_id, version)

    def verifier(self) -> Verifier:
        return Verifier(self.store, self.load, experiments=getattr(self.store, "negative", None))

    def template_verifier(self) -> TemplateVerifier:
        """M22: the verifier of template ``model_test`` records."""
        return TemplateVerifier(self.store, self.load)

    def verifier_for(self, record_id: str) -> Verifier | TemplateVerifier:
        """The verifier of one candidate record: M22 for a template
        ``model_test``, M9 for everything else (which M9 accepts or refuses)."""
        if is_template_record(self.store.get(record_id)):
            return self.template_verifier()
        return self.verifier()

    def verifier_of_run(self, run_id: str) -> Verifier | TemplateVerifier:
        tv = self.template_verifier()
        return tv if tv.owns(run_id) else self.verifier()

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
        return self.verifier_for(record_id).step(run_id, record_id, self.verify_config(raw),
                                                 budget_seconds=self.stage_seconds, actor=actor)

    def calibration_step(self, run_id: str, raw: dict[str, Any],
                         actor: str = "system:infinity") -> dict[str, Any]:
        return self.calibration().step(run_id, self.calibration_config(raw),
                                       budget_seconds=self.stage_seconds, actor=actor)

    # ------------------------------------------------------------- M15
    @staticmethod
    def invent_config(raw: dict[str, Any] | None) -> sd.InventConfig:
        return sd.InventConfig(**dict(raw or {})).check()

    def require_research(self) -> Any:
        if self.research is None:
            raise ValueError("strategy invention needs the Phase 08 research store "
                             "(THANOS_RESEARCH_DATA_PATH)")
        return self.research

    def invent(self, record_id: str, raw: dict[str, Any] | None,
               actor: str = "system:infinity") -> dict[str, Any]:
        return sd.invent(self.store, self.require_research(), self.load, record_id,
                         self.invent_config(raw), actor=actor)

    def strategy_package(self, dna_id: str, version: str) -> dict[str, Any]:
        from research.trading import contracts

        return sd.package(self.store, self.require_research(), self.load, dna_id, version,
                          contracts)

    # ------------------------------------------------------------- M16
    def improvement_source(self) -> im.Source:
        raw = self.settings.improvement_source_path if self.settings else None
        if not raw or not Path(raw).is_absolute():
            raise im.ImprovementError(
                "improvements_not_configured",
                "self-improvement proposals need THANOS_IMPROVEMENT_SOURCE_PATH, an absolute "
                "path to a git checkout of this repository (read only)", 503)
        return im.Source(Path(raw))

    def improvement_workspaces(self) -> WorkspaceManager:
        runner = self.improvement_runner
        settings = self.settings
        if runner is None:
            if settings is not None and settings.sandbox_runtime == "docker":
                runner = DockerRunner(settings.improvement_sandbox_image, Limits(
                    cpus=f"{settings.sandbox_cpus:g}", memory=f"{settings.sandbox_memory_mb}m",
                    pids=settings.sandbox_pids, timeout_seconds=settings.sandbox_timeout_seconds))
            else:
                runner = DisabledRunner()
        base = (settings.engineering_workspace_root if settings else None) or str(
            Path(tempfile.gettempdir()) / "thanos-engineering")
        return WorkspaceManager(Path(base) / "improvements", runner)

    def improvement_gate(self, proposal_id: str, actor: str = "system:infinity"
                         ) -> dict[str, Any]:
        timeout = self.settings.sandbox_timeout_seconds if self.settings else 600.0
        return im.evaluate(self.store, self.improvement_source(), self.improvement_workspaces(),
                           proposal_id, im.GateConfig(timeout_seconds=timeout), actor=actor)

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

    @staticmethod
    def check_cross(datasets: list[str], kinds: list[str] | None,
                    cross_sources: list[str]) -> None:
        unknown = [k for k in (kinds or []) if k not in KINDS]
        if unknown:
            raise ValueError(f"unknown question kinds {unknown}; use {list(KINDS)}")
        if len(cross_sources) > 4:
            raise ValueError("at most 4 cross-asset sources")
        if cross_sources and "cross_asset" not in (kinds or []):
            raise ValueError("cross_sources need the cross_asset question kind")
        if kinds and "cross_asset" in kinds and not cross_sources:
            raise ValueError("the cross_asset question kind needs at least one cross source")
        same = [c for c in cross_sources if c in datasets]
        if same or len(set(cross_sources)) != len(cross_sources):
            raise ValueError("a cross source must be another dataset, listed once")

    @staticmethod
    def check_templates(kinds: list[str] | None, templates: list[str] | None) -> None:
        """M14: a template list names known templates once each, and at most
        all of them; each needs its question kind (template, or M23
        structural_break for break templates)."""
        templates = list(templates or [])
        if not templates:
            return
        unknown = [t for t in templates if t not in tp.TEMPLATES]
        if unknown:
            raise ValueError(f"unknown templates {unknown}")
        for t in templates:
            kind = tp.get(t).question_kind
            if kind not in (kinds or []):
                raise ValueError(f"{t} needs the {kind} question kind")
        if len(templates) > len(tp.TEMPLATES) or len(set(templates)) != len(templates):
            raise ValueError("each template at most once")

    # ---------------------------------------------------------------- M13
    def _setting(self, name: str, default: Any) -> Any:
        return getattr(self.settings, name, default) if self.settings is not None else default

    def job_request(self) -> ResourceRequest:
        cpu = float(self._setting("infinity_job_cpu_seconds", 60.0))
        return ResourceRequest(
            cpu_seconds=cpu,
            memory_mb=int(self._setting("infinity_job_memory_mb", 1024)),
            wall_seconds=max(cpu, self.cycle_seconds) + 5,
        ).validate()

    def pool(self) -> Any:
        return shared_pool(int(self._setting("infinity_compute_max_parallel", 4)),
                           int(self._setting("infinity_compute_memory_budget_mb", 4096)))

    def quota(self) -> QuotaPolicy:
        return QuotaPolicy(int(self._setting("infinity_max_active_cycles", 4)),
                           float(self._setting("infinity_cpu_seconds_per_day", 36_000.0)))

    def check_compute(self, parallelism: int, isolation: str) -> None:
        if isolation not in ("none", "process"):
            raise ValueError("isolation must be none or process")
        top = int(self._setting("infinity_compute_max_parallel", 4))
        if not 1 <= parallelism <= top:
            raise ValueError(f"parallelism must be 1..{top} on this deployment")
        if parallelism > 1 and isolation != "process":
            raise ValueError("parallel experiments run only as isolated processes; "
                             "send isolation=process")
        if isolation == "process":
            ok, why = iso.available()
            if not ok:
                raise AdmissionRefused("isolation_unavailable", why, 503, {})

    def charge(self, max_questions: int, parallelism: int, isolation: str) -> float:
        """The CPU seconds a cycle may use at most: in this process, one
        thread for the cycle budget; isolated, every job at its CPU limit,
        and never more than the parallel width over the budget."""
        if isolation != "process":
            return float(self.cycle_seconds)
        jobs = max_questions * 2  # at most two methods per question
        per_job = float(self._setting("infinity_job_cpu_seconds", 60.0))
        return float(min(jobs * per_job, parallelism * (self.cycle_seconds + 5)))

    @staticmethod
    def ledger(engine: Any) -> list[dict[str, Any]]:
        rows = engine.list_executions(workflow_id="infinity.cycle", limit=LEDGER_ROWS)
        out = []
        for ex in rows:
            inp = ex.get("inputs") or {}
            out.append({"principal": inp.get("principal"), "status": ex["status"],
                        "created_at": ex["created_at"], "charge_cpu_s": inp.get("charge_cpu_s"),
                        "admission": inp.get("admission"), "id": ex["id"],
                        "outputs": ex.get("outputs")})
        return out

    def admit_cycle(self, engine: Any, principal: str, key: str, *, max_questions: int,
                    parallelism: int = 1, isolation: str = "none") -> dict[str, Any]:
        """Quota admission for one cycle. Returns the inputs that record it;
        a repeat of an admitted request (same key) is not charged again."""
        self.check_compute(parallelism, isolation)
        charge = self.charge(max_questions, parallelism, isolation)
        admission = hashlib.sha256(key.encode()).hexdigest()[:32]
        record = {"parallelism": parallelism, "isolation": isolation,
                  "principal": principal[:200], "charge_cpu_s": charge, "admission": admission}
        entries = self.ledger(engine)
        if any(e["admission"] == admission for e in entries):
            return record
        policy = self.quota()
        # M25: programme cycles of the same principal count toward the same quota.
        entries += self.programs().ledger()
        decision = admit(policy, usage_of(entries, principal[:200], time.time()), charge)
        if not decision.admitted:
            raise AdmissionRefused(decision.code, decision.reason, 429,
                                   {"usage": decision.usage.as_dict(),
                                    "quota": policy.as_dict(), "charge_cpu_s": charge})
        return record

    def compute_status(self, engine: Any | None, principal: str) -> dict[str, Any]:
        ok, why = iso.available()
        out: dict[str, Any] = {
            "host": host_capacity(),
            "isolation": {"available": ok, "detail": why,
                          "boundary": "resource containment for THANOS research code; not a "
                          "sandbox for untrusted code (no network namespace, cgroup or "
                          "seccomp)"},
            "pool": {"max_parallel": int(self._setting("infinity_compute_max_parallel", 4)),
                     "memory_budget_mb": int(self._setting("infinity_compute_memory_budget_mb",
                                                           4096)),
                     "scope": "per worker process"},
            "job_limits": self.job_request().as_dict(),
            "cycle_seconds": self.cycle_seconds,
            "quota": self.quota().as_dict(),
            "registered_jobs": sorted(iso.registered()),
        }
        if engine is None:
            out["usage"] = None
            out["recent_cycles"] = []
            out["ledger"] = "not_configured"
            return out
        entries = self.ledger(engine)
        out["usage"] = usage_of(entries + self.programs().ledger(), principal[:200],
                                time.time()).as_dict()
        out["ledger"] = f"the {LEDGER_ROWS} most recent infinity.cycle executions"
        recent = []
        for e in entries:
            if e["principal"] != principal[:200]:
                continue
            cyc = ((e.get("outputs") or {}).get("cycle") or {})
            recent.append({"workflow_run_id": e["id"], "status": e["status"],
                           "created_at": e["created_at"], "charge_cpu_s": e["charge_cpu_s"],
                           "compute": cyc.get("compute")})
            if len(recent) >= 20:
                break
        out["recent_cycles"] = recent
        return out

    def cycle(self, datasets: list[str], *, max_questions: int, seed: int,
              kinds: list[str] | None = None,
              cross_sources: list[str] | None = None,
              parallelism: int = 1, isolation: str = "none",
              templates: list[str] | None = None) -> dict[str, Any]:
        if not 1 <= len(datasets) <= 6:
            raise ValueError("a cycle takes 1 to 6 datasets")
        if not 1 <= max_questions <= 12:
            raise ValueError("max_questions must be 1..12")
        cross_sources = list(cross_sources or [])
        self.check_cross(datasets, kinds, cross_sources)
        self.check_templates(kinds, templates)
        cfg = CycleConfig(
            max_seconds=self.cycle_seconds,
            max_questions=max_questions,
            max_rows=self.max_rows,
            seed=seed,
            gp_seconds=1.0,
        )
        if kinds:
            cfg.kinds = tuple(dict.fromkeys(kinds))
        if templates:
            cfg.templates = tuple(templates)
        cross = self.resolve(cross_sources) if cross_sources else None
        self.check_compute(parallelism, isolation)
        compute = None
        if isolation == "process":
            compute = CycleCompute(self.pool(), parallelism, self.job_request())
        return run_cycle(self.store, self.resolve(datasets), cfg, cross=cross, compute=compute)


    # ---------------------------------------------------------------- M25
    def programs(self) -> pg.Programs:
        return pg.Programs(self.store)

    def require_feeds(self) -> Any:
        if self.feeds is None:
            raise pg.ProgramError(
                "feeds_not_configured",
                "research programmes follow a Phase 11 feed; the quant lab is not configured "
                "(THANOS_RESEARCH_DATA_PATH)", 503)
        return self.feeds

    def admit_program(self, principal: str, charge_cpu_s: float) -> None:
        """M13 admission of one programme cycle: the principal's infinity.cycle
        executions (when the workflow engine is attached) and programme
        cycles share one policy."""
        entries = (self.ledger(self.workflows) if self.workflows is not None else [])
        entries += self.programs().ledger()
        policy = self.quota()
        decision = admit(policy, usage_of(entries, principal[:200], time.time()), charge_cpu_s)
        if not decision.admitted:
            raise AdmissionRefused(decision.code, decision.reason, 429,
                                   {"usage": decision.usage.as_dict(),
                                    "quota": policy.as_dict(), "charge_cpu_s": charge_cpu_s})

    def program_hooks(self) -> pg.Hooks:
        feeds = self.require_feeds()
        return pg.Hooks(
            feed=feeds.get,
            snapshots=lambda fid: feeds.snapshots(fid, limit=1),
            load=self.load,
            cycle=lambda label, **kw: self.cycle([label], **kw),
            verifier_for=self.verifier_for,
            verify_config=self.verify_config,
            admit=self.admit_program,
            charge_cpu_s=self.charge(1, 1, "none"),
        )

    def program_step(self, program_id: str, actor: str = "system:infinity") -> dict[str, Any]:
        return self.programs().step(program_id, self.program_hooks(),
                                    budget_s=self.stage_seconds, actor=actor)


def build_infinity(settings: Settings, amqi: AmqiRuntime | None,
                   discovery: Any = None, quant: Any = None) -> InfinityRuntime | None:
    if amqi is None:
        return None
    return InfinityRuntime(
        store=amqi.store,
        datasets=amqi.datasets,
        cycle_seconds=settings.infinity_cycle_seconds,
        max_rows=settings.infinity_max_rows,
        stage_seconds=settings.infinity_verify_stage_seconds,
        settings=settings,
        research=getattr(discovery, "store", None),
        feeds=getattr(quant, "feeds", None),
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
