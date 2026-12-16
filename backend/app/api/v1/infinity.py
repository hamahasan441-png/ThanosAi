"""THANOS Infinity API: ``/api/v1/infinity``.

Discovery cycles, the scientific knowledge graph and meta-research. Reads
need ``research:read``. Starting a cycle and recording an allocation
recommendation need ``research:write``; a cycle runs in the Phase 10 worker
(workflow ``infinity.cycle``). Nothing here needs a model provider, places
orders, or changes any policy or permission.

M9 adds verification of a stored finding (workflow ``infinity.verify``),
the adversarial calibration battery (workflow ``infinity.calibrate``) and
registered holdouts. Starting either workflow, reproducing a report and
registering a holdout need ``research:write``. Pause, resume and cancel are
the ``/workflow-runs/{id}/{action}`` controls. No route returns holdout bars.

M15 adds Strategy DNA: ``POST /strategies`` invents strategies from one
M9-verified finding (workflow ``infinity.strategy``); the reads list the
records, show one, and build a Phase 13 package for a survivor without
submitting it. Registration, eligibility and paper trading stay with the
``/trading`` routes and their controls.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ai.workflows.engine import EngineError
from app.api.v1.workflows import _trusted
from app.core.errors import AppError
from app.services import focus_guard
from app.services.infinity_runtime import AdmissionRefused, InfinityRuntime, ensure_workflows
from research.amqi_x.knowledge import KnowledgeError
from research.infinity import hypothesis as hy
from research.infinity import physics
from research.infinity import program as pg
from research.infinity import strategy_dna as sd
from research.infinity import template_verify as tv
from research.infinity import templates as tp
from research.infinity.calibration import CalibrationError
from research.infinity.engine import before_holdout
from research.infinity.graph import EPISTEMIC, GraphError, KnowledgeGraph
from research.infinity.holdout import MIN_HOLDOUT_ROWS, HoldoutError
from research.infinity.meta import METHODS, MetaResearch
from research.infinity.verification import STAGES, VERDICTS, VerificationError

router = APIRouter(prefix="/infinity")
CONTROL = "THANOS Infinity cycles are"
SOURCE = "infinity."


@contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except HoldoutError as exc:
        status = 404 if exc.code == "holdout_not_found" else 409
        raise AppError(exc.code, str(exc), status) from exc
    except pg.ProgramError as exc:
        raise AppError(exc.code, str(exc), exc.status) from exc
    except (KnowledgeError, GraphError) as exc:
        raise AppError("infinity_rejected", str(exc), 409) from exc
    except ValueError as exc:
        raise AppError("invalid_request", str(exc), 400) from exc
    except EngineError as exc:
        raise AppError(exc.code, exc.message, exc.status_code, exc.details or None) from exc
    except AdmissionRefused as exc:
        raise AppError(exc.code, exc.message, exc.status, exc.details or None) from exc


def _rt(request: Request) -> InfinityRuntime:
    rt = getattr(request.app.state, "infinity", None)
    if rt is None:
        raise AppError(
            "infinity_not_configured",
            "THANOS Infinity uses the AMQI X store; set THANOS_RESEARCH_DATA_PATH.",
            503,
        )
    return rt


def _mine(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in records if r["source"].startswith(SOURCE)]


def _templates_known(v: list[str]) -> list[str]:
    unknown = [t for t in v if t not in tp.TEMPLATES]
    if unknown:
        raise ValueError(f"unknown templates {unknown}; see GET /infinity/templates")
    if len(set(v)) != len(v):
        raise ValueError("a template is listed twice")
    return v


QuestionKind = Literal["information", "dynamics", "equation", "cross_asset", "regime", "anomaly",
                       "template", "structural_break"]


class CycleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    datasets: list[str] = Field(min_length=1, max_length=6)
    max_questions: int = Field(default=4, ge=1, le=12)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    # M10: question kinds (default: the M1-M9 kinds) and, for cross_asset,
    # the other instruments' datasets whose state is asked about.
    kinds: list[QuestionKind] | None = Field(default=None, min_length=1, max_length=8)
    cross_sources: list[str] = Field(default_factory=list, max_length=4)
    # M14: which model templates the template kind offers (empty = every
    # template the home dataset can test).
    templates: list[str] = Field(default_factory=list, max_length=9)
    # M13: "process" runs each experiment in an isolated child process with
    # CPU, memory and wall limits; parallelism > 1 needs it.
    parallelism: int = Field(default=1, ge=1, le=32)
    isolation: Literal["none", "process"] = "none"

    @field_validator("templates")
    @classmethod
    def _known_templates(cls, v: list[str]) -> list[str]:
        return _templates_known(v)


class VerifyConfigIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alpha: float = Field(default=0.05, gt=0, le=0.1)
    permutations: int = Field(default=99, ge=49, le=499)
    cv_folds: int = Field(default=5, ge=3, le=10)
    cv_permutations: int = Field(default=49, ge=49, le=199)
    max_rows: int | None = Field(default=None, ge=2_000, le=200_000)
    window: int = Field(default=20, ge=5, le=100)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    holdout_id: str | None = Field(default=None, max_length=40)
    dataset: str | None = Field(
        default=None, max_length=200,
        description="dataset_id@version of the same instrument and timeframe to verify on",
    )


class VerificationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record_id: str = Field(min_length=3, max_length=40)
    config: VerifyConfigIn = Field(default_factory=VerifyConfigIn)


class CalibrationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenarios: list[str] | None = Field(default=None, min_length=1, max_length=20)
    seeds: int = Field(default=10, ge=3, le=50)
    n: int = Field(default=6000, ge=1500, le=50_000)
    alpha: float = Field(default=0.05, gt=0, le=0.1)
    permutations: int = Field(default=99, ge=29, le=499)
    base_seed: int = Field(default=0, ge=0, le=2**31 - 1)


class HoldoutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: str = Field(min_length=3, max_length=200, description="dataset_id@version")
    holdout_start: int | None = Field(default=None, gt=0, description="epoch seconds")
    last_rows: int | None = Field(default=None, ge=200, le=200_000)
    budget: int = Field(default=5, ge=1, le=25)
    purpose: str = Field(default="", max_length=300)


class RetireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=10, max_length=500)


class AllocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_seconds: float = Field(gt=0, le=24 * 3600)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


@router.get("/status")
def status(request: Request) -> dict[str, Any]:
    rt = getattr(request.app.state, "infinity", None)
    out: dict[str, Any] = {
        "configured": rt is not None,
        "evidence_levels": hy.EVIDENCE_LEVELS,
        "evidence_levels_note": (
            "the source directive was truncated after LEVEL 2; higher levels are not defined"
        ),
        "classifications": list(hy.CLASSIFICATIONS),
        "epistemic_statuses": list(EPISTEMIC),
        "methods": {
            m.id: {
                "version": m.version,
                "family": m.family,
                "description": m.description,
                "tunable": list(m.tunable),
                "protected": list(m.protected),
            }
            for m in METHODS.values()
        },
        "never_assigned_by_a_cycle": ["robust_under_stress", "economically_relevant"],
    }
    if rt is not None:
        out["cycle_seconds"] = rt.cycle_seconds
        out["max_rows"] = rt.max_rows
        out["graph"] = KnowledgeGraph(rt.store).summary()
    return out


@router.post("/cycles", status_code=202)
def start_cycle(request: Request, body: CycleIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        rt.resolve(body.datasets)  # refuse unknown datasets before queueing
        # M27: the researched datasets must serve the focus; cross_sources only
        # supply context and may name other instruments.
        focus_guard.require(request.app.state,
                            focus_guard.dataset_items(rt.datasets, body.datasets),
                            "this cycle")
        rt.check_cross(body.datasets, body.kinds, body.cross_sources)
        rt.check_templates(body.kinds, body.templates)
        if body.cross_sources:
            rt.resolve(body.cross_sources)
    wf = getattr(request.app.state, "workflows", None)
    if wf is None:
        raise AppError(
            "workflows_not_configured",
            "Infinity cycles execute in the Phase 10 worker; set THANOS_WORKFLOW_URL or "
            "THANOS_DATABASE_URL and run the worker.",
            503,
        )
    # The same request within one minute is the same cycle (double submit).
    minute = int(time.time() // 60)
    kinds = list(dict.fromkeys(body.kinds)) if body.kinds else None
    key = (f"infinity:{','.join(body.datasets)}:{body.max_questions}:{body.seed}:"
           f"{','.join(kinds or [])}:{','.join(body.cross_sources)}:{minute}")
    if body.parallelism != 1 or body.isolation != "none":
        key += f":{body.parallelism}:{body.isolation}"
    if body.templates:
        key += ":" + ",".join(body.templates)
    with _guard():
        ensure_workflows(wf.engine)
        admission = rt.admit_cycle(wf.engine, actor, f"{actor}|{key}",
                                   max_questions=body.max_questions,
                                   parallelism=body.parallelism, isolation=body.isolation)
        ex, created = wf.engine.start(
            "infinity.cycle",
            {"datasets": body.datasets, "max_questions": body.max_questions, "seed": body.seed,
             "kinds": kinds, "cross_sources": body.cross_sources,
             "templates": body.templates, **admission},
            idempotency_key=key[:200],
            actor=f"infinity@{actor}",
        )
    wf.kick()
    return {"created": created, "workflow_run_id": ex["id"], "status": ex["status"]}


@router.get("/compute")
def compute(request: Request) -> dict[str, Any]:
    """M13: measured host capacity, isolation, pool and job limits, the
    caller's quota and usage, and how their recent cycles ran. Read-only."""
    rt = _rt(request)
    wf = getattr(request.app.state, "workflows", None)
    principal = getattr(request.state, "principal", None)
    who = (principal.id if principal is not None
           and principal.kind not in ("insecure_dev", "anonymous", "bridge")
           else (request.client.host if request.client else "unknown"))
    with _guard():
        return rt.compute_status(wf.engine if wf is not None else None, who)


@router.get("/templates")
def templates() -> dict[str, Any]:
    """M14: the cross-disciplinary model templates, each with its mapping,
    prediction, falsification, required data and whether stored OHLCV bars
    can test it (with the reason when not). Static and read-only."""
    return {"version": tp.VERSION, "templates": tp.catalogue(),
            "note": "Each template is one pre-specified, falsifiable claim; the data only "
                    "refits its coefficients. Templates verifiable_by_m9 are stored as "
                    "equations; the others as model_test records, which M9 does not verify and the "
                    "M22 template verifier tests on a forward holdout (never "
                    "robust_under_stress)."}


class PhysicsProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: str = Field(min_length=3, max_length=200)
    surrogates: int = Field(default=19, ge=physics.PROFILE_RUNS[0], le=physics.PROFILE_RUNS[1])
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


@router.post("/physics/profile")
def physics_profile(request: Request, body: PhysicsProfileIn) -> dict[str, Any]:
    """M21: nonlinear-physics measurements of one stored dataset's log
    returns, each read against its own surrogates. Only research rows are
    read: the dataset is cut before the earliest active holdout on its
    instrument and timeframe. Descriptive: nothing is recorded or claimed."""
    rt = _rt(request)
    with _guard():
        ds = rt.resolve([body.dataset])[0]
        research, cut = before_holdout(rt.store, ds)
        b = research.bars
        out = physics.profile(physics.log_returns(b.close), surrogates=body.surrogates,
                              seed=body.seed)
    return {"dataset": body.dataset, "instrument": b.instrument, "timeframe": b.timeframe,
            "research_rows": len(b), "data_end": int(b.t[-1]) if len(b) else None,
            "holdout_cut": cut, **out}


@router.get("/cycles")
def cycles(request: Request, limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    rt = _rt(request)
    reps = _mine(rt.store.records(kind="report", limit=500))[:limit]
    return {
        "cycles": [
            {"record_id": r["record_id"], "created_at": r["created_at"], **r["payload"]}
            for r in reps
        ]
    }


@router.get("/questions")
def questions(request: Request, limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
    rt = _rt(request)
    rows = _mine(rt.store.records(kind="research_question", limit=limit))
    return {"questions": [{"record_id": r["record_id"], **r["payload"]} for r in rows]}


@router.get("/hypotheses")
def hypotheses(
    request: Request,
    classification: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    rt = _rt(request)
    if classification and classification not in hy.CLASSIFICATIONS:
        raise AppError("invalid_request", f"use one of {list(hy.CLASSIFICATIONS)}", 400)
    out = []
    for r in _mine(rt.store.records(kind="hypothesis", limit=500)):
        h = r["payload"]["hypothesis"]
        if classification and classification not in h["classifications"]:
            continue
        out.append({"record_id": r["record_id"], **h})
        if len(out) >= limit:
            break
    return {"hypotheses": out}


@router.get("/records/{record_id}")
def record(
    request: Request, record_id: str, depth: int = Query(default=1, ge=0, le=4)
) -> dict[str, Any]:
    rt = _rt(request)
    r = rt.store.get(record_id)
    if r is None:
        raise AppError("unknown_record", f"no record {record_id}", 404)
    g = KnowledgeGraph(rt.store)
    return {
        "record": r,
        "verified": rt.store.verify(record_id),
        "neighbourhood": g.neighbourhood(record_id, depth=depth),
    }


@router.get("/search")
def search(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    kind: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    rt = _rt(request)
    return {"results": KnowledgeGraph(rt.store).search(q, kind=kind, limit=limit)}


@router.get("/contradictions")
def contradictions(
    request: Request, limit: int = Query(default=50, ge=1, le=200)
) -> dict[str, Any]:
    rt = _rt(request)
    rows = KnowledgeGraph(rt.store).contradictions(limit=limit)
    return {"contradictions": [{"record_id": r["record_id"], **r["payload"]} for r in rows]}


@router.get("/as-of")
def as_of(
    request: Request,
    t: float = Query(gt=0),
    kind: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    rt = _rt(request)
    return KnowledgeGraph(rt.store).as_of(t, kind=kind, limit=limit)


@router.get("/meta/performance")
def meta_performance(request: Request) -> dict[str, Any]:
    rt = _rt(request)
    m = MetaResearch(rt.store)
    return {
        **m.performance(),
        "active_parameters": {name: m.active(name) for name in METHODS},
    }


@router.post("/meta/allocation")
def meta_allocation(request: Request, body: AllocationIn) -> dict[str, Any]:
    _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        return MetaResearch(rt.store).allocate(body.budget_seconds, seed=body.seed)


# ----------------------------------------------------------------- M9
def _wf(request: Request) -> Any:
    wf = getattr(request.app.state, "workflows", None)
    if wf is None:
        raise AppError(
            "workflows_not_configured",
            "Infinity verification executes in the Phase 10 worker; set THANOS_WORKFLOW_URL "
            "or THANOS_DATABASE_URL and run the worker.",
            503,
        )
    return wf


def _run_id(prefix: str, body: dict[str, Any]) -> str:
    # The same request is the same run: its finished stages are reused, so a
    # resubmission (for example after a cancel) resumes instead of repeating.
    # The idempotency key adds the minute, so only a double submit shares an
    # execution.
    h = hashlib.sha256(repr(sorted(body.items())).encode()).hexdigest()[:20]
    return f"{prefix}_{h}"


def _execution(wf: Any, workflow_id: str, run_id: str) -> dict[str, Any] | None:
    try:
        rows = wf.engine.list_executions(workflow_id=workflow_id, limit=200)
    except (EngineError, TypeError):
        return None
    for ex in rows:
        if (ex.get("inputs") or {}).get("run_id") == run_id:
            return {"workflow_run_id": ex["id"], "status": ex["status"]}
    return None


def _controls(ex_id: str) -> dict[str, str]:
    # The Phase 10 run controls (route policy: workflow:write). M9 pointed at a
    # path no router serves; M11 found it while wiring the Android controls.
    base = f"/api/v1/workflow-runs/{ex_id}"
    return {"pause": f"{base}/pause", "resume": f"{base}/resume", "cancel": f"{base}/cancel"}


@router.post("/verifications", status_code=202)
def start_verification(request: Request, body: VerificationIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    raw = body.config.model_dump()
    with _guard():
        rec = rt.store.get(body.record_id)
        if rec is None:
            raise AppError("unknown_record", f"no record {body.record_id}", 404)
        if rec["kind"] not in ("equation", "information_relation", "model_test"):
            raise AppError("invalid_request", "only equation, information_relation and "
                           "template model_test records can be verified", 400)
        cfg = rt.verify_config(raw)
        # Refuse an unloadable finding now (M22: a model_test goes to the template verifier).
        rt.verifier_for(body.record_id).context(body.record_id, cfg)
    run_id = _run_id("vr", {"record": body.record_id, **cfg.as_dict()})
    wf = _wf(request)
    with _guard():
        ensure_workflows(wf.engine)
        ex, created = wf.engine.start(
            "infinity.verify",
            {"run_id": run_id, "record_id": body.record_id, "config": cfg.as_dict()},
            idempotency_key=f"infinity-verify:{run_id}:{int(time.time() // 60)}",
            actor=f"infinity@{actor}",
        )
    wf.kick()
    return {"created": created, "run_id": run_id, "workflow_run_id": ex["id"],
            "status": ex["status"], "controls": _controls(ex["id"])}


@router.get("/verifications")
def verifications(
    request: Request,
    record_id: str | None = Query(default=None, max_length=40),
    verdict: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    rt = _rt(request)
    all_verdicts = list(VERDICTS) + [v for v in tv.VERDICTS if v not in VERDICTS]
    if verdict and verdict not in all_verdicts:
        raise AppError("invalid_request", f"use one of {all_verdicts}", 400)
    out = []
    for r in rt.verifier().reports(record_id=record_id, limit=500):
        p = r["payload"]
        if verdict and p["verdict"] != verdict:
            continue
        out.append({"report_id": r["record_id"], "run_id": p["run_id"],
                    "record_id": p["record_id"], "subject": p["subject"],
                    "verdict": p["verdict"], "evidence_grade": r["evidence_grade"],
                    "stages": p["stages"], "created_at": r["created_at"],
                    "method": p.get("method", "m9")})
        if len(out) >= limit:
            break
    return {"verifications": out, "stages": list(STAGES), "verdicts": list(VERDICTS),
            "template_stages": list(tv.STAGES), "template_verdicts": list(tv.VERDICTS)}


@router.get("/verifications/{run_id}")
def verification(request: Request, run_id: str) -> dict[str, Any]:
    rt = _rt(request)
    if len(run_id) > 64:
        raise AppError("invalid_request", "run_id is too long", 400)
    v = rt.verifier_of_run(run_id)
    prog = v.progress(run_id)
    rep = v.report(run_id)
    wf = getattr(request.app.state, "workflows", None)
    ex = _execution(wf, "infinity.verify", run_id) if wf is not None else None
    if rep is None and not any(s["done"] for s in prog["stages"]) and ex is None:
        raise AppError("unknown_verification", f"no verification run {run_id}", 404)
    return {
        "progress": prog,
        "report": rep,
        "verified": rt.store.verify(rep["record_id"]) if rep else None,
        "execution": ex,
        "controls": _controls(ex["workflow_run_id"]) if ex else None,
    }


@router.post("/verifications/{report_id}/reproduce")
def reproduce_verification(request: Request, report_id: str) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        rep = rt.store.get(report_id)
        v = (rt.template_verifier() if rep and rep["payload"].get("method") == tv.METHOD
             else rt.verifier())
        try:
            return v.reproduce(report_id, actor=f"infinity@{actor}")
        except VerificationError as exc:
            raise AppError("unknown_report", str(exc), 404) from exc


@router.post("/calibrations", status_code=202)
def start_calibration(request: Request, body: CalibrationIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        try:
            cfg = rt.calibration_config(body.model_dump())
        except CalibrationError as exc:
            raise AppError("invalid_request", str(exc), 400) from exc
    run_id = _run_id("cal", cfg.as_dict() | {"scenarios": tuple(cfg.scenarios)})
    wf = _wf(request)
    with _guard():
        ensure_workflows(wf.engine)
        ex, created = wf.engine.start(
            "infinity.calibrate",
            {"run_id": run_id, "config": cfg.as_dict()},
            idempotency_key=f"infinity-calibrate:{run_id}:{int(time.time() // 60)}",
            actor=f"infinity@{actor}",
        )
    wf.kick()
    return {"created": created, "run_id": run_id, "workflow_run_id": ex["id"],
            "status": ex["status"], "controls": _controls(ex["id"])}


@router.get("/calibrations")
def calibrations(request: Request, limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    rt = _rt(request)
    return {
        "calibrations": [
            {"report_id": r["record_id"], "created_at": r["created_at"], **r["payload"]}
            for r in rt.calibration().reports(limit=limit)
        ]
    }


@router.post("/holdouts", status_code=201)
def register_holdout(request: Request, body: HoldoutIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    if (body.holdout_start is None) == (body.last_rows is None):
        raise AppError("invalid_request", "give exactly one of holdout_start and last_rows", 400)
    with _guard():
        ds = rt.resolve([body.dataset])[0]
        bars = ds.bars
        if body.last_rows is not None:
            if body.last_rows >= len(bars):
                raise ValueError("last_rows must leave research bars before the holdout")
            start = int(bars.t[len(bars) - body.last_rows])
        else:
            start = int(body.holdout_start or 0)
        return rt.holdouts().register(
            dataset_id=ds.dataset_id, version=ds.version, bars=bars, holdout_start=start,
            budget=body.budget, purpose=body.purpose, actor=f"infinity@{actor}",
        )


@router.post("/holdouts/{holdout_id}/retire")
def retire_holdout(request: Request, holdout_id: str, body: RetireIn) -> dict[str, Any]:
    """End an active holdout on purpose (M20), with a recorded reason. It is never
    evaluated again and its rows become research data; nothing is deleted."""
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        return rt.holdouts().retire(holdout_id, body.reason, actor=f"infinity@{actor}")


@router.get("/holdouts")
def holdouts(
    request: Request, instrument: str | None = Query(default=None, max_length=32)
) -> dict[str, Any]:
    rt = _rt(request)
    return {"holdouts": rt.holdouts().list(instrument=instrument)}


@router.get("/holdouts/{holdout_id}")
def holdout(request: Request, holdout_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        h = rt.holdouts().get(holdout_id)
    return h


# ------------------------------------------------------------------ M15
class InventConfigIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cost_bps: float = Field(default=5.0, ge=0, le=100,
                            description="assumed cost per side, basis points of notional")
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    adversarial_top: int = Field(default=2, ge=1, le=5)
    max_trials: int = Field(default=sd.MAX_TRIALS, ge=1, le=sd.MAX_TRIALS)
    monte_carlo_runs: int = Field(default=500, ge=100, le=2000)
    cost_source: Literal["assumed", "measured"] = Field(
        default="assumed", description="measured: the data's observed spread column (M24)")
    context: str | None = Field(
        default=None, min_length=3, max_length=40,
        description="a template model_test record the M22 verifier supported out of sample")


class InventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record_id: str = Field(min_length=3, max_length=40)
    config: InventConfigIn = Field(default_factory=InventConfigIn)


def _dna_row(r: dict[str, Any]) -> dict[str, Any]:
    p = r["payload"]
    g = p.get("gate") or {}
    return {
        "dna_id": r["record_id"],
        "record_id": g.get("record_id"),
        "report_id": g.get("report_id"),
        "verdict": g.get("verdict"),
        "dataset": r["dataset"],
        "instrument": r["instrument"],
        "timeframe": r["timeframe"],
        "series": r["series"],
        "outcome": p.get("outcome"),
        "reasons": p.get("reasons", []),
        "trials": p.get("trial_count", 0),
        "validated": len(p.get("validated") or []),
        "survivors": p.get("survivors") or [],
        "cost_bps": (p.get("config") or {}).get("cost_bps"),
        "evidence_grade": r["evidence_grade"],
        "created_at": r["created_at"],
    }


@router.post("/strategies", status_code=202)
def start_invention(request: Request, body: InventIn) -> dict[str, Any]:
    """M15: invent strategies from one finding. The finding must have passed
    M9 as robust_under_stress with a next_ret target; a refusal is recorded
    and returned as 400 with every reason. Nothing is promoted, registered
    in Phase 13 or traded."""
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    raw = body.config.model_dump()
    with _guard():
        rt.require_research()
        cfg = rt.invent_config(raw)
        try:
            g = sd.gate(rt.store, body.record_id)
        except sd.InventionError as exc:
            raise AppError("unknown_record", str(exc), 404) from exc
        if not g["eligible"]:
            out = rt.invent(body.record_id, raw, actor=f"infinity@{actor}"[:64])
            raise AppError("invention_refused", "; ".join(g["reasons"]), 400,
                           {"reasons": g["reasons"], "dna_id": out["record_id"]})
    run_id = _run_id("sd", {"record": body.record_id, "report": g["report_id"],
                            **cfg.as_dict()})
    wf = _wf(request)
    with _guard():
        ensure_workflows(wf.engine)
        ex, created = wf.engine.start(
            "infinity.strategy",
            {"run_id": run_id, "record_id": body.record_id, "config": cfg.as_dict()},
            idempotency_key=f"infinity-strategy:{run_id}:{int(time.time() // 60)}",
            actor=f"infinity@{actor}",
        )
    wf.kick()
    return {"created": created, "run_id": run_id, "workflow_run_id": ex["id"],
            "status": ex["status"], "gate": g, "controls": _controls(ex["id"])}


@router.get("/strategies")
def strategies(
    request: Request,
    record_id: str | None = Query(default=None, min_length=3, max_length=40),
    outcome: Literal["refused", "no_survivor", "survivor"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """Strategy DNA records, newest first. With ``record_id`` the response
    also carries the M9 gate for that finding (whether it may seed
    invention, and why not)."""
    rt = _rt(request)
    rows = []
    for r in rt.store.records(kind=sd.KIND, limit=500):
        p = r["payload"]
        if record_id and (p.get("gate") or {}).get("record_id") != record_id:
            continue
        if outcome and p.get("outcome") != outcome:
            continue
        rows.append(_dna_row(r))
        if len(rows) >= limit:
            break
    gate = None
    if record_id:
        with _guard():
            try:
                gate = sd.gate(rt.store, record_id)
            except sd.InventionError as exc:
                raise AppError("unknown_record", str(exc), 404) from exc
    return {"strategies": rows, "gate": gate, "ladder": list(sd.LADDER),
            "required_verdict": sd.REQUIRED_VERDICT, "never": list(sd.NEVER),
            "research_store": rt.research is not None}


@router.get("/strategies/{dna_id}")
def strategy_dna(request: Request, dna_id: str) -> dict[str, Any]:
    rt = _rt(request)
    if len(dna_id) > 40:
        raise AppError("invalid_request", "dna_id is too long", 400)
    r = rt.store.get(dna_id)
    if r is None or r["kind"] != sd.KIND:
        raise AppError("unknown_strategy_dna", f"no Strategy DNA record {dna_id}", 404)
    live: dict[str, str | None] = {}
    if rt.research is not None:
        for t in r["payload"].get("trials") or []:
            fp = t.get("fingerprint")
            if fp:
                try:
                    live[fp] = rt.research.status(fp)
                except Exception:  # noqa: BLE001 - a missing version is reported, not raised
                    live[fp] = None
    return {"dna": r, "summary": _dna_row(r), "verified": rt.store.verify(dna_id),
            "phase08_status": live, "ladder": list(sd.LADDER)}


@router.get("/strategies/{dna_id}/package")
def strategy_package(
    request: Request, dna_id: str,
    version: str = Query(min_length=8, max_length=64, pattern=r"^[0-9a-f]+$"),
) -> dict[str, Any]:
    """A Phase 13 package for a survivor, for a human to review and submit
    through ``POST /api/v1/trading/strategies``. Read-only: nothing is
    registered, evaluated or traded here."""
    rt = _rt(request)
    if len(dna_id) > 40:
        raise AppError("invalid_request", "dna_id is too long", 400)
    with _guard():
        try:
            return rt.strategy_package(dna_id, version)
        except sd.InventionError as exc:
            status = 404 if exc.code == "dna_not_found" else 409
            raise AppError(exc.code, str(exc), status) from exc


# ------------------------------------------------------------------- M25
class ProgramIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feed_id: str = Field(min_length=3, max_length=40)
    kinds: list[QuestionKind] | None = Field(default=None, min_length=1, max_length=8)
    templates: list[str] = Field(default_factory=list, max_length=9)
    max_questions: int = Field(default=4, ge=1, le=12)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    candidates: int = Field(default=3, ge=1, le=pg.MAX_CANDIDATES,
                            description="results pre-registered per round, in the cycle's order")
    holdout_rows: int = Field(default=500, ge=MIN_HOLDOUT_ROWS, le=pg.MAX_HOLDOUT_ROWS,
                              description="later bars needed before the forward holdout")
    max_rounds: int = Field(default=10, ge=1, le=pg.MAX_ROUNDS)

    @field_validator("templates")
    @classmethod
    def _known_templates(cls, v: list[str]) -> list[str]:
        return _templates_known(v)


class ProgramControlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="", max_length=300)


def _program_id(program_id: str) -> str:
    if len(program_id) > 40:
        raise AppError("invalid_request", "program_id is too long", 400)
    return program_id


def _subscription(wf: Any, sub_id: str | None, enabled: bool) -> None:
    if wf is None or not sub_id:
        return
    with _guard():
        wf.engine.set_subscription_enabled(sub_id, enabled)


@router.post("/programs", status_code=201)
def create_program(request: Request, body: ProgramIn) -> dict[str, Any]:
    """M25: a research programme on one live feed. Each new snapshot of the
    feed starts one programme step in the worker (a subscription to
    ``quant.feed.snapshot``); a step researches, pre-registers, waits for
    forward bars, registers a holdout and verifies. It never promotes, invents
    a strategy, retires a holdout or trades."""
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _wf(request)
    from research.quant.feeds import FeedError

    # WP6: a programme requires a research focus. Without one it is refused
    # with a CTA to set the focus (a deliberate change from M27 rule 5).
    if not focus_guard.targets(request.app.state):
        raise AppError(
            "no_research_focus",
            "a research programme needs a research focus; set at least one target first",
            409,
            {"cta": "set_focus"},
        )
    with _guard():
        feeds = rt.require_feeds()
        try:
            feed = feeds.get(body.feed_id)
        except FeedError as exc:
            raise AppError(exc.code, str(exc), exc.status_code) from exc
        if feed["status"] == "stopped":
            raise AppError("feed_stopped", "a stopped feed takes no new snapshots", 409)
        focus_guard.require(request.app.state, [(feed["instrument"], feed["timeframe"])],
                            "this programme's feed")
        kinds = list(dict.fromkeys(body.kinds)) if body.kinds else []
        cfg = pg.ProgramConfig(
            feed_id=body.feed_id, kinds=kinds, templates=body.templates,
            max_questions=body.max_questions, seed=body.seed, candidates=body.candidates,
            holdout_rows=body.holdout_rows, max_rounds=body.max_rounds).check()
        rt.check_templates(kinds or None, body.templates)
        ensure_workflows(wf.engine)
        prog = rt.programs().create(cfg, feed, actor)
        sub = wf.engine.create_subscription(
            name=f"infinity.program {prog['program_id']}",
            event_type="quant.feed.snapshot",
            workflow_id="infinity.program",
            filter={"payload.feed_id": body.feed_id},
            inputs={"program_id": prog["program_id"], "dataset": "$event.payload.dataset"},
            max_per_hour=12,
        )
        return rt.programs().link(prog["program_id"], sub["id"])


@router.get("/programs")
def list_programs(
    request: Request,
    status: Literal["active", "paused", "stopped"] | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return {"programs": rt.programs().list(status=status, limit=limit),
                "phases": list(pg.PHASES)}


@router.get("/programs/{program_id}")
def get_program(request: Request, program_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        prog = rt.programs().get(_program_id(program_id))
    wf = getattr(request.app.state, "workflows", None)
    runs = []
    if wf is not None:
        with _guard():
            for ex in wf.engine.list_executions(workflow_id="infinity.program", limit=200):
                if (ex.get("inputs") or {}).get("program_id") == program_id:
                    runs.append({"workflow_run_id": ex["id"], "status": ex["status"],
                                 "created_at": ex["created_at"],
                                 "result": ((ex.get("outputs") or {}).get("result"))})
                    if len(runs) >= 20:
                        break
    return {**prog, "recent_steps": runs}


def _set_program(request: Request, program_id: str, event: str,
                 body: ProgramControlIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        prog = rt.programs().set_status(_program_id(program_id), event, actor, body.reason)
    _subscription(getattr(request.app.state, "workflows", None), prog["subscription_id"],
                  prog["status"] == "active")
    return prog


@router.post("/programs/{program_id}/pause")
def pause_program(request: Request, program_id: str,
                  body: ProgramControlIn | None = None) -> dict[str, Any]:
    return _set_program(request, program_id, "paused", body or ProgramControlIn())


@router.post("/programs/{program_id}/resume")
def resume_program(request: Request, program_id: str,
                   body: ProgramControlIn | None = None) -> dict[str, Any]:
    return _set_program(request, program_id, "resumed", body or ProgramControlIn())


@router.post("/programs/{program_id}/stop")
def stop_program(request: Request, program_id: str,
                 body: ProgramControlIn | None = None) -> dict[str, Any]:
    return _set_program(request, program_id, "stopped", body or ProgramControlIn())


@router.post("/programs/{program_id}/step", status_code=202)
def step_program(request: Request, program_id: str) -> dict[str, Any]:
    """Start one programme step now, in the worker, on the feed's newest
    snapshot (for example after a pause, or to continue a verification)."""
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _wf(request)
    with _guard():
        prog = rt.programs().get(_program_id(program_id))
        if prog["status"] != "active":
            raise AppError("program_not_active", f"the programme is {prog['status']}", 409)
        ensure_workflows(wf.engine)
        ex, created = wf.engine.start(
            "infinity.program", {"program_id": program_id},
            idempotency_key=f"infinity-program:{program_id}:{int(time.time() // 60)}",
            actor=f"infinity@{actor}",
        )
    wf.kick()
    return {"created": created, "workflow_run_id": ex["id"], "status": ex["status"],
            "controls": _controls(ex["id"])}


# ------------------------------------------------- WP6: one-tap focus run
class FocusRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    window: str | dict[str, Any] = Field(default="30d")
    follow: bool = True
    start_programme: bool = True


@router.post("/focus-run", status_code=202)
def focus_run(request: Request, body: FocusRunIn | None = None) -> dict[str, Any]:
    """One idempotent composite for the Cmd Run button: acquire-best for each
    focus target, then follow its feed, then start a programme on that feed.
    Requires a research focus (409 no_research_focus with cta set_focus)."""
    from app.api.v1 import quant as qa
    from app.services.quant_runtime import ensure_workflows as ensure_quant_workflows
    from research.discovery.bars import timeframe_seconds
    from research.quant import instruments, ranker

    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _wf(request)
    rt_q = getattr(request.app.state, "quant", None)
    if rt_q is None:
        raise AppError(
            "quant_not_configured", "The quant lab needs THANOS_RESEARCH_DATA_PATH.", 503
        )
    opts = body or FocusRunIn()
    targets = focus_guard.targets(request.app.state)
    if not targets:
        raise AppError(
            "no_research_focus",
            "the focus run needs a research focus; set at least one target first",
            409,
            {"cta": "set_focus"},
        )
    ensure_workflows(wf.engine)
    ensure_quant_workflows(wf.engine)
    out_items: list[dict[str, Any]] = []
    for target in targets:
        notes: list[str] = []
        with _guard():
            inst = instruments.get(target["instrument"])
        tf = target["timeframe"]
        live = {pid: bool(rt_q.store.provider_summary(pid)["live_tested"])
                for pid in rt_q.providers}
        with _guard():
            plan = ranker.rank(inst.symbol, tf, window=opts.window, needs=(),
                               providers=rt_q.providers, live_tested=live)
        if not plan.chosen:
            out_items.append({"target": target, "chosen": None, "reason": plan.reason,
                              "acquisitions": [], "feed": None, "programme": None,
                              "notes": ["no source serves this target"]})
            continue
        acqs: list[dict[str, Any]] = []
        for a in [x for x in plan.acquisitions if x.get("role") == "primary"]:
            with _guard():
                acq, created = rt_q.acquisitions.create(
                    provider_id=a["provider_id"], instrument=inst.symbol,
                    timeframe=a["timeframe"], start=a["start"], end=a["end"],
                    requested_by=f"focus-run:{actor}")
            if created:
                run_id = qa._start(wf, "quant.acquire", {"acquisition_id": acq["acquisition_id"]},
                                   f"quant-acquire:{acq['acquisition_id']}:0", f"quant@{actor}")
                rt_q.acquisitions.attach_workflow(acq["acquisition_id"], run_id)
                acq = rt_q.acquisitions.get(acq["acquisition_id"])
            acqs.append({"created": created, "acquisition_id": acq["acquisition_id"],
                         "status": acq["status"], "workflow_run_id": acq.get("workflow_run_id")})
        feed_out: dict[str, Any] | None = None
        feed_obj: dict[str, Any] | None = None
        if opts.follow:
            src = qa._feed_source(rt_q, inst, tf)
            if src is None:
                notes.append(f"no followable keyless source for {inst.symbol}; no feed started")
            else:
                ftf = tf if tf in src.timeframes else src.timeframes[0]
                with _guard():
                    feed, fcreated = rt_q.feeds.create(
                        provider_id=src.provider_id, instrument=inst.symbol, timeframe=ftf,
                        backfill_days=1.0, poll_s=max(900.0, float(timeframe_seconds(ftf))),
                        snapshot_every_s=86_400.0, requested_by=f"focus-run:{actor}")
                if fcreated:
                    feed = qa._schedule_feed(rt_q, wf, feed, actor)
                feed_obj = feed
                feed_out = {"created": fcreated, "feed_id": feed["feed_id"],
                            "status": feed["status"], "instrument": feed["instrument"],
                            "timeframe": feed["timeframe"]}
        programme_out: dict[str, Any] | None = None
        if opts.start_programme and feed_obj is not None:
            fid = feed_obj["feed_id"]
            with _guard():
                current = [p for p in rt.programs().list(limit=200)
                           if (p.get("config") or {}).get("feed_id") == fid
                           and p["status"] in ("active", "paused")]
                if current:
                    programme_out = {"created": False, "programme": current[0]}
                else:
                    cfg = pg.ProgramConfig(feed_id=fid).check()
                    prog = rt.programs().create(cfg, feed_obj, actor)
                    sub = wf.engine.create_subscription(
                        name=f"infinity.program {prog['program_id']}",
                        event_type="quant.feed.snapshot",
                        workflow_id="infinity.program",
                        filter={"payload.feed_id": fid},
                        inputs={"program_id": prog["program_id"],
                                "dataset": "$event.payload.dataset"},
                        max_per_hour=12,
                    )
                    programme_out = {"created": True,
                                     "programme": rt.programs().link(prog["program_id"], sub["id"])}
        out_items.append({
            "target": target,
            "chosen": plan.chosen,
            "reason": plan.reason,
            "labels": plan.labels,
            "single_source": plan.single_source,
            "resample_to": plan.resample_to,
            "acquisitions": acqs,
            "feed": feed_out,
            "programme": programme_out,
            "notes": notes,
        })
    wf.kick()
    return {"targets": out_items, "focus": targets, "not_live": True,
            "research_started": False}


# ------------------------------------------------- WP7: filtered graph view
@router.get("/graph")
def graph_view(
    request: Request,
    filter: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=200, ge=1, le=300),
) -> dict[str, Any]:
    from research.infinity.graph import GRAPH_FILTERS, export_graph

    rt = _rt(request)
    if filter is not None and filter not in GRAPH_FILTERS:
        raise AppError("invalid_request", f"filter must be one of {list(GRAPH_FILTERS)}", 400)
    with _guard():
        out = export_graph(rt.store, filter=filter, limit=limit)
    out["not_live"] = True
    return out


# ------------------------------------------------- WP8: improve loop summary
@router.get("/improve/summary")
def improve_summary(
    request: Request, limit: int = Query(default=100, ge=1, le=200)
) -> dict[str, Any]:
    from research.infinity.improve_loop import improve_summary as build_summary

    rt = _rt(request)
    with _guard():
        return build_summary(rt.store, limit=limit)

