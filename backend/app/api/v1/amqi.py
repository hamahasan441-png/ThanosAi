"""AMQI X API (Phase 12): ``/api/v1/amqi``.

Reads are open like the other research APIs. Controls that start long
computation or write data (programs and their pause/resume/cancel, saving a
synthetic dataset, reproducing a registered experiment) are accepted only from loopback or
THANOS_WORKFLOW_TRUSTED_NETWORKS until authentication exists (Module 13).
Programs run in the Phase 10 worker through the built-in workflow
``amqi.program``.

Nothing here needs a model provider except ``POST /amqi/narrate``, which
describes one stored record with the provider and model the user selected
(THANOS_AMQI_PROVIDER / THANOS_AMQI_MODEL). It refuses rather than switch
providers, and its text is checked against the record's numbers.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import numpy as np
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.workflows.engine import EngineError
from app.api.v1.workflows import _trusted
from app.core.errors import AppError
from app.services import focus_guard
from app.services.amqi_runtime import AmqiRuntime, ensure_workflows
from research.amqi_x import director, genome, modes, synthetic, time_machine
from research.amqi_x.knowledge import GRADES, KINDS, KnowledgeError
from research.discovery.bars import BarsError
from research.discovery.datasets import DatasetError
from research.quant import focus as qfocus

router = APIRouter(prefix="/amqi")
CONTROL = "AMQI X programs and dataset writes are"
TIME_MACHINE_WINDOW = 5000


@contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except KnowledgeError as exc:
        raise AppError("amqi_rejected", str(exc), 409) from exc
    except DatasetError as exc:
        raise AppError("unknown_dataset", str(exc), 404) from exc
    except (BarsError, ValueError) as exc:
        raise AppError("invalid_request", str(exc), 400) from exc
    except EngineError as exc:
        raise AppError(exc.code, exc.message, exc.status_code, exc.details or None) from exc


def _rt(request: Request) -> AmqiRuntime:
    rt = getattr(request.app.state, "amqi", None)
    if rt is None:
        raise AppError("amqi_not_configured", "AMQI X needs THANOS_RESEARCH_DATA_PATH.", 503)
    return rt


def _workflows(request: Request) -> Any:
    wf = getattr(request.app.state, "workflows", None)
    if wf is None:
        raise AppError(
            "workflows_not_configured",
            "AMQI X programs execute in the Phase 10 worker; set THANOS_WORKFLOW_URL or "
            "THANOS_DATABASE_URL and run the worker.",
            503,
        )
    with _guard():
        ensure_workflows(wf.engine)
    return wf


def _start(wf: Any, program_id: str, key: str, actor: str) -> str:
    with _guard():
        ex, _ = wf.engine.start(
            "amqi.program", {"program_id": program_id}, idempotency_key=key, actor=actor
        )
    wf.kick()
    return str(ex["id"])


def _datasets(rt: AmqiRuntime, wanted: list[str] | None) -> list[dict[str, Any]]:
    rows = [d for d in rt.datasets.list() if d.get("accepted", True)]
    if not wanted:
        return rows
    keys = {f"{d['dataset_id']}@{d['version']}": d for d in rows}
    missing = [w for w in wanted if w not in keys]
    if missing:
        raise AppError("unknown_dataset", f"not stored or not accepted: {missing}", 404)
    return [keys[w] for w in wanted]


def _focus_datasets(request: Request, rows: list[dict[str, Any]],
                    explicit: bool) -> list[dict[str, Any]]:
    """M27: with a research focus, named datasets must serve it and an empty
    list means the focus datasets, not every stored dataset."""
    targets = focus_guard.targets(request.app.state)
    if not targets:
        return rows
    items = [(str(d["instrument"]), str(d["timeframe"])) for d in rows]
    if explicit:
        focus_guard.require(request.app.state, items, "this programme")
        return rows
    kept = [d for d, (i, tf) in zip(rows, items, strict=True) if qfocus.serves(targets, i, tf)]
    if not kept:
        names = ", ".join(f"{t['instrument']} {t['timeframe']}" for t in targets)
        raise AppError("no_focus_data",
                       f"no stored dataset serves the research focus ({names}); "
                       "acquire the target first", 409, {"targets": targets})
    return kept


# ------------------------------------------------------------------ models
class ProgramIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    studies: list[str] = Field(default_factory=list, max_length=len(director.STUDIES))
    datasets: list[str] = Field(default_factory=list, max_length=20)
    selected_instruments: list[str] = Field(default_factory=list, max_length=20)
    budget_seconds: float = Field(default=600.0, ge=10, le=24 * 3600)
    max_studies: int | None = Field(default=None, ge=1, le=100)
    horizon: int = Field(default=10, ge=1, le=200)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    calibrate: bool = False


class TimeMachineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = Field(min_length=1, max_length=80)
    version: str = Field(min_length=1, max_length=40)
    time: int | None = Field(default=None, description="epoch seconds; the bar open at or before")
    bar: int | None = Field(default=None, ge=0)
    as_of: float | None = Field(default=None, description="wall-clock cut for knowledge")
    horizon: int = Field(default=10, ge=1, le=200)
    direction: int | None = Field(default=None, ge=-1, le=1)


class SyntheticIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: str = Field(min_length=1, max_length=40)
    bars: int = Field(default=4000, ge=300, le=synthetic.MAX_BARS)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    timeframe: str = Field(default="H1", min_length=2, max_length=4)
    save: bool = False


class NarrateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record_id: str = Field(min_length=1, max_length=40)
    style: str = Field(default="summary", pattern=r"^(summary|explanation|report)$")


# ------------------------------------------------------------------ status
@router.get("/status")
def status(request: Request) -> dict[str, Any]:
    rt = getattr(request.app.state, "amqi", None)
    settings = request.app.state.settings
    pol = modes.policy(settings.amqi_mode, settings.amqi_provider, settings.amqi_model)
    if rt is None:
        return {
            "status": "not_configured",
            "reason": "THANOS_RESEARCH_DATA_PATH is not set",
            "policy": pol,
        }
    wf = getattr(request.app.state, "workflows", None)
    cal = rt.store.records(kind="calibration", limit=1)
    return {
        "status": "configured",
        "version": director.VERSION,
        "execution": "phase10_worker" if wf is not None else "not_configured",
        "policy": pol,
        "studies": sorted(director.STUDIES),
        "limits": {
            "max_active_programs": rt.max_programs,
            "max_studies_per_program": rt.max_studies,
            "batch_seconds": rt.batch_seconds,
            "max_bars_per_dataset": rt.max_bars,
        },
        "active_programs": rt.store.active_programs(),
        "library": rt.store.counts(),
        "latest_calibration": None
        if not cal
        else {
            "record_id": cal[0]["record_id"],
            "passed": cal[0]["payload"].get("passed"),
            "created_at": cal[0]["created_at"],
        },
    }


@router.get("/policy")
def policy(request: Request) -> dict[str, Any]:
    s = request.app.state.settings
    return {
        **modes.policy(s.amqi_mode, s.amqi_provider, s.amqi_model),
        "modes": list(modes.MODES),
        "local_providers": list(modes.LOCAL_PROVIDERS),
        "priority_weights": director.WEIGHTS,
        "priority_never_uses": list(director.FORBIDDEN_FACTORS),
    }


# ----------------------------------------------------------- opportunities
@router.get("/opportunities")
def opportunities(
    request: Request,
    studies: str | None = Query(default=None, max_length=300),
    selected: str | None = Query(default=None, max_length=300),
    limit: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    rt = _rt(request)
    st_list = [s for s in (studies or "").split(",") if s] or None
    sel = [s for s in (selected or "").split(",") if s] or None
    opps = director.opportunities(rt.store, _datasets(rt, None), studies=st_list, selected=sel)
    return {
        "opportunities": opps[:limit],
        "total": len(opps),
        "data_recommendations": director.recommendations(opps),
        "weights": director.WEIGHTS,
    }


# ---------------------------------------------------------------- programs
@router.post("/programs", status_code=202)
def create_program(request: Request, body: ProgramIn) -> dict[str, Any]:
    host = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    if rt.store.active_programs() >= rt.max_programs:
        raise AppError(
            "too_many_programs",
            f"{rt.max_programs} programs are already queued or running",
            429,
        )
    datasets = _focus_datasets(request, _datasets(rt, body.datasets or None),
                               explicit=bool(body.datasets))
    with _guard():
        prog, created = director.create_program(
            rt.store,
            datasets,
            name=body.name,
            studies=body.studies or None,
            selected=body.selected_instruments,
            budget_seconds=body.budget_seconds,
            max_studies=min(body.max_studies or rt.max_studies, rt.max_studies),
            horizon=body.horizon,
            seed=body.seed,
            calibrate=body.calibrate,
        )
    if created:
        if not prog["plan"]:
            prog = rt.store.update_program(prog["program_id"], status="cancelled")
            return {"created": True, "program": prog, "note": "nothing feasible to run"}
        run_id = _start(wf, prog["program_id"], f"amqi:{prog['program_id']}:0", f"amqi@{host}")
        prog = rt.store.update_program(prog["program_id"], workflow_run_id=run_id)
    return {"created": created, "program": prog}


@router.get("/programs")
def list_programs(
    request: Request,
    status: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    rt = _rt(request)
    return {"programs": rt.store.programs(status=status, limit=limit)}


@router.get("/programs/{program_id}")
def get_program(request: Request, program_id: str) -> dict[str, Any]:
    rt = _rt(request)
    prog = rt.store.program(program_id)
    if prog is None:
        raise AppError("unknown_program", f"no program {program_id}", 404)
    return {**prog, "decisions": rt.store.decisions(program_id=program_id, limit=200)}


@router.post("/programs/{program_id}/pause")
def pause_program(request: Request, program_id: str) -> dict[str, Any]:
    _trusted(request, CONTROL)
    rt = _rt(request)
    prog = rt.store.program(program_id)
    if prog is None:
        raise AppError("unknown_program", f"no program {program_id}", 404)
    with _guard():
        if prog["status"] == "queued":
            return rt.store.update_program(program_id, status="paused")
        if prog["status"] == "running":
            # Honoured between studies by the worker.
            return rt.store.update_program(program_id, pause_requested=1)
    raise AppError("amqi_rejected", f"program is {prog['status']}; cannot pause", 409)


@router.post("/programs/{program_id}/resume", status_code=202)
def resume_program(request: Request, program_id: str) -> dict[str, Any]:
    host = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    prog = rt.store.program(program_id)
    if prog is None:
        raise AppError("unknown_program", f"no program {program_id}", 404)
    if prog["status"] not in ("paused", "failed"):
        raise AppError("amqi_rejected", f"program is {prog['status']}; cannot resume", 409)
    with _guard():
        prog = rt.store.update_program(program_id, status="queued", pause_requested=0)
    run_id = _start(
        wf, program_id, f"amqi:{program_id}:{int(prog['updated_at'] * 1000)}", f"amqi@{host}"
    )
    return rt.store.update_program(program_id, workflow_run_id=run_id)


@router.post("/programs/{program_id}/cancel")
def cancel_program(request: Request, program_id: str) -> dict[str, Any]:
    _trusted(request, CONTROL)
    rt = _rt(request)
    prog = rt.store.program(program_id)
    if prog is None:
        raise AppError("unknown_program", f"no program {program_id}", 404)
    with _guard():
        if prog["status"] in ("queued", "paused"):
            return rt.store.update_program(program_id, status="cancelled")
        if prog["status"] == "running":
            return rt.store.update_program(program_id, cancel_requested=1)
    raise AppError("amqi_rejected", f"program is {prog['status']}; cannot cancel", 409)


# --------------------------------------------------------------- knowledge
@router.get("/knowledge")
def knowledge(
    request: Request,
    kind: str | None = Query(default=None, max_length=32),
    instrument: str | None = Query(default=None, max_length=64),
    dataset: str | None = Query(default=None, max_length=200),
    grade: str | None = Query(default=None, max_length=40),
    known_by: int | None = Query(default=None, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> dict[str, Any]:
    rt = _rt(request)
    if kind and kind not in KINDS:
        raise AppError("invalid_request", f"unknown kind; use one of {list(KINDS)}", 400)
    if grade and grade not in GRADES:
        raise AppError("invalid_request", f"unknown grade; use one of {list(GRADES)}", 400)
    rows = rt.store.records(
        kind=kind,
        instrument=instrument,
        dataset=dataset,
        grade=grade,
        known_by=known_by,
        limit=limit,
        offset=offset,
    )
    return {
        "records": [{k: v for k, v in r.items() if k != "payload"} for r in rows],
        "counts": rt.store.counts(),
    }


@router.get("/knowledge/{record_id}")
def knowledge_record(request: Request, record_id: str) -> dict[str, Any]:
    rt = _rt(request)
    rec = rt.store.get(record_id)
    if rec is None:
        raise AppError("unknown_record", f"no record {record_id}", 404)
    out = {**rec, "verified": rt.store.verify(record_id), "lineage": rt.store.lineage(record_id)}
    if rec["kind"] in ("hypothesis", "rejected_finding"):
        out["transitions"] = rt.store.transitions(rec["payload"].get("key", ""))
    return out


@router.get("/hypotheses/{hypothesis_id}/transitions")
def hypothesis_transitions(request: Request, hypothesis_id: str) -> dict[str, Any]:
    rt = _rt(request)
    return {
        "hypothesis_id": hypothesis_id,
        "state": rt.store.state(hypothesis_id),
        "transitions": rt.store.transitions(hypothesis_id),
    }


@router.get("/lifecycle")
def lifecycle(request: Request) -> dict[str, Any]:
    rt = _rt(request)
    return {"states": rt.store.lifecycle_summary()}


@router.get("/trials")
def trials(
    request: Request,
    dataset: str | None = Query(default=None, max_length=200),
    family: str | None = Query(default=None, max_length=48),
) -> dict[str, Any]:
    rt = _rt(request)
    out = rt.store.trial_summary(dataset=dataset, family=family)
    if dataset:
        out["holdout_uses"] = rt.store.holdout_uses(dataset)
    return out


@router.get("/decisions")
def decisions(
    request: Request,
    program_id: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    rt = _rt(request)
    return {"decisions": rt.store.decisions(program_id=program_id, limit=limit)}


@router.get("/genomes/similar")
def similar_genomes(
    request: Request,
    record_id: str = Query(max_length=40),
    top: int = Query(default=5, ge=1, le=20),
) -> dict[str, Any]:
    rt = _rt(request)
    rec = rt.store.get(record_id)
    if rec is None or rec["kind"] != "genome":
        raise AppError("unknown_record", f"no genome record {record_id}", 404)
    library = [r for r in rt.store.records(kind="genome", limit=500) if r["record_id"] != record_id]
    return {
        "record_id": record_id,
        "similar": genome.similar(rec["payload"].get("genome") or {}, library, top),
        "method": "RMS of feature differences scaled by the library's spread",
    }


# ------------------------------------------------------------ time machine
@router.post("/time-machine")
def time_travel(request: Request, body: TimeMachineIn) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        bars = rt.datasets.load(body.dataset_id, body.version)
    if body.bar is None and body.time is None:
        raise AppError("invalid_request", "give bar or time", 400)
    i = body.bar if body.bar is not None else int(np.searchsorted(bars.t, body.time, "right")) - 1
    if i < 0 or i >= len(bars):
        raise AppError("invalid_request", f"bar {i} is outside the dataset", 400)
    # A bounded window keeps the request short; every computation looks back
    # at most a few hundred bars, so the window does not change the state.
    lo = max(0, i - TIME_MACHINE_WINDOW)
    hi = min(len(bars), i + 500)
    win = bars.slice(lo, hi)
    win.meta = {**bars.meta}
    j = i - lo
    with _guard():
        state = time_machine.reconstruct(
            win, j, store=rt.store, as_of=body.as_of, horizon=body.horizon
        )
        leak = time_machine.leak_check(win, j)
        cf = None
        if body.direction in (-1, 1):
            cf = time_machine.counterfactual(win, j, direction=body.direction, horizon=body.horizon)
    state["bar"] = int(i)
    state["window"] = {"start_bar": lo, "end_bar": hi}
    return {"state": state, "leak_check": leak, "counterfactual": cf}


# -------------------------------------------------------------- synthetic
@router.get("/synthetic/scenarios")
def scenarios() -> dict[str, Any]:
    return {
        "scenarios": synthetic.SCENARIOS,
        "null_scenarios": list(synthetic.NULL_SCENARIOS),
        "label": "every synthetic series is labelled series=synthetic and never mixed with "
        "real data",
    }


@router.post("/synthetic")
def make_synthetic(request: Request, body: SyntheticIn) -> dict[str, Any]:
    with _guard():
        series = synthetic.scenario(
            body.scenario, body.bars, seed=body.seed, timeframe=body.timeframe
        )
    out: dict[str, Any] = {"series": [synthetic.describe(b) for b in series], "saved": []}
    if body.save:
        _trusted(request, CONTROL)
        rt = _rt(request)
        for b in series:
            with _guard():
                v = rt.datasets.save(
                    f"synthetic_{b.instrument.lower()}",
                    b,
                    transform=f"amqi_synthetic:{body.scenario}",
                    notes="SYNTHETIC - generated by AMQI X; not market data",
                )
            out["saved"].append({"dataset_id": v.dataset_id, "version": v.version})
    return out


@router.get("/calibration")
def calibration(request: Request, limit: int = Query(default=10, ge=1, le=50)) -> dict[str, Any]:
    rt = _rt(request)
    return {
        "calibrations": [
            {
                "record_id": r["record_id"],
                "created_at": r["created_at"],
                "code_version": r["code_version"],
                **{
                    k: r["payload"].get(k)
                    for k in (
                        "passed",
                        "tests",
                        "false_out_of_sample_validated",
                        "statistically_supported_share",
                        "positive_control",
                        "criteria",
                    )
                },
            }
            for r in rt.store.records(kind="calibration", limit=limit)
        ],
        "how_to_run": "POST /amqi/programs with calibrate=true",
    }


# ------------------------------------------------------------- experiments
@router.get("/experiments")
def experiments(
    request: Request,
    study: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """Every study run, completed or failed, from the Phase 08 registry."""
    rt = _rt(request)
    return {"experiments": director.experiments(rt.store, study=study, limit=limit)}


@router.get("/experiments/{experiment_id}")
def experiment(request: Request, experiment_id: str) -> dict[str, Any]:
    rt = _rt(request)
    neg = rt.store.negative
    exp = neg.experiment(experiment_id) if neg is not None else None
    if exp is None or exp["kind"] not in (director.EXPERIMENT_KIND, director.REPRODUCTION_KIND):
        raise AppError("unknown_experiment", f"no AMQI X experiment {experiment_id}", 404)
    return {
        **exp,
        "integrity": neg.verify_experiment(experiment_id),
        "reproductions": [
            r
            for r in neg.experiments(subject=f"reproduce:{experiment_id}", limit=20)
            if r["kind"] == director.REPRODUCTION_KIND
        ],
    }


@router.post("/experiments/{experiment_id}/reproduce")
def reproduce_experiment(request: Request, experiment_id: str) -> dict[str, Any]:
    """Re-run one registered study against the knowledge state it started
    from and record whether the result hash matches. Runs in the request
    (one study, bounded by the study's own size limits)."""
    _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        return director.reproduce(rt.store, experiment_id, rt.load, others=rt.others)


# ---------------------------------------------------------------- narrate
@router.post("/narrate")
async def narrate(request: Request, body: NarrateIn) -> dict[str, Any]:
    from app.services.ai_gateway import build_runtime, complete_chat

    settings = request.app.state.settings
    rt = _rt(request)
    pol = modes.policy(settings.amqi_mode, settings.amqi_provider, settings.amqi_model)
    if settings.amqi_mode == "full_offline":
        raise AppError(
            "amqi_narration_disabled",
            "THANOS_AMQI_MODE is full_offline; research results are available without narration.",
            409,
        )
    if not pol["narration_enabled"]:
        raise AppError("amqi_narration_disabled", "; ".join(pol["notes"]), 409)
    rec = rt.store.get(body.record_id)
    if rec is None:
        raise AppError("unknown_record", f"no record {body.record_id}", 404)
    registry, _ = build_runtime(settings)
    caps = registry.get(settings.amqi_model)
    ok, why = modes.check_route(settings.amqi_provider, None if caps is None else caps.provider)
    if not ok:
        raise AppError("amqi_provider_mismatch", why, 409)
    out = await complete_chat(
        settings,
        model=settings.amqi_model,
        messages=modes.narration_messages(rec, body.style),
        strategy="automatic",
        task=None,
        requires_vision=False,
        stream=False,
    )
    ok, why = modes.check_route(settings.amqi_provider, str(out["provider"]))
    if not ok:
        raise AppError("amqi_provider_mismatch", why, 502)
    text = str(out["content"])
    return {
        "record_id": rec["record_id"],
        "text": text,
        "verification": modes.verify_narration(text, rec),
        "provider": out["provider"],
        "model": out["model"],
        "usage": out["usage"],
        "label": "model-written description; the stored record is the source of truth",
    }
