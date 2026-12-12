"""Chart intelligence and autonomous market learning API (Phase 09).

Research jobs over stored datasets, their stored results, and the advisory
research context. ``/regimes/timeline`` (M23) returns timestamped regime
lanes of one dataset's research rows (before any active Infinity holdout).
Nothing here trades: the research context refuses live consumption,
approvals cannot name live execution, and no endpoint creates a trading
signal. Data is fetched only by an explicit ``/acquire`` job.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import AppError
from app.security.enforcement import acting_identity
from app.services import focus_guard
from app.services.discovery_runtime import DiscoveryRuntime
from app.services.holdout_view import research_rows
from research.discovery.bars import TIMEFRAMES, BarsError
from research.discovery.data_quality import DataRejected
from research.discovery.datasets import DatasetError
from research.discovery.engine import jsonable
from research.discovery.store import LivePromotionRefused, StoreError
from research.intelligence import (
    acquire,
    annotations,
    challenge,
    crossmarket,
    hypotheses,
    interface,
    liquidity,
    orchestrator,
    ranking,
    regimes,
    report,
    sessions,
    sr,
    structure,
    validation,
)
from research.intelligence.events import events_hash
from research.market_data.dukascopy import INSTRUMENTS as DUKASCOPY_INSTRUMENTS

router = APIRouter(prefix="/intelligence")

ID = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
VERSION_F = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9]+$")
SYMBOL = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_.]+$")


class DatasetRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = ID
    version: str = VERSION_F


class ResearchIn(DatasetRef):
    timeframe: str | None = None
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)
    timeframes: list[str] = Field(default_factory=lambda: ["H4", "D1"], max_length=6)
    depth: str = Field(default="standard", pattern="^(quick|standard|deep)$")
    objectives: list[str] = Field(default_factory=lambda: ["known", "novel"], max_length=2)
    compare_with: list[DatasetRef] = Field(default_factory=list, max_length=6)
    horizon: int = Field(default=10, ge=1, le=500)
    seed: int = 0
    priority: int = Field(default=0, ge=-10, le=10)


class ScanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    include: list[str] = Field(default_factory=list, max_length=50)
    exclude: list[str] = Field(default_factory=list, max_length=50)
    timeframes: list[str] = Field(default_factory=list, max_length=8)
    depth: str = Field(default="quick", pattern="^(quick|standard|deep)$")
    max_instruments: int = Field(default=10, ge=1, le=orchestrator.MAX_SCAN_INSTRUMENTS)
    horizon: int = Field(default=10, ge=1, le=500)
    seed: int = 0
    priority: int = Field(default=0, ge=-10, le=10)
    child_priority: int = Field(default=0, ge=-10, le=10)


class ScheduleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=96)
    scan: ScanIn
    interval_s: int = Field(ge=orchestrator.MIN_SCHEDULE_INTERVAL, le=30 * 86400)


class AcquireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = SYMBOL
    start: date
    end: date
    delay: float = Field(default=1.0, ge=0.5, le=30)


class ChartIn(DatasetRef):
    start: int = Field(default=0, ge=0)
    end: int | None = Field(default=None, ge=1)
    families: list[str] = Field(default_factory=lambda: ["structure", "liquidity"], max_length=3)
    outcomes: bool = False
    check_consistency: bool = False


class ReplayIn(ChartIn):
    frames: int = Field(default=100, ge=1, le=1000)
    step: int = Field(default=1, ge=1, le=100)


class TimelineIn(DatasetRef):
    # Omitted: the last TIMELINE_MAX_BARS research rows.
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=1)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


class ChallengeIn(DatasetRef):
    names: list[str] = Field(min_length=1, max_length=6)
    family: str = Field(default="structure", pattern="^(structure|liquidity)$")
    horizon: int = Field(default=10, ge=1, le=500)
    compare_with: list[DatasetRef] = Field(default_factory=list, max_length=4)
    cost_atr: float | None = Field(default=None, ge=0)
    seed: int = 0


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=3, max_length=2000)


class PatternViewIn(DatasetRef):
    horizon: int = Field(default=10, ge=1, le=500)


def _rt(request: Request) -> DiscoveryRuntime:
    rt = request.app.state.discovery
    if rt is None:
        raise AppError(
            "research_not_configured",
            "Set THANOS_RESEARCH_DATA_PATH to enable chart intelligence",
            status_code=503,
        )
    return rt


@contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except DataRejected as exc:
        raise AppError("dataset_rejected", str(exc), status_code=422) from exc
    except LivePromotionRefused as exc:
        raise AppError("live_trading_disabled", str(exc), status_code=403) from exc
    except (
        DatasetError,
        BarsError,
        StoreError,
        KeyError,
        ValueError,
        acquire.AcquisitionError,
        annotations.AnnotationError,
    ) as exc:
        raise AppError("invalid_research_request", str(exc), status_code=400) from exc


def _bars(rt: DiscoveryRuntime, ref: DatasetRef) -> Any:
    bars = rt.datasets.load(ref.dataset_id, ref.version)
    if len(bars) > rt.max_bars:
        raise AppError(
            "dataset_too_large", f"{len(bars)} bars exceeds the limit {rt.max_bars}", 413
        )
    return bars


def _job(rt: DiscoveryRuntime, job_id: str) -> dict[str, Any]:
    job = rt.store.job(job_id)
    if job is None:
        raise AppError("job_not_found", f"no research job {job_id}", status_code=404)
    return job


def _brief(job: dict[str, Any]) -> dict[str, Any]:
    return {
        k: job[k]
        for k in (
            "job_id",
            "kind",
            "status",
            "stage",
            "progress",
            "priority",
            "error",
            "requested_by",
            "created_at",
            "updated_at",
        )
    }


def _tfs(values: list[str]) -> list[str]:
    bad = [v for v in values if v.upper() not in TIMEFRAMES]
    if bad:
        raise AppError("invalid_research_request", f"unknown timeframes {bad}")
    return [v.upper() for v in values]


# status and evidence ----------------------------------------------------------------
@router.get("/status")
def status(request: Request) -> dict[str, object]:
    rt = request.app.state.discovery
    base: dict[str, object] = {
        "live_trading": False,
        "data_mode": "offline_historical",
        "modes": ["manual_instrument_research", "autonomous_market_discovery"],
        "steps": [
            {"step": i + 1, "name": n, "stages": list(g)}
            for i, (n, g) in enumerate(orchestrator.STEPS)
        ],
        "depths": sorted(orchestrator.DEPTHS),
    }
    if rt is None:
        return {"status": "not_configured", **base}
    return {"status": "ok", **base, "orchestrator": jsonable(rt.intelligence.status())}


@router.get("/evidence-levels")
def evidence_levels() -> dict[str, object]:
    return {
        "levels": list(validation.LEVELS),
        "rules": validation.LADDER_RULES,
        "note": "statistical validity is not tradability; economic usability after costs is "
        "a separate adversarial test",
    }


@router.get("/sessions")
def session_definitions() -> dict[str, object]:
    return {"definition": sessions.DEFINITION, "labels": list(sessions.LABELS)}


# jobs ---------------------------------------------------------------------------------------
@router.post("/research", status_code=201)
def manual_research(body: ResearchIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        cfg = orchestrator.manual_config(
            dataset_id=body.dataset_id,
            version=body.version,
            timeframe=body.timeframe,
            start=body.start,
            end=body.end,
            timeframes=_tfs(body.timeframes),
            depth=body.depth,
            objectives=body.objectives,
            compare_with=[c.model_dump() for c in body.compare_with],
            horizon=body.horizon,
            seed=body.seed,
        )
        job, created = rt.intelligence.submit(
            "manual", cfg, priority=body.priority, requested_by="api"
        )
    rt.intelligence.start()
    rt.store.audit("api", "intelligence.research", job["job_id"], {"created": created})
    return {
        "job": _brief(job),
        "created": created,
        "duplicate_of": None if created else job["job_id"],
    }


def _scan_focus(request: Request, scan: ScanIn, cfg: dict[str, Any]) -> list[dict[str, str]]:
    """M27: an autonomous scan reads the research focus, not every stored
    dataset. An empty ``include`` needs a focus; with a focus set, ``include``
    may only narrow it. Returns the targets the scan covers now."""
    targets = focus_guard.targets(request.app.state)
    if not scan.include and not targets:
        raise AppError(
            "no_research_focus",
            "set a target pair first (PUT /quant/focus); an autonomous scan no longer "
            "runs on every stored instrument",
            409,
        )
    if targets:
        names = {t["instrument"] for t in targets}
        bad = [s for s in scan.include if s.upper() not in names]
        if bad:
            raise AppError(
                "outside_research_focus",
                f"{', '.join(bad)} is outside the research focus "
                f"({', '.join(sorted(names))}); change the focus first",
                409,
                {"outside": bad, "targets": targets},
            )
        cfg["include"] = [s.upper() for s in scan.include]
        cfg["use_focus"] = True
    return orchestrator.focus_targets(targets, cfg["include"])


@router.post("/autonomous/scan", status_code=201)
def autonomous_scan(body: ScanIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    cfg = body.model_dump(exclude={"priority"})
    cfg["timeframes"] = _tfs(body.timeframes)
    covered = _scan_focus(request, body, cfg)
    if cfg.get("use_focus"):
        cfg["focus"] = covered
    with _guard():
        job, created = rt.intelligence.submit(
            "autonomous_scan", cfg, priority=body.priority, requested_by="api"
        )
    rt.intelligence.start()
    return {"job": _brief(job), "created": created}


@router.post("/autonomous/{action}")
def autonomous_control(action: str, request: Request) -> dict[str, object]:
    rt = _rt(request)
    orc = rt.intelligence
    if action == "start":
        orc.start()
    elif action == "stop":
        orc.stop(wait=5.0)
    elif action == "pause":
        orc.pause_all()
    elif action == "resume":
        orc.resume_all()
        orc.start()
    else:
        raise AppError("invalid_research_request", "action must be start|stop|pause|resume")
    rt.store.audit("api", f"intelligence.{action}", "orchestrator", {})
    return jsonable(orc.status())


@router.get("/universe")
def universe(request: Request, include: str = "", exclude: str = "") -> dict[str, object]:
    rt = _rt(request)
    inc = [s for s in include.split(",") if s] or None
    exc = [s for s in exclude.split(",") if s] or None
    return {
        "available": jsonable(rt.intelligence.availability(inc, exc)),
        "acquirable": sorted(DUKASCOPY_INSTRUMENTS),
    }


@router.get("/jobs")
def jobs(request: Request, status: str | None = None, limit: int = 100) -> dict[str, object]:
    rt = _rt(request)
    return {"jobs": [_brief(j) for j in rt.store.jobs(status=status, limit=min(limit, 500))]}


@router.get("/jobs/{job_id}")
def job(job_id: str, request: Request) -> dict[str, object]:
    return jsonable(_job(_rt(request), job_id))


@router.post("/jobs/{job_id}/{action}")
def job_control(job_id: str, action: str, request: Request) -> dict[str, object]:
    rt = _rt(request)
    _job(rt, job_id)
    fn = {
        "pause": rt.intelligence.pause,
        "resume": rt.intelligence.resume,
        "cancel": rt.intelligence.cancel,
    }.get(action)
    if fn is None:
        raise AppError("invalid_research_request", "action must be pause|resume|cancel")
    with _guard():
        out = fn(job_id)
    if action == "resume":
        rt.intelligence.start()
    rt.store.audit("api", f"intelligence.job.{action}", job_id, {})
    return _brief(out)


@router.post("/schedules", status_code=201)
def add_schedule(body: ScheduleIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    cfg = body.scan.model_dump(exclude={"priority"})
    # The schedule reads the focus each time it fires (use_focus).
    _scan_focus(request, body.scan, cfg)
    with _guard():
        sid = rt.intelligence.add_schedule(body.name, "autonomous_scan", cfg, body.interval_s)
    return {"schedule_id": sid}


@router.get("/schedules")
def schedules(request: Request) -> dict[str, object]:
    return {"schedules": jsonable(_rt(request).store.schedules())}


@router.post("/schedules/{schedule_id}/{action}")
def schedule_control(schedule_id: str, action: str, request: Request) -> dict[str, object]:
    rt = _rt(request)
    if action not in ("enable", "disable"):
        raise AppError("invalid_research_request", "action must be enable|disable")
    with _guard():
        rt.store.set_schedule(schedule_id, enabled=action == "enable")
    return {"schedule_id": schedule_id, "enabled": action == "enable"}


@router.post("/acquire", status_code=201)
def acquire_data(body: AcquireIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    sym = body.symbol.upper()
    if sym not in DUKASCOPY_INSTRUMENTS:
        raise AppError("invalid_research_request", f"{sym} is not in the acquisition allowlist")
    if body.end < body.start or (body.end - body.start).days + 1 > acquire.MAX_DAYS:
        raise AppError("invalid_research_request", f"1..{acquire.MAX_DAYS} days per job")
    cfg = {
        "symbol": sym,
        "start": body.start.isoformat(),
        "end": body.end.isoformat(),
        "delay": body.delay,
    }
    job, created = rt.intelligence.submit("acquire", cfg, requested_by="api")
    rt.intelligence.start()
    rt.store.audit("api", "intelligence.acquire", sym, cfg)
    return {
        "job": _brief(job),
        "created": created,
        "note": "fetches the Dukascopy archive; missing or failed days are recorded, never filled",
    }


# stored knowledge ---------------------------------------------------------------------------
@router.get("/profiles")
def profiles(request: Request, instrument: str | None = None) -> dict[str, object]:
    return {"profiles": jsonable(_rt(request).store.profiles(instrument=instrument))}


@router.get("/patterns")
def patterns(
    request: Request, instrument: str | None = None, level: str | None = None, limit: int = 100
) -> dict[str, object]:
    rows = _rt(request).store.pattern_evaluations(
        instrument=instrument, level=level, limit=min(limit, 500)
    )
    return {
        "patterns": [
            {
                "evaluation_id": r["evaluation_id"],
                "pattern_key": r["dna"]["pattern_key"],
                "name": r["dna"]["name"],
                "algorithm": r["dna"]["algorithm"],
                "algorithm_version": r["dna"].get("algorithm_version"),
                "instrument": r["instrument"],
                "timeframe": r["timeframe"],
                "dataset": r["dataset"],
                "series": r.get("series"),
                "evidence_level": r["evidence_level"],
                "sample_size": r["sample_size"],
                "reasons": r["reasons"],
            }
            for r in rows
        ]
    }


@router.get("/patterns/{pattern_key}")
def pattern(pattern_key: str, request: Request) -> dict[str, object]:
    rt = _rt(request)
    evals = rt.store.pattern_evaluations(pattern_key=pattern_key, limit=50)
    if not evals:
        raise AppError("pattern_not_found", f"no pattern {pattern_key}", status_code=404)
    return jsonable(
        {
            "pattern_key": pattern_key,
            "dna": evals[0]["dna"],
            "latest_level": evals[0]["evidence_level"],
            "evaluations": evals,
            "lineage": {
                "ancestry": rt.store.ancestry("pattern", pattern_key),
                "descendants": rt.store.descendants("pattern", pattern_key),
            },
            "approvals": rt.store.approvals(pattern_key),
        }
    )


@router.post("/patterns/{pattern_key}/view")
def pattern_view(pattern_key: str, body: PatternViewIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    evals = [e for e in rt.store.pattern_evaluations(pattern_key=pattern_key, limit=50)]
    with _guard():
        bars = _bars(rt, body)
    label = f"{body.dataset_id}@{body.version}"
    match = [e for e in evals if e["dataset"] == label]
    if not match:
        raise AppError("pattern_not_found", f"{pattern_key} was not evaluated on {label}", 404)
    pat = match[0]
    view = annotations.pattern_view(bars, pat, body.horizon)
    view["navigation"] = [
        {"index": o["index"], "window": [max(0, o["index"] - 30), o["index"] + body.horizon]}
        for o in pat["occurrences"][:200]
    ]
    return jsonable(view)


@router.post("/patterns/{pattern_key}/review", status_code=201)
def pattern_review(pattern_key: str, body: ReviewIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        aid = interface.request_review(
            rt.store, pattern_key, acting_identity(request, body.actor), body.reason
        )
    return {
        "approval_id": aid,
        "decision": interface.APPROVAL,
        "note": "permits an integration review only; it does not create a signal or "
        "enable live execution",
    }


@router.get("/hypotheses")
def hypotheses_list(
    request: Request, instrument: str | None = None, outcome: str | None = None
) -> dict[str, object]:
    return {
        "hypotheses": jsonable(
            _rt(request).store.hypotheses(instrument=instrument, outcome=outcome)
        ),
        "templates": sorted(hypotheses.TEMPLATES),
        "retest_reasons": list(hypotheses.RETEST_REASONS),
    }


@router.get("/relationships")
def relationships(
    request: Request, instrument: str | None = None, history: bool = False
) -> dict[str, object]:
    rt = _rt(request)
    ends: dict[str, int] = {}
    for d in rt.datasets.list():
        if d["end"]:
            ends[str(d["instrument"])] = max(ends.get(str(d["instrument"]), 0), int(d["end"]))
    rows = rt.store.relationships(instrument=instrument, latest=not history)
    for r in rows:
        r["status"] = crossmarket.edge_status(r, ends)
    return {
        "relationships": jsonable(rows),
        "note": "associations only; no relationship here is causal",
    }


@router.get("/negative-knowledge")
def negative(request: Request, instrument: str | None = None, q: str = "") -> dict[str, object]:
    return {"negative": jsonable(_rt(request).store.search_negative(q, instrument=instrument))}


@router.get("/rankings")
def rankings(request: Request) -> dict[str, object]:
    rt = _rt(request)
    mans = {}
    for d in rt.intelligence.availability():
        mans[str(d["instrument"])] = rt.datasets.get(d["dataset_id"], d["version"]).manifest
    return jsonable(ranking.rankings(rt.store, mans))


@router.get("/lineage/{kind}/{node_id}")
def lineage(kind: str, node_id: str, request: Request) -> dict[str, object]:
    rt = _rt(request)
    return {
        "ancestry": rt.store.ancestry(kind, node_id),
        "descendants": rt.store.descendants(kind, node_id),
    }


@router.get("/reports")
def reports(request: Request, subject: str | None = None) -> dict[str, object]:
    return {"reports": jsonable(_rt(request).store.reports(subject=subject))}


@router.get("/reports/{report_id}", response_model=None)
def report_get(report_id: str, request: Request, format: str = "json") -> Any:
    rep = _rt(request).store.report(report_id)
    if rep is None:
        raise AppError("report_not_found", f"no report {report_id}", status_code=404)
    if format == "md":
        return PlainTextResponse(report.to_markdown(rep), media_type="text/markdown")
    if format == "html":
        return HTMLResponse(report.to_html(rep))
    return jsonable(rep)


@router.get("/context/{instrument}")
def research_context(
    instrument: str, request: Request, timeframe: str | None = None
) -> dict[str, object]:
    return jsonable(interface.research_context(_rt(request).store, instrument.upper(), timeframe))


# chart ----------------------------------------------------------------------------------------
def _chart_events(bars: Any, families: list[str]) -> list:
    out = []
    for fam in families:
        if fam == "structure":
            out += structure.detect(bars)
        elif fam == "liquidity":
            out += liquidity.interactions(bars)
        elif fam == "support_resistance":
            out += sr.detect(bars)
        else:
            raise AppError(
                "invalid_research_request", "families: structure, liquidity, support_resistance"
            )
    return out


def _chart(rt: DiscoveryRuntime, body: ChartIn) -> tuple[Any, list, list, dict[str, Any]]:
    with _guard():
        bars = _bars(rt, body)
    end = min(body.end or len(bars), len(bars))
    if end - body.start > 3000:
        raise AppError("invalid_research_request", "a chart window holds at most 3000 bars")
    ev = _chart_events(bars, body.families)
    anns = annotations.from_events(ev)
    if body.outcomes:
        anns += annotations.outcome_labels(bars, ev)
    payload = annotations.chart_payload(bars, ev, anns, start=body.start, end=end)
    if body.check_consistency:
        payload["consistency"] = annotations.consistency_check(
            bars, lambda b: _chart_events(b, body.families), ev
        )
    return bars, ev, anns, payload


@router.post("/chart")
def chart(body: ChartIn, request: Request) -> dict[str, object]:
    _, _, _, payload = _chart(_rt(request), body)
    return jsonable(payload)


@router.post("/chart/html", response_class=HTMLResponse)
def chart_html(body: ChartIn, request: Request) -> HTMLResponse:
    _, ev, _, payload = _chart(_rt(request), body)
    findings = [
        {"index": e.index, "label": e.name}
        for e in ev
        if payload["range"][0] <= e.index < payload["range"][1]
    ][:200]
    return HTMLResponse(annotations.render_html(payload, findings))


@router.post("/replay")
def replay(body: ReplayIn, request: Request) -> dict[str, object]:
    bars, ev, anns, payload = _chart(_rt(request), body)
    frames = annotations.replay(bars, anns, start=body.start, step=body.step, frames=body.frames)
    return jsonable(
        {
            "frames": frames,
            "events_hash": events_hash(ev),
            "note": "retrospective annotations are never shown in a replay",
        }
    )


@router.post("/regimes/timeline")
def regime_timeline(body: TimelineIn, request: Request) -> dict[str, object]:
    """M23: trend, volatility, HMM, PELT and BOCPD lanes with timestamps for
    one window (at most 20,000 bars) of the dataset's research rows.
    Descriptive: nothing is stored, claimed or forecast."""
    rt = _rt(request)
    with _guard():
        bars = _bars(rt, body)
        rows, cut = research_rows(request.app.state, bars)
        end = len(rows) if body.end is None else min(body.end, len(rows))
        start = max(0, end - regimes.TIMELINE_MAX_BARS) if body.start is None else body.start
        if start >= end:
            raise ValueError("the window holds no research rows (start is at or after the end "
                             "or the holdout cut)")
        out = regimes.timeline(rows, start=start, end=end, seed=body.seed)
    return jsonable({"dataset": f"{body.dataset_id}@{body.version}", "holdout_cut": cut,
                     "research_rows": len(rows), **out})


@router.post("/challenge")
def run_challenge(body: ChallengeIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        bars = _bars(rt, body)
        others = {}
        for c in body.compare_with:
            ob = _bars(rt, c)
            if ob.timeframe == bars.timeframe:
                others[ob.instrument] = ob
    det = challenge.event_detector(body.names, body.family)
    idx, dirs = det(bars)
    res = challenge.challenge(
        bars,
        idx,
        dirs,
        horizon=body.horizon,
        detector=det,
        detector_family=lambda s: challenge.event_detector(body.names, body.family, s),
        other_instruments=others,
        cost_atr=body.cost_atr,
        seed=body.seed,
    )
    rt.store.record_experiment(
        kind="adversarial_finding",
        subject=",".join(body.names)[:64],
        dataset=f"{body.dataset_id}@{body.version}",
        dataset_hash=bars.content_hash(),
        series=bars.series,
        split={},
        params={"horizon": body.horizon, "family": body.family},
        seed=body.seed,
        metrics=jsonable(res),
        verdict=res["verdict"],
        reasons=res["failed"],
        agent="api",
    )
    return jsonable(res)


# dashboard (sections A-I) ------------------------------------------------------------------
@router.get("/dashboard")
def dashboard(request: Request) -> dict[str, object]:
    rt = request.app.state.discovery
    if rt is None:
        return {"status": "not_configured", "live_trading": False}
    store = rt.store
    jobs_ = store.jobs(limit=200)
    evals = store.pattern_evaluations(limit=500)
    levels: dict[str, int] = {}
    for e in evals:
        levels[e["evidence_level"]] = levels.get(e["evidence_level"], 0) + 1
    hyps = store.hypotheses(limit=500)
    outcomes: dict[str, int] = {}
    for h in hyps:
        outcomes[h["latest_outcome"]] = outcomes.get(h["latest_outcome"], 0) + 1
    rels = store.relationships(limit=200, latest=True)
    profs = store.profiles(limit=50)

    def bucket(states: tuple[str, ...]) -> list[dict[str, Any]]:
        return [_brief(j) for j in jobs_ if j["status"] in states][:50]

    return jsonable(
        {
            "status": "ok",
            "live_trading": False,
            "A_overview": {
                "orchestrator": rt.intelligence.status(),
                "datasets": len(rt.datasets.list()),
            },
            "B_jobs": {
                "active": bucket(("running", "queued", "paused")),
                "completed": bucket(("completed",)),
                "failed": bucket(("failed", "cancelled")),
            },
            "C_universe": rt.intelligence.availability(),
            "D_profiles": [
                {
                    "instrument": p["instrument"],
                    "timeframe": p["timeframe"],
                    "dataset": p["dataset"],
                    "series": p.get("series"),
                    "profile_version": p["profile_version"],
                    "persistence": p.get("persistence", {}).get("reading"),
                    "significant_tests": [
                        t["test"] for t in p.get("tests", []) if t["significant"]
                    ],
                }
                for p in profs
            ],
            "E_patterns": {
                "levels": levels,
                "recent": [
                    {
                        "pattern_key": e["dna"]["pattern_key"],
                        "name": e["dna"]["name"],
                        "instrument": e["instrument"],
                        "evidence_level": e["evidence_level"],
                        "series": e.get("series"),
                    }
                    for e in evals[:30]
                ],
            },
            "F_hypotheses": {
                "outcomes": outcomes,
                "recent": [
                    {
                        "hypothesis_id": h["hypothesis_id"],
                        "statement": h["statement"],
                        "instrument": h["instrument"],
                        "outcome": h["latest_outcome"],
                    }
                    for h in hyps[:30]
                ],
            },
            "G_relationships": [
                {
                    "pair": f"{r['a']}/{r['b']}",
                    "relationship": r["relationship"],
                    "r": r["correlation"].get("r"),
                }
                for r in rels[:30]
            ],
            "H_rankings_note": "GET /api/v1/intelligence/rankings; research priority, not trading "
            "opportunity",
            "I_knowledge": {
                "negative": len(store.search_negative(limit=500)),
                "reports": store.reports(limit=20),
            },
            "evidence_levels": list(validation.LEVELS),
            "generated_at": round(time.time(), 3),
        }
    )
