"""Discovery and intelligence engine API (Phase 08).

Offline research over datasets stored under THANOS_RESEARCH_DATA_PATH.
Endpoints are synchronous (FastAPI thread pool); cycles run on background
threads and are polled. There is no endpoint that trades: promotion to
``live`` is refused with 403 whatever the request says.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import AppError
from app.security.enforcement import acting_identity
from app.services.discovery_runtime import DiscoveryRuntime
from research.discovery import adversarial, causal, chart, discovery, portfolio, visual
from research.discovery.backtest import Costs, Simulator
from research.discovery.bars import TIMEFRAMES, BarsError, synthetic_walk
from research.discovery.data_quality import DataRejected
from research.discovery.datasets import DatasetError, parse_csv
from research.discovery.engine import AGENTS, STEPS, CycleConfig, jsonable
from research.discovery.features import log_returns
from research.discovery.store import LivePromotionRefused, StoreError
from research.discovery.strategy import StrategyError, complexity, fingerprint, validate

router = APIRouter(prefix="/discovery")

ID = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")


class DatasetRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = ID
    version: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9]+$")


class CsvIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = ID
    instrument: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_.]+$")
    timeframe: str = Field(min_length=2, max_length=3)
    source: str = Field(min_length=1, max_length=80)
    csv: str = Field(min_length=1, max_length=60_000_000)
    time_unit: str = Field(default="s", pattern="^(s|ms)$")


class SyntheticIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = ID
    bars: int = Field(default=3000, ge=200, le=100_000)
    seed: int = 0
    timeframe: str = "H1"


class ResampleIn(DatasetRef):
    timeframe: str


class ChartIn(DatasetRef):
    horizon: int = Field(default=10, ge=1, le=500)
    higher_timeframe: str | None = None
    detectors: list[str] | None = None
    seed: int = 0


class PatternsIn(DatasetRef):
    methods: list[str] | None = None
    horizon: int = Field(default=10, ge=1, le=500)
    seed: int = 0


class CausalIn(DatasetRef):
    max_lag: int = Field(default=3, ge=1, le=20)


class CostsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spread: float | None = Field(default=None, ge=0)
    slippage: float = Field(default=0.0, ge=0)
    commission_rate: float = Field(default=0.0, ge=0, le=0.01)
    entry_delay: int = Field(default=1, ge=1, le=50)


class BacktestIn(DatasetRef):
    spec: dict[str, Any]
    costs: CostsIn = CostsIn()
    risk_per_trade: float = Field(default=0.01, gt=0, le=0.05)
    higher_timeframe: str | None = None
    max_candles: int = Field(default=3000, ge=50, le=20_000)
    method: str = Field(default="manual", max_length=64)
    parents: list[str] = Field(default_factory=list, max_length=10)


class ReplayIn(DatasetRef):
    spec: dict[str, Any]
    costs: CostsIn = CostsIn()
    indices: list[int] = Field(min_length=1, max_length=500)


class AdversarialIn(DatasetRef):
    spec: dict[str, Any]
    costs: CostsIn = CostsIn()
    seed: int = 0
    trials: int = Field(default=1, ge=1, le=100_000)


class PortfolioIn(DatasetRef):
    specs: list[dict[str, Any]] = Field(min_length=2, max_length=12)
    costs: CostsIn = CostsIn()


class PromoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: str = Field(min_length=1, max_length=32)
    approver: str = Field(default="local-operator", min_length=1, max_length=80)


class CycleIn(DatasetRef):
    seed: int = 0
    horizon: int = Field(default=10, ge=1, le=500)
    higher_timeframe: str | None = "H4"
    generators: list[str] | None = None
    costs: CostsIn = CostsIn()


def _rt(request: Request) -> DiscoveryRuntime:
    rt = request.app.state.discovery
    if rt is None:
        raise AppError(
            "research_not_configured",
            "Set THANOS_RESEARCH_DATA_PATH to enable the discovery engine",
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
    except (DatasetError, BarsError, StrategyError, StoreError, KeyError, ValueError) as exc:
        raise AppError("invalid_research_request", str(exc), status_code=400) from exc


def _bars(rt: DiscoveryRuntime, ref: DatasetRef) -> Any:
    bars = rt.datasets.load(ref.dataset_id, ref.version)
    if len(bars) > rt.max_bars:
        raise AppError(
            "dataset_too_large",
            f"{len(bars)} bars exceeds the limit {rt.max_bars}",
            status_code=413,
        )
    return bars


def _costs(c: CostsIn) -> Costs:
    return Costs(**c.model_dump())


def _out(value: Any) -> Any:
    return jsonable(value)


@router.get("/status")
def status(request: Request) -> dict[str, object]:
    rt = request.app.state.discovery
    return {
        "status": "ok" if rt is not None else "not_configured",
        "data_mode": "offline_historical",
        "live_trading": False,
        "agents": len(AGENTS),
        "steps": len(STEPS),
        "datasets": len(rt.datasets.list()) if rt is not None else 0,
    }


@router.get("/agents")
def agents() -> dict[str, object]:
    return {
        "agents": [
            {
                "agent_id": a.agent_id,
                "name": a.name,
                "responsibility": a.responsibility,
                "steps": [{"step": s, "name": STEPS[s]} for s in a.steps],
            }
            for a in AGENTS
        ],
        "steps": [{"step": k, "name": v} for k, v in STEPS.items()],
    }


@router.get("/datasets")
def datasets(request: Request) -> dict[str, object]:
    return {"datasets": _out(_rt(request).datasets.list())}


@router.post("/datasets/csv", status_code=201)
def import_csv(body: CsvIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    if body.timeframe.upper() not in TIMEFRAMES:
        raise AppError("invalid_research_request", f"timeframe must be one of {sorted(TIMEFRAMES)}")
    with _guard():
        bars = parse_csv(
            body.csv,
            instrument=body.instrument,
            timeframe=body.timeframe,
            source=body.source,
            time_unit=body.time_unit,
        )
        v = rt.datasets.save(body.dataset_id, bars, notes="csv import")
    rt.store.audit(
        "api",
        "dataset.import",
        f"{body.dataset_id}@{v.version}",
        {"accepted": v.manifest["accepted"]},
    )
    return _out(
        {
            "dataset_id": v.dataset_id,
            "version": v.version,
            "accepted": v.manifest["accepted"],
            "quality": v.manifest["quality"],
        }
    )


@router.post("/datasets/synthetic", status_code=201)
def synthetic(body: SyntheticIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        v = rt.datasets.save(
            body.dataset_id,
            synthetic_walk(body.bars, seed=body.seed, timeframe=body.timeframe),
            notes="synthetic random walk for offline testing; not market data",
        )
    return _out(
        {
            "dataset_id": v.dataset_id,
            "version": v.version,
            "accepted": v.manifest["accepted"],
            "series": "synthetic",
            "quality": v.manifest["quality"],
        }
    )


@router.get("/datasets/{dataset_id}/{version}")
def dataset(dataset_id: str, version: str, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        return _out(
            {
                "manifest": rt.datasets.get(dataset_id, version).manifest,
                "lineage": rt.datasets.lineage(dataset_id, version),
            }
        )


@router.post("/datasets/resample", status_code=201)
def resample_dataset(body: ResampleIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        v = rt.datasets.derive_timeframe(body.dataset_id, body.version, body.timeframe)
    return _out(
        {
            "dataset_id": v.dataset_id,
            "version": v.version,
            "accepted": v.manifest["accepted"],
            "parent": v.manifest["parent"],
            "transform": v.manifest["transform"],
        }
    )


@router.post("/chart")
def chart_scan(body: ChartIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        bars = _bars(rt, body)
        unknown = [d for d in body.detectors or [] if d not in chart.DETECTORS]
        if unknown:
            raise ValueError(f"unknown detectors {unknown}")
        res = chart.analyze(
            bars,
            horizon=body.horizon,
            seed=body.seed,
            detectors=body.detectors,
            higher_timeframe=body.higher_timeframe,
            n_perm=0,
        )
        records = [p.to_dict(max_occurrences=100) for p in res["patterns"]]
        for r in records:
            rt.store.save_pattern(_out(r))
    rt.store.audit(
        "chart_research",
        "chart.scan",
        f"{body.dataset_id}@{body.version}",
        {"patterns": len(records)},
    )
    return _out({**{k: v for k, v in res.items() if k != "patterns"}, "patterns": records})


@router.post("/patterns")
def patterns(body: PatternsIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        bars = _bars(rt, body)
        unknown = [m for m in body.methods or [] if m not in discovery.METHODS]
        if unknown:
            raise ValueError(f"unknown methods {unknown}")
        res = discovery.discover(
            bars, methods=body.methods, seed=body.seed, horizon=body.horizon, n_perm=0
        )
    rt.store.audit(
        "pattern_discovery",
        "patterns.discover",
        f"{body.dataset_id}@{body.version}",
        {"tested": res["tested"], "accepted": len(res["accepted"])},
    )
    return _out(res)


@router.get("/patterns/stored")
def stored_patterns(
    request: Request, name: str | None = None, min_confidence: str | None = None
) -> dict[str, object]:
    if min_confidence not in (None, "none", "low", "moderate", "high"):
        raise AppError(
            "invalid_research_request", "min_confidence must be none, low, moderate or high"
        )
    return {"patterns": _rt(request).store.patterns(name=name, min_confidence=min_confidence)}


@router.post("/causal")
def causal_scan(body: CausalIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    import numpy as np

    with _guard():
        bars = _bars(rt, body)
        r = log_returns(bars.close)
        data = {
            "return": r,
            "abs_return": np.abs(r),
            "range_change": np.diff(
                np.log(np.maximum(bars.high - bars.low, 1e-12)), prepend=np.nan
            ),
        }
        if np.any(bars.volume > 0):
            data["volume_change"] = np.diff(np.log(np.maximum(bars.volume, 1e-9)), prepend=np.nan)
        res = causal.analyze(data, max_lag=body.max_lag, regimes=chart.regimes(bars)["volatility"])
    rt.store.audit("causal_research", "causal.analyze", f"{body.dataset_id}@{body.version}", {})
    return _out(res)


@router.post("/backtests")
def backtest(body: BacktestIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        bars = _bars(rt, body)
        spec = validate(body.spec)
        res = Simulator(
            bars, spec, costs=_costs(body.costs), risk_per_trade=body.risk_per_trade
        ).run()
        payload = visual.chart_payload(
            bars, res, higher_timeframe=body.higher_timeframe, max_candles=body.max_candles
        )
        problems = visual.verify_payload(payload, res, bars)
        fp = fingerprint(spec)
        dna = rt.store.register_strategy(
            genome=spec,
            version_id=fp,
            method=body.method,
            seed=0,
            complexity=complexity(spec),
            parents=body.parents,
            created_by="api",
        )
        if rt.store.status(fp) == "draft":
            rt.store.transition(fp, "backtested", "api", {"full_period": res.metrics})
        exp = rt.store.record_experiment(
            kind="backtest_full",
            subject=fp,
            dataset=res.dataset,
            dataset_hash=bars.content_hash(),
            series=bars.series,
            split={},
            params={
                "spec": spec,
                "costs": body.costs.model_dump(),
                "risk_per_trade": body.risk_per_trade,
            },
            seed=0,
            metrics=res.metrics,
            verdict="recorded",
            reasons=[],
            agent="api",
        )
    return _out(
        {
            "strategy": {
                "version_id": fp,
                "strategy_id": dna["strategy_id"],
                "status": rt.store.status(fp),
            },
            "experiment_id": exp["id"],
            "result": res.to_dict(include_equity=False),
            "chart": payload,
            "chart_matches_records": not problems,
            "chart_problems": problems,
        }
    )


@router.post("/backtests/render", response_class=HTMLResponse)
def render(body: BacktestIn, request: Request) -> HTMLResponse:
    rt = _rt(request)
    with _guard():
        bars = _bars(rt, body)
        res = Simulator(
            bars, validate(body.spec), costs=_costs(body.costs), risk_per_trade=body.risk_per_trade
        ).run()
        payload = visual.chart_payload(bars, res, max_candles=body.max_candles)
    return HTMLResponse(visual.render_html(_out(payload)))


@router.post("/replay")
def replay(body: ReplayIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        bars = _bars(rt, body)
        frames = visual.replay(bars, validate(body.spec), body.indices, costs=_costs(body.costs))
    return _out({"frames": frames})


@router.post("/adversarial")
def adversarial_test(body: AdversarialIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        bars = _bars(rt, body)
        spec = validate(body.spec)
        rep = adversarial.attack(
            bars, spec, costs=_costs(body.costs), seed=body.seed, trials=body.trials
        )
        rt.store.record_experiment(
            kind="adversarial",
            subject=fingerprint(spec),
            dataset=rep["dataset"],
            dataset_hash=bars.content_hash(),
            series=bars.series,
            split={},
            params={"costs": body.costs.model_dump(), "trials": body.trials},
            seed=body.seed,
            metrics={"tests": rep["tests"]},
            verdict=rep["verdict"],
            reasons=rep["failed"],
            agent="adversarial_testing",
        )
    return _out(rep)


@router.post("/portfolio")
def portfolio_view(body: PortfolioIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        bars = _bars(rt, body)
        rets, pos = {}, {}
        for spec in body.specs:
            res = Simulator(bars, validate(spec), costs=_costs(body.costs)).run()
            fp = fingerprint(spec)
            rets[fp], pos[fp] = portfolio.returns_and_positions(res, len(bars))
        out = portfolio.analyze(
            rets,
            pos,
            instruments={k: bars.instrument for k in rets},
            per_year=260 * 86400 / bars.step,
        )
    return _out(out)


@router.get("/negative")
def negative(
    request: Request,
    q: str = "",
    instrument: str | None = None,
    kind: str | None = None,
    limit: int = 50,
) -> dict[str, object]:
    return {
        "records": _rt(request).store.search_negative(q, instrument, kind, min(max(limit, 1), 500))
    }


@router.get("/strategies")
def strategies(request: Request, limit: int = 100) -> dict[str, object]:
    return {"strategies": _rt(request).store.list_strategies(min(max(limit, 1), 500))}


@router.get("/strategies/{version_id}")
def strategy(version_id: str, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        return {"strategy": rt.store.strategy(version_id)}


@router.get("/lineage/{strategy_id}")
def lineage(strategy_id: str, request: Request) -> dict[str, object]:
    return {"versions": _rt(request).store.lineage(strategy_id)}


@router.post("/strategies/{version_id}/promote")
def promote(version_id: str, body: PromoteIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        rt.store.strategy(version_id)
        status_ = rt.store.promote(version_id, body.target, acting_identity(request, body.approver))
    return {
        "version_id": version_id,
        "status": status_,
        "note": "paper candidate only; there is no live promotion in this build",
    }


@router.post("/cycles", status_code=202)
def start_cycle(body: CycleIn, request: Request) -> dict[str, object]:
    rt = _rt(request)
    with _guard():
        rt.datasets.get(body.dataset_id, body.version)
        cfg = CycleConfig(
            dataset_id=body.dataset_id,
            version=body.version,
            seed=body.seed,
            horizon=body.horizon,
            higher_timeframe=body.higher_timeframe,
            costs=body.costs.model_dump(),
        )
        if body.generators is not None:
            from research.discovery.generation import GENERATORS

            allowed = set(GENERATORS) | {"bayesian_optimization", "evolution_strategy"}
            unknown = [g for g in body.generators if g not in allowed]
            if unknown:
                raise ValueError(f"unknown generators {unknown}")
            cfg.generators = body.generators
        cycle_id = rt.engine.start(cfg)
    return {"cycle_id": cycle_id, "status": "queued"}


@router.get("/cycles")
def cycles(request: Request) -> dict[str, object]:
    return {"cycles": _rt(request).store.cycles()}


@router.get("/cycles/{cycle_id}")
def cycle(cycle_id: str, request: Request) -> dict[str, object]:
    cyc = _rt(request).store.load_cycle(cycle_id)
    if cyc is None:
        raise AppError("cycle_not_found", "No such cycle", status_code=404)
    return _out(cyc)


@router.post("/cycles/{cycle_id}/cancel")
def cancel_cycle(cycle_id: str, request: Request) -> dict[str, object]:
    return {"cycle_id": cycle_id, "cancel_requested": _rt(request).engine.cancel(cycle_id)}


@router.post("/cycles/{cycle_id}/resume", status_code=202)
def resume_cycle(cycle_id: str, request: Request) -> dict[str, object]:
    rt = _rt(request)
    try:
        rt.engine.resume(cycle_id)
    except KeyError as exc:
        raise AppError("cycle_not_found", "No such cycle", status_code=404) from exc
    return {"cycle_id": cycle_id, "status": "resumed"}


@router.get("/experiments")
def experiments(
    request: Request, subject: str | None = None, kind: str | None = None, limit: int = 100
) -> dict[str, object]:
    return _out(
        {"experiments": _rt(request).store.experiments(subject, kind, min(max(limit, 1), 500))}
    )


@router.get("/audit")
def audit(request: Request, action: str | None = None, limit: int = 100) -> dict[str, object]:
    return _out({"audit": _rt(request).store.audit_log(min(max(limit, 1), 500), action)})
