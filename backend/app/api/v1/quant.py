"""Quantitative research lab API (Phase 11): ``/api/v1/quant``.

Reads are open like the other research APIs. Controls that start outbound
fetching or long computation (acquisitions, experiment runs and their
cancel/resume) are accepted only from loopback or
THANOS_WORKFLOW_TRUSTED_NETWORKS until authentication exists (Module 13).
Acquisitions and experiment runs are executed by the Phase 10 worker through
the built-in workflows ``quant.acquire`` and ``quant.experiment``; no
unbounded work runs inside a request. Live feeds (M19, ``/quant/feeds``) are
polled by ``quant.follow`` on one interval schedule per feed. Without a workflow database they are
refused with 503 rather than run here. An extension feed with ``until`` (M20)
is a bounded historical fetch: it gets one follow execution and no schedule.
``/quant/catalogue`` and ``/quant/resolve`` (M20) read every source together.
``/quant/microstructure`` (M23) measures flow, impact, illiquidity, spread
estimators and VPIN on one dataset's research rows. ``/quant/replays`` (M24)
replays a Phase 08 rule on the stored Dukascopy quotes of a tick dataset's
research rows, in paper only; ``/quant/costs`` measures its spread and the
price drift during an order's latency. ``/quant/focus`` (M27) holds the
research focus (at most three pair and timeframe targets); ``/quant/crosscheck``
compares one instrument's datasets from different sources, and the ECB
reference rate, without blending them.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.workflows.engine import EngineError
from app.api.v1.workflows import _trusted
from app.core.errors import AppError
from app.services import focus_guard
from app.services.holdout_view import research_rows
from app.services.quant_runtime import QuantRuntime, ensure_workflows
from research.discovery.bars import BarsError, timeframe_seconds
from research.discovery.datasets import DatasetError
from research.discovery.engine import jsonable
from research.discovery.strategy import StrategyError
from research.quant import (
    compare,
    crosscheck,
    focus,
    instruments,
    microstructure,
    multimarket,
    ranker,
    reference,
    strategy_ref,
)
from research.quant import report as qreport
from research.quant.acquisition import AcquisitionError, provider_state
from research.quant.engine import NEEDS, MarketDataEngine
from research.quant.engine import EngineError as DataEngineError
from research.quant.experiments import ExperimentError
from research.quant.feeds import FeedError
from research.quant.testbench import TestBenchError
from research.trading import replay as rp

router = APIRouter(prefix="/quant")

MAX_MULTIMARKET_BARS = 100_000
CONTROL = "quant acquisitions and experiment runs are"


@contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except ranker.RankerError as exc:
        raise AppError(exc.code, str(exc), exc.status_code) from exc
    except (
        AcquisitionError, ExperimentError, FeedError, DataEngineError, compare.CompareError
    ) as exc:
        details = getattr(exc, "details", None)
        raise AppError(
            exc.code,
            str(exc),
            exc.status_code,
            {"items": details} if isinstance(details, list) else details,
        ) from exc
    except instruments.InstrumentError as exc:
        raise AppError("unknown_instrument", str(exc), 404) from exc
    except DatasetError as exc:
        raise AppError("unknown_dataset", str(exc), 404) from exc
    except (multimarket.MultiMarketError, microstructure.MicrostructureError, BarsError) as exc:
        raise AppError("invalid_request", str(exc), 400) from exc
    except rp.ReplayError as exc:
        raise AppError(exc.code, str(exc), exc.status_code) from exc
    except StrategyError as exc:
        raise AppError("invalid_strategy", str(exc), 400) from exc
    except strategy_ref.StrategyRefError as exc:
        raise AppError(exc.code, str(exc), exc.status_code) from exc
    except TestBenchError as exc:
        raise AppError(exc.code, exc.message, exc.status_code, exc.details) from exc
    except EngineError as exc:
        raise AppError(exc.code, exc.message, exc.status_code, exc.details or None) from exc


def _rt(request: Request) -> QuantRuntime:
    rt = getattr(request.app.state, "quant", None)
    if rt is None:
        raise AppError(
            "quant_not_configured",
            "The quant lab needs THANOS_RESEARCH_DATA_PATH.",
            503,
        )
    return rt


def _workflows(request: Request) -> Any:
    wf = getattr(request.app.state, "workflows", None)
    if wf is None:
        raise AppError(
            "workflows_not_configured",
            "Acquisitions and experiment runs execute in the Phase 10 worker; set "
            "THANOS_WORKFLOW_URL or THANOS_DATABASE_URL and run the worker.",
            503,
        )
    with _guard():
        ensure_workflows(wf.engine)
    return wf


def _start(wf: Any, workflow_id: str, inputs: dict[str, Any], key: str, actor: str) -> str:
    with _guard():
        ex, _ = wf.engine.start(workflow_id, inputs, idempotency_key=key, actor=actor)
    wf.kick()
    return str(ex["id"])


# ------------------------------------------------------------------ models
class AcquisitionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: str = Field(min_length=1, max_length=32)
    instrument: str = Field(min_length=1, max_length=32)
    timeframe: str = Field(min_length=2, max_length=4)
    start: str | int = Field(description="ISO date/time (UTC) or epoch seconds")
    end: str | int
    file: str | None = Field(default=None, max_length=200)
    utc_offset_hours: float | None = Field(default=None, ge=-14, le=14)
    digits: int | None = Field(default=None, ge=0, le=8)


class ExperimentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=2000)
    hypothesis: str = Field(default="", max_length=2000)
    kind: str = Field(default="single", max_length=32)
    datasets: list[dict[str, str]] = Field(min_length=1, max_length=8)
    strategies: list[dict[str, Any]] = Field(min_length=1, max_length=6)
    parameter_grid: dict[str, list[Any]] = Field(default_factory=dict, max_length=4)
    execution: dict[str, Any] = Field(default_factory=dict)
    split: dict[str, Any] = Field(default_factory=dict)
    walk_forward_windows: int = Field(default=5, ge=2, le=20)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    monte_carlo_runs: int = Field(default=500, ge=0, le=2000)


class ComparisonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    experiment_ids: list[str] = Field(min_length=2, max_length=6)


class MultiMarketIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    datasets: list[dict[str, str]] = Field(min_length=2, max_length=6)
    timeframe: str | None = Field(default=None, max_length=4)


class FeedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: str = Field(min_length=1, max_length=32)
    instrument: str = Field(min_length=1, max_length=32)
    timeframe: str = Field(min_length=2, max_length=4)
    backfill_days: float = Field(default=1.0, ge=0, le=366)
    poll_s: float = Field(default=900.0, ge=60, le=86_400)
    snapshot_every_s: float = Field(default=86_400.0, ge=3_600, le=30 * 86_400)
    # M20: continue this dataset version ("dataset_id@version"), and stop at ``until``.
    extends: str | None = Field(
        default=None, min_length=3, max_length=200, pattern=r"^[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+$"
    )
    until: int | None = Field(default=None, ge=0, le=4_102_444_800)


class MicrostructureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    version: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9]+$")
    # Omitted: the last MAX_MICROSTRUCTURE_BARS research rows.
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=1)


MAX_MICROSTRUCTURE_BARS = 200_000


class ReplayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    version: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9]+$")
    strategy: dict[str, Any] = Field(description="a Phase 08 rule (validated)")
    # Omitted: the last MAX_REPLAY_BARS research rows. Indices count research rows.
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=1)
    latency_ms: int = Field(default=250, ge=0, le=10_000)
    slippage_points: float = Field(default=0.0, ge=0, le=1_000)
    commission_rate: float = Field(default=0.0, ge=0, le=0.01)
    risk_per_trade: float = Field(default=0.01, gt=0, le=0.05)
    initial_equity: float = Field(default=10_000.0, ge=100, le=1e9)
    max_quote_age_ms: int = Field(default=5_000, ge=100, le=600_000)


class CostsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    version: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9]+$")
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=1)


class ControlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor: str = Field(default="api", min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.@-]+$")


class AcquireBestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instrument: str = Field(min_length=1, max_length=32)
    timeframe: str = Field(min_length=2, max_length=4)
    window: str | dict[str, Any] = Field(
        default="1y", description='"1y" | "6m" | "30d" | {"from": ..., "to": ...}'
    )
    needs: list[str] = Field(default_factory=list, max_length=4)
    follow: bool = False


# ------------------------------------------------------------------ status
@router.get("/status")
def status(request: Request) -> dict[str, Any]:
    rt = getattr(request.app.state, "quant", None)
    wf = getattr(request.app.state, "workflows", None)
    if rt is None:
        return {"status": "not_configured", "reason": "THANOS_RESEARCH_DATA_PATH is not set"}
    return {
        "status": "configured",
        "execution": "phase10_worker" if wf is not None else "not_configured",
        "providers": sorted(rt.providers),
        "mt5_import": "configured" if rt.import_configured else "not_configured",
        "limits": {
            "max_concurrent_acquisitions": rt.acquisitions.limits.max_concurrent,
            "max_bars_per_acquisition": rt.acquisitions.limits.max_bars,
            "max_raw_bytes": rt.acquisitions.limits.max_raw_bytes,
            "max_concurrent_runs": rt.experiments.limits.max_concurrent_runs,
            "max_units_per_run": rt.experiments.limits.max_units,
            "batch_seconds": rt.batch_seconds,
            "max_feeds": rt.feeds.limits.max_feeds,
        },
        "followable_providers": sorted(k for k, p in rt.providers.items() if p.followable),
        "metadata_version": instruments.metadata_version(),
    }


# ------------------------------------------------------------- instruments
@router.get("/instruments")
def list_instruments(
    asset_class: str | None = Query(default=None, max_length=32),
) -> dict[str, Any]:
    items = instruments.listing()
    if asset_class:
        items = [i for i in items if i["asset_class"] == asset_class]
    return {"metadata_version": instruments.metadata_version(), "instruments": items}


@router.get("/instruments/{symbol}")
def get_instrument(request: Request, symbol: str) -> dict[str, Any]:
    with _guard():
        inst = instruments.get(symbol)
    out = {"metadata_version": instruments.metadata_version(), **inst.to_dict()}
    rt = getattr(request.app.state, "quant", None)
    if rt is not None:
        # Versions are recorded when an acquisition uses them.
        out["metadata_history"] = rt.store.instrument_versions(inst.symbol)
    return out


@router.get("/instruments/{symbol}/coverage")
def instrument_coverage(request: Request, symbol: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        inst = instruments.get(symbol)
    states = rt.store.assessment_states()
    prov = rt.store.provenance_all()
    rows = []
    for d in rt.datasets.list():
        if d["instrument"] != inst.symbol:
            continue
        key = f"{d['dataset_id']}@{d['version']}"
        p = prov.get(key)
        rows.append(
            {
                "dataset": key,
                "timeframe": d["timeframe"],
                "start": d["start"],
                "end": d["end"],
                "rows": d["rows"],
                "provider": p["provider_id"] if p else d["source"],
                "quality_state": states.get(key, "not_assessed"),
                "registered_by": "quant_acquisition" if p else "phase08",
            }
        )
    return {
        "instrument": inst.symbol,
        "providers": [p.provider_id for p in inst.providers],
        "datasets": rows,
    }


# --------------------------------------------------------------- providers
def _provider_view(rt: QuantRuntime, pid: str) -> dict[str, Any]:
    p = rt.providers[pid]
    summary = rt.store.provider_summary(pid)
    return {
        **p.info(),
        "state": provider_state(p, summary, time.time()),
        "last_success_at": summary["last_success_at"],
        "last_failure_at": summary["last_failure_at"],
        "last_failure_kind": summary["last_failure_kind"],
        "last_failure_detail": summary["last_failure_detail"],
        "live_tested": summary["live_tested"],
        "live_tested_at": summary["live_tested_at"],
        "live_tested_definition": (
            "a completed acquisition through the real network client; adapters and mocked "
            "tests do not count"
        ),
        "instruments": [
            i["symbol"]
            for i in instruments.listing()
            if any(m["provider_id"] == pid for m in i["providers"])
        ],
    }


@router.get("/providers")
def list_providers(request: Request) -> dict[str, Any]:
    rt = _rt(request)
    return {"providers": [_provider_view(rt, pid) for pid in sorted(rt.providers)]}


@router.get("/providers/{provider_id}")
def get_provider(request: Request, provider_id: str) -> dict[str, Any]:
    rt = _rt(request)
    if provider_id not in rt.providers:
        raise AppError("unknown_provider", f"no provider {provider_id}", 404)
    return _provider_view(rt, provider_id)


@router.get("/providers/{provider_id}/health")
def provider_health(
    request: Request, provider_id: str, limit: int = Query(default=50, ge=1, le=200)
) -> dict[str, Any]:
    rt = _rt(request)
    if provider_id not in rt.providers:
        raise AppError("unknown_provider", f"no provider {provider_id}", 404)
    view = _provider_view(rt, provider_id)
    return {
        "provider_id": provider_id,
        "state": view["state"],
        "live_tested": view["live_tested"],
        "history": rt.store.provider_history(provider_id, limit),
    }


# ------------------------------------------------------- source ranker (WP1)
def _live_tested(rt: QuantRuntime) -> dict[str, bool]:
    return {
        pid: bool(rt.store.provider_summary(pid)["live_tested"]) for pid in rt.providers
    }


@router.post("/acquire-best", status_code=202)
def acquire_best(request: Request, body: AcquireBestIn) -> dict[str, Any]:
    """Rank the sources for a request (WP1) and start the best acquisition plan.

    The plan names the chosen source, why, the alternatives, the caveats and
    the separate tick sample when a long FX window uses Dukascopy candles.
    Every acquisition is idempotent through the existing acquisition key.
    """
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    with _guard():
        inst = instruments.get(body.instrument)
        tf = body.timeframe.upper()
        focus_guard.require(request.app.state, [(inst.symbol, tf)], "this acquisition")
        plan = ranker.rank(
            inst.symbol,
            tf,
            needs=body.needs,
            providers=rt.providers,
            live_tested=_live_tested(rt),
            clock=time.time,
            window=body.window,
        )
    if plan.chosen is None:
        raise AppError("no_source", plan.reason, 409, {"plan": plan.to_dict()})
    acquisitions: list[dict[str, Any]] = []
    for item in plan.acquisitions:
        with _guard():
            acq, created = rt.acquisitions.create(
                provider_id=item["provider_id"],
                instrument=inst.symbol,
                timeframe=item["timeframe"],
                start=item["start"],
                end=item["end"],
                requested_by=f"acquire_best:{actor}",
            )
        if created:
            run_id = _start(
                wf,
                "quant.acquire",
                {"acquisition_id": acq["acquisition_id"]},
                f"quant-acquire:{acq['acquisition_id']}:0",
                f"quant@{actor}",
            )
            rt.acquisitions.attach_workflow(acq["acquisition_id"], run_id)
            acq = rt.acquisitions.get(acq["acquisition_id"])
        acquisitions.append({
            "role": item["role"],
            "resample_to": item["resample_to"],
            "created": created,
            "acquisition_id": acq["acquisition_id"],
            "workflow_run_id": acq.get("workflow_run_id"),
            "acquisition": acq,
        })
    feed_out: dict[str, Any] | None = None
    notes: list[str] = []
    if body.follow:
        src = _feed_source(rt, inst, tf)
        if src is None:
            notes.append(f"no followable keyless source for {inst.symbol}; no feed started")
        else:
            ftf = tf if tf in src.timeframes else src.timeframes[0]
            with _guard():
                feed, fcreated = rt.feeds.create(
                    provider_id=src.provider_id,
                    instrument=inst.symbol,
                    timeframe=ftf,
                    backfill_days=1.0,
                    poll_s=max(900.0, float(timeframe_seconds(ftf))),
                    snapshot_every_s=86_400.0,
                    requested_by=f"acquire_best:{actor}",
                )
            if fcreated:
                feed = _schedule_feed(rt, wf, feed, actor)
            feed_out = {"created": fcreated, "feed": feed}
    return {
        "plan": plan.to_dict(),
        "acquisitions": acquisitions,
        "workflow_run_ids": [a["workflow_run_id"] for a in acquisitions
                             if a["workflow_run_id"]],
        "follow": feed_out,
        "notes": notes,
    }


@router.get("/acquire-best/status")
def acquire_best_status(
    request: Request,
    ids: str = Query(min_length=1, max_length=800, description="comma list of acquisition ids"),
) -> dict[str, Any]:
    """Aggregate an acquire-best plan: complete only when every acquisition is
    completed and registered; partial names the failed chunks and offers resume."""
    rt = _rt(request)
    names = [p.strip() for p in ids.split(",") if p.strip()]
    if not names or len(names) > 20:
        raise AppError("invalid_request", "ids must list 1..20 acquisition ids", 400)
    if len(set(names)) != len(names):
        raise AppError("invalid_request", "ids must not repeat", 400)
    rows: list[dict[str, Any]] = []
    failed_chunks: list[dict[str, Any]] = []
    resumable: list[str] = []
    for aid in names:
        with _guard():
            d = rt.acquisitions.detail(aid)
        registered = bool(d.get("dataset_version"))
        complete = d["status"] == "completed" and registered
        rows.append({
            "acquisition_id": aid,
            "provider_id": d["provider_id"],
            "instrument": d["instrument"],
            "timeframe": d["timeframe"],
            "status": d["status"],
            "registered": registered,
            "complete": complete,
            "dataset_id": d.get("dataset_id"),
            "dataset_version": d.get("dataset_version"),
            "workflow_run_id": d.get("workflow_run_id"),
            "chunks_total": d.get("chunks_total"),
            "chunks_done": d.get("chunks_done"),
            "chunk_status": d.get("chunk_status", {}),
            "progress": d.get("progress"),
            "error": d.get("error"),
        })
        for c in d.get("problem_chunks", []):
            failed_chunks.append({
                "acquisition_id": aid,
                "seq": c["seq"],
                "start": c["start"],
                "end": c["end"],
                "status": c["status"],
                "reason": c.get("reason", ""),
                "attempts": c.get("attempts", 0),
            })
        if not complete and d["status"] in ("partial", "failed", "cancelled"):
            resumable.append(aid)
    if all(r["complete"] for r in rows):
        state = "complete"
    elif any(r["status"] in ("queued", "running") for r in rows):
        state = "running"
    elif resumable:
        state = "partial"
    else:
        state = "failed"
    return {
        "state": state,
        "complete": state == "complete",
        "acquisitions": rows,
        "failed_chunks": failed_chunks,
        "resume": {
            "available": bool(resumable),
            "ids": resumable,
            "endpoint": "/api/v1/quant/acquisitions/{id}/resume",
        },
    }


# ------------------------------------------------------------ acquisitions
@router.post("/acquisitions", status_code=202)
def create_acquisition(request: Request, body: AcquisitionIn) -> dict[str, Any]:
    host = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    opts = {"file": body.file, "utc_offset_hours": body.utc_offset_hours, "digits": body.digits}
    with _guard():
        acq, created = rt.acquisitions.create(
            provider_id=body.provider_id,
            instrument=body.instrument,
            timeframe=body.timeframe,
            start=body.start,
            end=body.end,
            options=opts,
            requested_by=f"unauthenticated@{host}",
        )
    if created:
        run_id = _start(
            wf,
            "quant.acquire",
            {"acquisition_id": acq["acquisition_id"]},
            f"quant-acquire:{acq['acquisition_id']}:0",
            f"quant@{host}",
        )
        rt.acquisitions.attach_workflow(acq["acquisition_id"], run_id)
        acq = rt.acquisitions.get(acq["acquisition_id"])
    return {"created": created, "acquisition": acq}


@router.get("/acquisitions")
def list_acquisitions(
    request: Request,
    status: str | None = Query(default=None, max_length=24),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    rt = _rt(request)
    return {"acquisitions": rt.store.acquisitions(status=status, limit=limit)}


@router.get("/acquisitions/{acquisition_id}")
def get_acquisition(request: Request, acquisition_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return rt.acquisitions.detail(acquisition_id)


@router.post("/acquisitions/{acquisition_id}/cancel")
def cancel_acquisition(request: Request, acquisition_id: str) -> dict[str, Any]:
    _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        return rt.acquisitions.cancel(acquisition_id)


@router.post("/acquisitions/{acquisition_id}/resume", status_code=202)
def resume_acquisition(request: Request, acquisition_id: str) -> dict[str, Any]:
    host = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    with _guard():
        acq = rt.acquisitions.resume(acquisition_id)
    run_id = _start(
        wf,
        "quant.acquire",
        {"acquisition_id": acquisition_id},
        f"quant-acquire:{acquisition_id}:{int(acq['updated_at'] * 1000)}",
        f"quant@{host}",
    )
    rt.acquisitions.attach_workflow(acquisition_id, run_id)
    return rt.acquisitions.get(acquisition_id)


# ------------------------------------------------------------------- feeds
def _follow_now(wf: Any, feed_id: str, key: str, actor: str) -> str:
    return _start(wf, "quant.follow", {"feed_id": feed_id}, f"quant-follow:{feed_id}:{key}", actor)


def _schedule(wf: Any, schedule_id: str | None, enabled: bool) -> None:
    if schedule_id:
        with _guard():
            wf.scheduler.set_enabled(schedule_id, enabled)


@router.post("/feeds", status_code=201)
def create_feed(request: Request, body: FeedIn) -> dict[str, Any]:
    """Follow an instrument from a provider that publishes closed bars; polls run in
    the worker on an interval schedule. Never places orders."""
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    with _guard():
        feed, created = rt.feeds.create(
            provider_id=body.provider_id,
            instrument=body.instrument,
            timeframe=body.timeframe,
            backfill_days=body.backfill_days,
            poll_s=body.poll_s,
            snapshot_every_s=body.snapshot_every_s,
            requested_by=actor,
            extends=body.extends,
            until=body.until,
        )
    if created and feed["until"] is not None:
        # Bounded history: one follow execution runs it to ``until``; nothing repeats.
        _follow_now(wf, feed["feed_id"], "bounded", f"quant@{actor}")
    elif created:
        feed = _schedule_feed(rt, wf, feed, actor)
    return {"created": created, "feed": feed}


def _schedule_feed(rt: QuantRuntime, wf: Any, feed: dict[str, Any], actor: str) -> dict[str, Any]:
    """Poll a new open-ended feed on its interval, and poll it once now."""
    with _guard():
        sch = wf.scheduler.create(
            name=f"quant feed {feed['feed_id']} {feed['instrument']} {feed['timeframe']}",
            workflow_id="quant.follow",
            kind="interval",
            interval_s=feed["poll_s"],
            missed_policy="skip",
            inputs={"feed_id": feed["feed_id"]},
        )
    feed = rt.feeds.attach_schedule(feed["feed_id"], sch["id"])
    _follow_now(wf, feed["feed_id"], "start", f"quant@{actor}")
    return feed


@router.get("/feeds")
def list_feeds(
    request: Request,
    status: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    rt = _rt(request)
    return {"feeds": rt.feeds.list(status=status, limit=limit)}


@router.get("/feeds/{feed_id}")
def get_feed(request: Request, feed_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return rt.feeds.detail(feed_id)


@router.post("/feeds/{feed_id}/pause")
def pause_feed(request: Request, feed_id: str) -> dict[str, Any]:
    _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    with _guard():
        feed = rt.feeds.pause(feed_id)
    _schedule(wf, feed["schedule_id"], False)
    return feed


@router.post("/feeds/{feed_id}/resume", status_code=202)
def resume_feed(request: Request, feed_id: str) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    with _guard():
        feed = rt.feeds.resume(feed_id)
    _schedule(wf, feed["schedule_id"], True)
    _follow_now(wf, feed_id, f"resume:{int(feed['updated_at'] * 1000)}", f"quant@{actor}")
    return feed


@router.post("/feeds/{feed_id}/stop")
def stop_feed(request: Request, feed_id: str) -> dict[str, Any]:
    _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    with _guard():
        feed = rt.feeds.stop(feed_id)
    _schedule(wf, feed["schedule_id"], False)
    return feed


@router.post("/feeds/{feed_id}/snapshot", status_code=202)
def snapshot_feed(request: Request, feed_id: str) -> dict[str, Any]:
    """Register the rows up to the cursor as a dataset version, in the worker."""
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    with _guard():
        feed = rt.feeds.request_snapshot(feed_id)
    _follow_now(wf, feed_id, f"snapshot:{feed['rows']}", f"quant@{actor}")
    return feed


# ----------------------------------------------------------- data engine
def _engine(rt: QuantRuntime) -> MarketDataEngine:
    return MarketDataEngine(rt.store, rt.datasets, rt.providers, rt.feeds)


@router.get("/catalogue")
def catalogue(
    request: Request, instrument: str | None = Query(default=None, max_length=32)
) -> dict[str, Any]:
    """Every source, stored version and feed per instrument and timeframe."""
    rt = _rt(request)
    with _guard():
        return _engine(rt).catalogue(instrument)


@router.get("/resolve")
def resolve(
    request: Request,
    instrument: str = Query(min_length=1, max_length=32),
    timeframe: str = Query(min_length=2, max_length=4),
    needs: str = Query(default="", max_length=64, description=f"comma list of {list(NEEDS)}"),
    start: int | None = Query(default=None, ge=0),
    end: int | None = Query(default=None, ge=0),
) -> dict[str, Any]:
    """Which source serves this instrument and timeframe with these properties, and why."""
    rt = _rt(request)
    wanted = [n.strip() for n in needs.split(",") if n.strip()]
    with _guard():
        return _engine(rt).resolve(instrument, timeframe, wanted, start, end)


# ---------------------------------------------------------------- datasets
@router.get("/datasets")
def list_datasets(
    request: Request, instrument: str | None = Query(default=None, max_length=32)
) -> dict[str, Any]:
    rt = _rt(request)
    states = rt.store.assessment_states()
    prov = rt.store.provenance_all()
    out = []
    for d in rt.datasets.list():
        if instrument and d["instrument"] != instruments.normalize(instrument):
            continue
        key = f"{d['dataset_id']}@{d['version']}"
        p = prov.get(key)
        out.append(
            {
                **d,
                "dataset": key,
                "quality_state": states.get(key, "not_assessed"),
                "provider": p["provider_id"] if p else None,
                "has_provenance": p is not None,
            }
        )
    return {"datasets": out}


def _dataset(rt: QuantRuntime, dataset_id: str, version: str) -> dict[str, Any]:
    with _guard():
        return rt.datasets.get(dataset_id, version).manifest


@router.get("/datasets/{dataset_id}/{version}")
def get_dataset(request: Request, dataset_id: str, version: str) -> dict[str, Any]:
    rt = _rt(request)
    m = _dataset(rt, dataset_id, version)
    qa = rt.store.latest_assessment(dataset_id, version)
    return {
        "manifest": {k: v for k, v in m.items() if k != "quality"},
        "phase08_quality": m.get("quality"),
        "quality_state": qa["state"] if qa else "not_assessed",
        "eligibility": qa["eligibility"] if qa else None,
        "provenance": rt.store.provenance(dataset_id, version),
    }


@router.get("/datasets/{dataset_id}/{version}/quality")
def dataset_quality(request: Request, dataset_id: str, version: str) -> dict[str, Any]:
    rt = _rt(request)
    _dataset(rt, dataset_id, version)
    qa = rt.store.latest_assessment(dataset_id, version)
    if qa is None:
        with _guard():
            qa = rt.experiments._assess_existing(dataset_id, version)
    return qa


@router.get("/datasets/{dataset_id}/{version}/lineage")
def dataset_lineage(request: Request, dataset_id: str, version: str) -> dict[str, Any]:
    rt = _rt(request)
    _dataset(rt, dataset_id, version)
    with _guard():
        chain = rt.datasets.lineage(dataset_id, version)
    return {
        "dataset": f"{dataset_id}@{version}",
        "provenance": rt.store.provenance(dataset_id, version),
        "chain": chain,
        "children": rt.store.provenance_children(dataset_id, version),
        "used_by_experiments": rt.store.dependents(dataset_id, version),
    }


@router.get("/datasets/{dataset_id}/{version}/coverage")
def dataset_coverage(request: Request, dataset_id: str, version: str) -> dict[str, Any]:
    rt = _rt(request)
    m = _dataset(rt, dataset_id, version)
    qa = rt.store.latest_assessment(dataset_id, version)
    if qa is None:
        with _guard():
            qa = rt.experiments._assess_existing(dataset_id, version)
    return {
        "dataset": f"{dataset_id}@{version}",
        "instrument": m["instrument"],
        "timeframe": m["timeframe"],
        "coverage": qa.get("coverage"),
    }


# ------------------------------------------------------------- experiments
@router.post("/experiments", status_code=201)
def create_experiment(request: Request, body: ExperimentIn) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return rt.experiments.create(body.model_dump(), requested_by="api")


@router.get("/experiments")
def list_experiments(
    request: Request,
    kind: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    rt = _rt(request)
    return {"experiments": rt.store.experiments(kind=kind, limit=limit)}


@router.get("/experiments/{experiment_id}")
def get_experiment(request: Request, experiment_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        exp = rt.experiments.get(experiment_id)
    return {**exp, "runs": rt.store.runs(experiment_id)}


@router.post("/experiments/{experiment_id}/run", status_code=202)
def run_experiment(request: Request, experiment_id: str) -> dict[str, Any]:
    host = _trusted(request, CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    with _guard():
        run = rt.experiments.start_run(experiment_id, requested_by=f"unauthenticated@{host}")
    if run["workflow_run_id"] is None and run["status"] == "queued":
        wid = _start(
            wf,
            "quant.experiment",
            {"run_id": run["run_id"]},
            f"quant-run:{run['run_id']}",
            f"quant@{host}",
        )
        rt.experiments.attach_workflow(run["run_id"], wid)
    return rt.experiments.get_run(run["run_id"])


@router.get("/experiments/{experiment_id}/results")
def experiment_results(request: Request, experiment_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        rt.experiments.get(experiment_id)
    return {"experiment_id": experiment_id, "results": rt.experiments.results(experiment_id)}


@router.get("/experiments/{experiment_id}/reproducibility")
def experiment_reproducibility(request: Request, experiment_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return rt.experiments.reproducibility(experiment_id)


@router.get("/experiments/{experiment_id}/report")
def experiment_report(request: Request, experiment_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        exp = rt.experiments.get(experiment_id)
        manifests = {}
        for d in exp["spec"]["resolved_datasets"]:
            m = rt.datasets.get(d["dataset_id"], d["version"]).manifest
            manifests[f"{d['dataset_id']}@{d['version']}"] = {
                k: m.get(k) for k in ("rows", "start", "end", "source", "series", "content_hash")
            }
        return compare.report(rt.store, manifests, experiment_id)


@router.get("/runs/{run_id}")
def get_run(request: Request, run_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        run = rt.experiments.get_run(run_id)
    return {**run, "result": rt.store.result(run_id)}


@router.post("/runs/{run_id}/cancel")
def cancel_run(request: Request, run_id: str) -> dict[str, Any]:
    _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        return rt.experiments.cancel_run(run_id)


# ------------------------------------------------------------- comparisons
@router.post("/comparisons", status_code=201)
def create_comparison(request: Request, body: ComparisonIn) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return compare.compare(rt.store, body.experiment_ids)


@router.get("/comparisons/{comparison_id}")
def get_comparison(request: Request, comparison_id: str) -> dict[str, Any]:
    rt = _rt(request)
    out = rt.store.comparison(comparison_id)
    if out is None:
        raise AppError("unknown_comparison", f"no comparison {comparison_id}", 404)
    return out


# ------------------------------------------------------------ microstructure (M23)
@router.post("/microstructure")
def dataset_microstructure(request: Request, body: MicrostructureIn) -> dict[str, Any]:
    """Signed flow, Kyle's lambda, Amihud, Roll and Corwin-Schultz against the
    measured spread, and VPIN, on one window of the dataset's research rows
    (before any active Infinity holdout). Each measure names its input or
    why it was not computed. Bounded: at most 200,000 bars."""
    rt = _rt(request)
    _dataset(rt, body.dataset_id, body.version)
    with _guard():
        bars = rt.datasets.load(body.dataset_id, body.version)
        rows, cut = research_rows(request.app.state, bars)
        end = len(rows) if body.end is None else min(body.end, len(rows))
        start = max(0, end - MAX_MICROSTRUCTURE_BARS) if body.start is None else body.start
        if end - start > MAX_MICROSTRUCTURE_BARS:
            raise AppError("range_too_large",
                           f"a window holds at most {MAX_MICROSTRUCTURE_BARS} bars", 413)
        if end - start < microstructure.MIN_ROWS:
            raise AppError("invalid_request", f"the window holds fewer than "
                           f"{microstructure.MIN_ROWS} research rows", 400)
        out = microstructure.analyze(rows.slice(start, end))
    return jsonable({"dataset": f"{body.dataset_id}@{body.version}", "holdout_cut": cut,
                     "research_rows": len(rows), "range": [start, end], **out})


# ------------------------------------------------------------------ replay (M24)
def _replays(rt: QuantRuntime) -> rp.ReplayStore:
    return rp.ReplayStore(rt.acquisitions.root / "replays")


def _window(rows: Any, start: int | None, end: int | None, limit: int) -> tuple[int, int]:
    end = len(rows) if end is None else min(end, len(rows))
    start = max(0, end - limit) if start is None else start
    if end - start > limit:
        raise AppError("range_too_large", f"a window holds at most {limit} bars", 413)
    if end - start < 2:
        raise AppError("invalid_request", "the window holds fewer than two research rows", 400)
    return start, end


def _quotes(request: Request, rt: QuantRuntime, dataset_id: str, version: str, instrument: str,
            a_s: int, b_s: int) -> tuple[rp.Quotes, dict[str, Any]]:
    """Quotes for ``[a_s, b_s)`` from the raw files; the last window is kept in
    memory, so paging through one replay does not decode its files again."""
    key = (dataset_id, version, a_s, b_s)
    cached = getattr(request.app.state, "replay_quotes", None)
    if cached is not None and cached[0] == key:
        return cached[1], cached[2]
    q, info = rp.load_quotes(rt.store, lambda sha: rt.acquisitions.raw(rp.PROVIDER, sha),
                             dataset_id, version, instrument, a_s, b_s)
    request.app.state.replay_quotes = (key, q, info)
    return q, info


def _holdout_overlap(request: Request, doc: dict[str, Any]) -> int | None:
    """The active holdout cut when it now covers part of a stored replay."""
    inf = getattr(request.app.state, "infinity", None)
    if inf is None or not doc.get("instrument"):
        return None
    from research.infinity.holdout import HoldoutRegistry

    cut = HoldoutRegistry(inf.store).active_cut(doc["instrument"], doc["timeframe"])
    last = (doc.get("data") or {}).get("last_bar")
    return int(cut) if cut is not None and last is not None and last >= cut else None


@router.post("/replays", status_code=201)
def create_replay(request: Request, body: ReplayIn) -> dict[str, Any]:
    """Replay a Phase 08 rule on the stored quotes of a Dukascopy tick dataset's
    research rows (before any active Infinity holdout): signals at bar close,
    fills on the first quote after the latency, exits on the quotes. Paper
    only. Refused unless every hour's raw file is stored and the quotes rebuild
    the stored bars exactly. Bounded: at most 50,000 bars per replay."""
    rt = _rt(request)
    _dataset(rt, body.dataset_id, body.version)
    with _guard():
        bars = rt.datasets.load(body.dataset_id, body.version)
        rows, cut = research_rows(request.app.state, bars)
        start, end = _window(rows, body.start, body.end, rp.MAX_REPLAY_BARS)
        a_s, b_s = int(rows.t[start]), int(rows.t[end - 1]) + int(rows.step)
        q, info = _quotes(request, rt, body.dataset_id, body.version, rows.instrument, a_s, b_s)
        if info["missing_hours"]:
            raise AppError("quotes_incomplete", f"{len(info['missing_hours'])} hours of the "
                           "window have no stored raw file", 409,
                           {"items": info["missing_hours"][:20]})
        check = rp.rebuild_check(q, rows.slice(start, end), info["digits"])
        if not check["matched"]:
            raise AppError("quotes_do_not_rebuild", "the stored quotes do not rebuild the "
                           f"stored bars (first difference in {check['field']})", 409, check)
        cfg = rp.ReplayConfig(**body.model_dump(exclude={"dataset_id", "version", "strategy",
                                                         "start", "end"}))
        res = rp.run(body.strategy, rows, q, start=start, end=end, point=info["point"],
                     digits=info["digits"], cfg=cfg)
        doc, created = _replays(rt).save(res, {
            "dataset": f"{body.dataset_id}@{body.version}", "instrument": rows.instrument,
            "timeframe": rows.timeframe, "step_s": int(rows.step), "holdout_cut": cut,
            "research_rows": len(rows),
            "quotes_info": info, "rebuild": check})
    return jsonable({**doc, "created": created})


@router.get("/replays")
def list_replays(request: Request, limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    rt = _rt(request)
    out = []
    for d in _replays(rt).list(limit):
        cut = _holdout_overlap(request, d)
        if cut is not None:
            d = {**d, "summary": None, "withheld": f"an active holdout from {cut} now covers "
                 "part of this replay"}
        out.append(d)
    return {"replays": out}


def _replay(request: Request, rt: QuantRuntime, replay_id: str) -> dict[str, Any]:
    with _guard():
        doc = _replays(rt).get(replay_id)
    cut = _holdout_overlap(request, doc)
    if cut is not None:
        raise AppError("holdout_overlap", f"an active holdout from {cut} now covers part of "
                       "this replay; it is withheld until the holdout is retired", 409)
    return doc


@router.get("/replays/{replay_id}")
def get_replay(request: Request, replay_id: str) -> dict[str, Any]:
    return _replay(request, _rt(request), replay_id)


@router.get("/replays/{replay_id}/frames")
def replay_frames(
    request: Request,
    replay_id: str,
    from_ms: int | None = Query(None, ge=0),
    span_ms: int = Query(3_600_000, ge=1, le=rp.MAX_PAGE_SPAN_MS),
    max_frames: int = Query(600, ge=1, le=rp.MAX_PAGE_FRAMES),
) -> dict[str, Any]:
    """One page of the replay's quote stream for the player: thinned frames,
    the trade events in the page and the cursors of the next and previous
    pages. The quotes are read again from the raw files and must hash to the
    replay's recorded quotes."""
    rt = _rt(request)
    doc = _replay(request, rt, replay_id)
    ds, ver = doc["dataset"].split("@", 1)
    d = doc["data"]
    a_s, b_s = int(d["first_bar"]), int(d["last_bar"]) + int(doc["step_s"])
    with _guard():
        q, _ = _quotes(request, rt, ds, ver, doc["instrument"], a_s, b_s)
        if q.digest() != d["quotes_hash"]:
            raise AppError("quotes_changed", "the stored quotes no longer match this replay",
                           409)
        page = rp.frames(q, doc["trades"], a_s * 1000 if from_ms is None else from_ms,
                         span_ms, max_frames)
    return jsonable({"replay_id": replay_id, **page})


@router.post("/costs")
def measured_costs(request: Request, body: CostsIn) -> dict[str, Any]:
    """Measured trading costs on a window of a dataset's research rows: from
    the stored quotes of a Dukascopy tick dataset (spread, spread by UTC hour,
    mid drift during 0 to 1000 ms of latency), otherwise from a bar spread
    column; refused when the data hold no measured spread."""
    rt = _rt(request)
    _dataset(rt, body.dataset_id, body.version)
    with _guard():
        bars = rt.datasets.load(body.dataset_id, body.version)
        rows, cut = research_rows(request.app.state, bars)
        start, end = _window(rows, body.start, body.end, rp.MAX_REPLAY_BARS)
        win = rows.slice(start, end)
        try:
            rp.tick_acquisitions(rt.store, body.dataset_id, body.version)
        except rp.ReplayError as exc:
            if exc.code not in ("not_tick_data", "no_provenance", "no_raw_files"):
                raise
            out = {"kind": "bars", **rp.bar_costs(win)}
        else:
            a_s, b_s = int(win.t[0]), int(win.t[-1]) + int(win.step)
            q, info = _quotes(request, rt, body.dataset_id, body.version, rows.instrument,
                              a_s, b_s)
            out = {"kind": "quotes", "quotes_info": info,
                   **rp.measured_costs(q, win, info["point"])}
    return jsonable({"dataset": f"{body.dataset_id}@{body.version}", "holdout_cut": cut,
                     "research_rows": len(rows), "range": [start, end], **out})


# ------------------------------------------------------------ multi-market
def _focus_any(request: Request, items: list[tuple[str, str]], what: str) -> None:
    """M27: a comparison across markets needs one series that serves the focus;
    the other series are its context."""
    targets = focus_guard.targets(request.app.state)
    if targets and not any(focus.serves(targets, i, tf) for i, tf in items):
        names = ", ".join(f"{t['instrument']} {t['timeframe']}" for t in targets)
        raise AppError("outside_research_focus",
                       f"{what} has no series in the research focus ({names})", 409,
                       {"outside": [f"{i} {tf}" for i, tf in items], "targets": targets})


@router.post("/multimarket")
def multi_market(request: Request, body: MultiMarketIn) -> dict[str, Any]:
    """Bounded and synchronous: at most six series of at most 100,000 bars each
    after conversion to the common timeframe."""
    rt = _rt(request)
    series = []
    with _guard():
        for d in body.datasets:
            if not d.get("dataset_id") or not d.get("version"):
                raise AppError("invalid_request", "each dataset needs dataset_id and version", 400)
        refs = [f"{d['dataset_id']}@{d['version']}" for d in body.datasets]
        _focus_any(request, focus_guard.dataset_items(rt.datasets, refs), "this comparison")
        for d in body.datasets:
            qa = rt.store.latest_assessment(d["dataset_id"], d["version"])
            if qa is None:
                qa = rt.experiments._assess_existing(d["dataset_id"], d["version"])
            if not qa["eligibility"]["multi_market_research"]["eligible"]:
                raise AppError(
                    "dataset_gate_failed",
                    f"{d['dataset_id']}@{d['version']} is not eligible for multi-market research",
                    422,
                    {"reasons": qa["eligibility"]["multi_market_research"]["reasons"]},
                )
            series.append(rt.datasets.load(d["dataset_id"], d["version"]))
        target = (
            body.timeframe
            or max((b.timeframe for b in series), key=lambda tf: multimarket.timeframe_seconds(tf))
        ).upper()
        step = multimarket.timeframe_seconds(target)
        for b in series:
            if (b.t[-1] - b.t[0]) / step > MAX_MULTIMARKET_BARS:
                raise AppError(
                    "range_too_large",
                    f"{b.instrument} spans more than {MAX_MULTIMARKET_BARS} {target} bars; "
                    "choose a higher timeframe",
                    413,
                )
        return multimarket.analyze(series, target)


# ------------------------------------------------------ research focus (M27)
FOCUS = "research focus changes and target acquisitions are"
FOCUS_HISTORY_DAYS = 90


class FocusTargetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instrument: str = Field(min_length=1, max_length=32)
    timeframe: str = Field(min_length=2, max_length=4)


class FocusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Empty clears the focus.
    targets: list[FocusTargetIn] = Field(max_length=focus.MAX_TARGETS)


class FocusAcquireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: int = Field(default=FOCUS_HISTORY_DAYS, ge=1, le=366)
    follow: bool = True


def _focus_error(exc: focus.FocusError) -> AppError:
    return AppError(exc.code, str(exc), exc.status_code, exc.details)


@router.get("/focus/options")
def focus_options(request: Request) -> dict[str, Any]:
    """Every registered instrument with the timeframes its sources can serve,
    natively or by resampling a lower timeframe."""
    rt = _rt(request)
    return {"max_targets": focus.MAX_TARGETS, "instruments": focus.options(rt.providers)}


@router.get("/focus")
def get_focus(request: Request) -> dict[str, Any]:
    rt = _rt(request)
    current = rt.store.focus()
    return {
        "targets": current["targets"] if current else [],
        "set_by": current["set_by"] if current else None,
        "set_at": current["set_at"] if current else None,
        "history": rt.store.focus_history(10),
    }


@router.put("/focus")
def set_focus(request: Request, body: FocusIn) -> dict[str, Any]:
    """Replace the research focus (at most three pair and timeframe targets).
    Autonomous scans then read only the focus, and research on other
    instruments is refused until the focus changes."""
    actor = _trusted(request, FOCUS)
    rt = _rt(request)
    try:
        targets = focus.normalize([t.model_dump() for t in body.targets])
    except focus.FocusError as exc:
        raise _focus_error(exc) from exc
    rec = rt.store.add_focus(targets, actor)
    return {"targets": rec["targets"], "set_by": rec["set_by"], "set_at": rec["set_at"],
            "seq": rec["seq"]}


def _live_tested_optional(providers: dict[str, Any] | None) -> dict[str, bool]:
    """Live-tested flags are display metadata for the ranker; absent store = False."""
    return {pid: False for pid in (providers or {})}


def _history_source(
    inst: instruments.Instrument,
    timeframe: str,
    providers: dict[str, Any] | None = None,
) -> instruments.ProviderSymbol:
    """The history source chosen by the WP1 source ranker (a thin wrapper).

    A 29-day probe window keeps Kraken's most recent 720 bars inside its limit;
    the caller's requested range is checked and clamped by the acquisition
    itself, as before.
    """
    now = int(time.time())
    end = ranker.settled_end(inst.asset_class, now)
    start = end - 29 * 86400
    plan = ranker.rank(
        inst.symbol,
        timeframe,
        start,
        end,
        needs=(),
        providers=providers,
        live_tested=_live_tested_optional(providers),
        clock=time.time,
    )
    if plan.chosen is None:
        raise AppError("no_history_source", f"no keyless source holds {inst.symbol} history: "
                       + plan.reason, 409, {"plan": plan.to_dict()})
    m = inst.provider(plan.chosen)
    if m is None:
        raise AppError("no_history_source", f"no mapping for {plan.chosen}", 409)
    return m


def _feed_source(rt: QuantRuntime, inst: instruments.Instrument,
                 timeframe: str) -> instruments.ProviderSymbol | None:
    for m in inst.providers:
        p = rt.providers.get(m.provider_id)
        if p is not None and p.followable and timeframe in m.timeframes:
            return m
    for m in inst.providers:
        p = rt.providers.get(m.provider_id)
        if p is not None and p.followable:
            return m
    return None


@router.post("/focus/{symbol}/acquire", status_code=202)
def acquire_target(request: Request, symbol: str, body: FocusAcquireIn) -> dict[str, Any]:
    """Acquire history for a focus pair and, if asked, follow it. Starts no
    research: the owner starts cycles or programmes on the data afterwards."""
    actor = _trusted(request, FOCUS)
    rt = _rt(request)
    wf = _workflows(request)
    current = rt.store.focus()
    targets = current["targets"] if current else []
    with _guard():
        inst = instruments.get(symbol)
    target = next((t for t in targets if t["instrument"] == inst.symbol), None)
    if target is None:
        raise AppError("outside_research_focus",
                       f"{inst.symbol} is not in the research focus; set it as a target first",
                       409, {"targets": targets})
    tf = target["timeframe"]
    hist = _history_source(inst, tf, rt.providers)
    hist_tf = tf if tf in hist.timeframes else hist.timeframes[0]
    prov = rt.providers[hist.provider_id]
    now = int(time.time())
    end = now - now % 86400 if hist.provider_id == "dukascopy" else now - now % 3600
    start = end - body.days * 86400
    notes = []
    if hasattr(prov, "oldest_start"):
        oldest = prov.oldest_start(hist_tf)
        if start < oldest:
            start = oldest
            notes.append(f"{hist.provider_id} serves only its most recent bars; "
                         f"history starts at {oldest}")
    with _guard():
        acq, created = rt.acquisitions.create(
            provider_id=hist.provider_id, instrument=inst.symbol, timeframe=hist_tf,
            start=start, end=end, requested_by=f"focus:{actor}")
    if created:
        run_id = _start(wf, "quant.acquire", {"acquisition_id": acq["acquisition_id"]},
                        f"quant-acquire:{acq['acquisition_id']}:0", f"quant@{actor}")
        rt.acquisitions.attach_workflow(acq["acquisition_id"], run_id)
        acq = rt.acquisitions.get(acq["acquisition_id"])
    feed_out: dict[str, Any] | None = None
    if body.follow:
        src = _feed_source(rt, inst, tf)
        if src is None:
            notes.append(f"no followable keyless source for {inst.symbol}; no feed started")
        else:
            ftf = tf if tf in src.timeframes else src.timeframes[0]
            with _guard():
                feed, fcreated = rt.feeds.create(
                    provider_id=src.provider_id, instrument=inst.symbol, timeframe=ftf,
                    backfill_days=1.0, poll_s=max(900.0, float(timeframe_seconds(ftf))),
                    snapshot_every_s=86_400.0, requested_by=f"focus:{actor}")
            if fcreated:
                feed = _schedule_feed(rt, wf, feed, actor)
            feed_out = {"created": fcreated, "feed": feed}
    return {
        "target": target,
        "history": {"created": created, "acquisition": acq,
                    "resample_to": tf if hist_tf != tf else None},
        "follow": feed_out,
        "notes": notes,
        "research_started": False,
    }


# ------------------------------------------------------- cross-source check (M27)
class CrossCheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instrument: str = Field(min_length=1, max_length=32)
    datasets: list[str] = Field(
        min_length=1, max_length=crosscheck.MAX_SOURCES,
        description="dataset_id@version of stored datasets of this instrument")
    ecb: bool = True


ECB_CACHE_S = 3600.0


def _ecb_rates(request: Request, symbol: str, first: int, last: int) -> dict[str, Any] | None:
    """ECB reference rates over the datasets' span, cached for an hour per range."""
    from datetime import datetime, timezone

    import httpx

    if not reference.supported(symbol):
        return None
    a = datetime.fromtimestamp(first, tz=timezone.utc).date()
    b = datetime.fromtimestamp(last, tz=timezone.utc).date()
    ccy = tuple(c for c in reference.pair_rates(symbol, {})["currencies"])
    key = (ccy, a.isoformat(), b.isoformat())
    cache = getattr(request.app.state, "ecb_cache", None)
    if cache is None:
        cache = request.app.state.ecb_cache = {}
    hit = cache.get(key)
    if hit is None or time.time() - hit[0] > ECB_CACHE_S:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; THANOS-research/1.0)"}
        try:
            with httpx.Client(timeout=20.0, headers=headers, follow_redirects=False) as c:
                payload = reference.fetch(c, ccy, a, b)
            fixings = reference.parse_csv(payload) if payload else {}
        except reference.ReferenceRateError as exc:
            raise AppError("reference_unavailable", str(exc), 502) from exc
        hit = (time.time(), fixings)
        cache.clear()
        cache[key] = hit
    return reference.pair_rates(symbol, hit[1])


@router.post("/crosscheck")
def cross_check(request: Request, body: CrossCheckIn) -> dict[str, Any]:
    """Compare one instrument's stored datasets from different sources bar by
    bar, and with the ECB reference rate of each day, on their research rows
    (before any active Infinity holdout). Never blends or fills one source
    from another."""
    rt = _rt(request)
    with _guard():
        sym = instruments.get(body.instrument).symbol
        series = []
        cuts = {}
        for ref in body.datasets:
            dataset_id, _, version = ref.partition("@")
            if not version:
                raise AppError("invalid_request", f"{ref} is not dataset_id@version", 400)
            bars = rt.datasets.load(dataset_id, version)
            rows, cut = research_rows(request.app.state, bars)
            cuts[ref] = cut
            series.append((f"{bars.source}:{ref}", rows))
        if len({lbl.split(":", 1)[0] for lbl, _ in series}) < len(series):
            raise AppError("invalid_request", "each dataset must come from a different source", 400)
        ecb = None
        if body.ecb:
            first = min(int(b.t[0]) for _, b in series if len(b))
            last = max(int(b.t[-1]) for _, b in series if len(b))
            ecb = _ecb_rates(request, sym, first, last)
        try:
            out = crosscheck.check(sym, series, ecb)
        except crosscheck.CrossCheckError as exc:
            raise AppError("invalid_request", str(exc), 400) from exc
    if body.ecb and ecb is None:
        out["ecb_note"] = f"the ECB publishes no reference rate for {sym}"
    return jsonable({**out, "holdout_cuts": cuts})


# ---------------------------------------------------- test bench (WP2/WP3/WP5)
TEST_CONTROL = "quant test-bench requests and reproductions are"


class TestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instrument: str = Field(min_length=1, max_length=32)
    timeframe: str = Field(min_length=2, max_length=4)
    window: str | dict[str, Any] | None = Field(default="30d")
    needs: list[str] = Field(default_factory=list, max_length=4)
    strategy_ref: dict[str, Any] | None = Field(default=None)
    idea_candidate_id: str | None = Field(default=None, max_length=80)
    risk_per_trade: float = Field(default=0.01, gt=0, le=0.05)
    assumptions: dict[str, Any] = Field(default_factory=dict)
    depth: Literal["quick", "full"] = "quick"
    origin: Literal["human", "system"] = "human"


def _resolve_strategy(request: Request, ref: dict[str, Any]) -> dict[str, Any]:
    state = request.app.state
    inf = getattr(state, "infinity", None)
    amqi = getattr(state, "amqi", None)
    knowledge = getattr(inf, "store", None) or getattr(amqi, "store", None)
    research = getattr(inf, "research", None) or getattr(
        getattr(state, "discovery", None), "store", None
    )
    with _guard():
        return strategy_ref.resolve_strategy_ref(ref, knowledge=knowledge, research=research)


@router.post("/tests", status_code=202)
def create_test(request: Request, body: TestIn) -> dict[str, Any]:
    """Create a test-bench request and start its workflow. Names one instrument,
    timeframe, window and (optionally) a strategy; without a strategy the result
    is a data report only. Obeys the research focus."""
    actor = _trusted(request, TEST_CONTROL)
    rt = _rt(request)
    wf = _workflows(request)
    raw = body.model_dump()
    if raw.get("idea_candidate_id") and raw.get("strategy_ref") is None:
        raw["strategy_ref"] = {"idea_candidate_id": raw["idea_candidate_id"]}
    raw.pop("idea_candidate_id", None)
    if not focus_guard.targets(request.app.state):
        raise AppError(
            "no_research_focus",
            "a test needs a research focus; set at least one target first",
            409,
            {"cta": "set_focus"},
        )
    with _guard():
        inst = instruments.get(body.instrument)
    focus_guard.require(request.app.state, [(inst.symbol, body.timeframe.upper())], "this test")
    resolver = (lambda ref: _resolve_strategy(request, ref)) if raw.get("strategy_ref") else None
    with _guard():
        out = rt.tests.create(raw, requested_by=actor, resolver=resolver)
    test_id = out["test"]["test_id"]
    run_id = _start(wf, "quant.test", {"test_id": test_id},
                    f"quant-test:{test_id}:0", f"quant@{actor}")
    updated = rt.store.update_test(test_id, workflow_run_id=run_id)
    return {"created": True, "test": updated, "acquisitions": out["acquisitions"],
            "workflow_run_id": run_id}


@router.get("/tests")
def list_tests(request: Request, limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    rt = _rt(request)
    return {"tests": rt.tests.list(limit=limit)}


@router.get("/tests/{test_id}")
def get_test(request: Request, test_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return rt.tests.get(test_id)


@router.get("/tests/{test_id}/report")
def get_test_report(request: Request, test_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        t = rt.tests.get(test_id)
        if not t.get("report_id"):
            raise AppError("no_report", "this test has no report yet", 409)
        stored = rt.store.test_report(t["report_id"])
        if stored is None:
            raise AppError("no_report", "the stored report is missing", 404)
    body = dict(stored["body"])
    return jsonable({
        **body,
        "test_id": test_id,
        "report_id": stored["id"],
        "report_hash": stored["report_hash"],
        "deterministic_hash": stored["deterministic_hash"],
    })


@router.get("/tests/{test_id}/trades")
def get_test_trades(
    request: Request,
    test_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        t = rt.tests.get(test_id)
        if not t.get("report_id"):
            raise AppError("no_report", "this test has no report yet", 409)
        stored = rt.store.test_report(t["report_id"])
        if stored is None:
            raise AppError("no_report", "the stored report is missing", 404)
    return jsonable(qreport.trades_page(stored["body"], offset=offset, limit=limit))


@router.post("/tests/{test_id}/reproduce")
def reproduce_test(request: Request, test_id: str) -> dict[str, Any]:
    """Replay the same request on the stored dataset and compare hashes."""
    actor = _trusted(request, TEST_CONTROL)
    rt = _rt(request)
    with _guard():
        out = rt.tests.reproduce(test_id)
    out["requested_by"] = actor
    return jsonable(out)


@router.get("/command/summary")
def command_summary(request: Request) -> dict[str, Any]:
    """Cmd tab: focus, stored test counts (robust/rejected/running) and the
    newest reports. Every number comes from stored records."""
    rt = getattr(request.app.state, "quant", None)
    if rt is None:
        return {"status": "not_configured", "focus": [], "counts": {
            "running": 0, "rejected": 0, "robust": 0, "reports": 0}, "reports": []}
    current = rt.store.focus()
    recent = rt.store.test_reports(limit=10)
    return {
        "status": "configured",
        "focus": current["targets"] if current else [],
        "focus_seq": current["seq"] if current else 0,
        "counts": rt.store.test_counts(),
        "reports": [
            {
                "test_id": r["test_id"],
                "report_id": r["id"],
                "instrument": r["instrument"],
                "timeframe": r["timeframe"],
                "kind": r["kind"],
                "verdict": r["verdict"],
                "outcome": r["outcome"],
                "origin": r["origin"],
                "report_hash": r["report_hash"],
                "deterministic_hash": r["deterministic_hash"],
                "created_at": r["created_at"],
                "not_live": True,
            }
            for r in recent
        ],
        "latest_report_id": recent[0]["id"] if recent else None,
        "not_live": True,
    }
