"""Immutable test reports for the THANOS Command test bench (WP2/WP3/WP4).

One report is canonical JSON built from stored evidence only: dataset
provenance and quality, the Phase 08 backtest result (if a strategy was
tested), the risk profile replay, labelled costs, a report-only bootstrap
stress and server-computed chart series. Nothing here computes a number the
UI would otherwise compute; the Android screen renders this body.

Two hashes are kept:

* ``report_hash``: SHA-256 of the canonical JSON of every field (including
  timestamps). A changed report fails this hash.
* ``deterministic_hash``: SHA-256 of the same body without timestamps, so two
  runs of the same request can be compared for reproduction.

The verdict is read from the Phase 13 ladder, never computed here: a report is
``HISTORICAL ONLY`` unless a ladder record already says ``paper_eligible`` or
above. ``NOT LIVE`` is always present.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import numpy as np

from research.discovery.backtest import BacktestResult
from research.discovery.bars import Bars, timeframe_seconds
from research.quant import instruments, quality
from research.quant.store import dumps

SCHEMA = "thanos.test_report.v1"
SIM_LABEL = "simulated"
NOT_LIVE = "NOT LIVE"
HISTORICAL = "HISTORICAL ONLY"
PAPER_ELIGIBLE = "PAPER ELIGIBLE"
PAPER_STATES = (
    "paper_eligible",
    "paper_testing",
    "paper_validated",
    "human_review_required",
)
_TIMESTAMPS = ("created_at", "generated_at", "at", "timestamp")


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=_default)


def _default(obj: Any) -> Any:
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    return str(obj)


def report_hash(body: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(body).encode()).hexdigest()


def _strip_timestamps(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_timestamps(v) for k, v in value.items() if k not in _TIMESTAMPS}
    if isinstance(value, list):
        return [_strip_timestamps(v) for v in value]
    return value


def deterministic_hash(body: dict[str, Any]) -> str:
    return report_hash(_strip_timestamps(body))


def verdict_for(ladder_state: str | None) -> dict[str, Any]:
    """Read the ladder state; never promote. ``PAPER ELIGIBLE`` needs a record."""
    eligible = ladder_state in PAPER_STATES
    return {
        "label": PAPER_ELIGIBLE if eligible else HISTORICAL,
        "history_only": not eligible,
        "paper_eligible": eligible,
        "ladder_state": ladder_state,
        "not_live": True,
        "text": NOT_LIVE if not eligible else f"{PAPER_ELIGIBLE} · {NOT_LIVE}",
    }


def _round(value: Any, digits: int = 6) -> Any:
    if isinstance(value, float):
        if not np.isfinite(value):
            return None
        return round(value, digits)
    if isinstance(value, dict):
        return {k: _round(v, digits) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_round(v, digits) for v in value]
    if isinstance(value, np.generic):
        return _round(value.item(), digits)
    return value


def _equity_curve(equity: np.ndarray, limit: int = 500) -> list[dict[str, float]]:
    eq = equity[np.isfinite(equity)]
    if len(eq) == 0:
        return []
    if len(eq) > limit:
        idx = np.linspace(0, len(eq) - 1, limit).astype(int)
        eq = eq[idx]
    return [{"i": i, "equity": round(float(x), 4)} for i, x in enumerate(eq)]


def _underwater(equity: np.ndarray, initial: float, limit: int = 500) -> list[dict[str, float]]:
    eq = equity[np.isfinite(equity)]
    if len(eq) == 0:
        return []
    curve = np.concatenate(([initial], eq))
    peak = np.maximum.accumulate(curve)
    dd = np.where(peak > 0, 1.0 - curve / peak, 0.0)
    if len(dd) > limit:
        idx = np.linspace(0, len(dd) - 1, limit).astype(int)
        dd = dd[idx]
    return [{"i": i, "drawdown": round(float(x), 6)} for i, x in enumerate(dd)]


def _price_entries(bars: Bars, result: BacktestResult, limit: int = 300) -> dict[str, Any]:
    if len(bars) == 0:
        return {"bars": [], "trades": [], "omitted": True, "reason": "no bars"}
    trades = result.trades[-5:]
    if trades and len(bars) > limit:
        first = max(0, min(t.entry_index for t in trades) - 10)
        last = min(len(bars), max(t.exit_index for t in trades) + 11)
        if last - first > limit:
            last = min(len(bars), first + limit)
    else:
        first = max(0, len(bars) - limit)
        last = len(bars)
    rows = [
        {
            "i": int(i - first),
            "t": int(bars.t[i]),
            "open": round(float(bars.open[i]), 6),
            "high": round(float(bars.high[i]), 6),
            "low": round(float(bars.low[i]), 6),
            "close": round(float(bars.close[i]), 6),
        }
        for i in range(first, last)
    ]
    marks = [
        {
            "trade_id": t.trade_id,
            "direction": int(t.direction),
            "entry_i": int(t.entry_index - first),
            "exit_i": int(t.exit_index - first),
            "entry_time": int(t.entry_time),
            "exit_time": int(t.exit_time),
            "entry_price": round(float(t.entry_price), 6),
            "exit_price": round(float(t.exit_price), 6),
            "exit_reason": t.exit_reason,
        }
        for t in trades
        if first <= t.entry_index < last
    ]
    return {
        "bars": rows,
        "trades": marks,
        "omitted": False,
        "sample": len(trades),
        "note": f"last {len(trades)} trades around at most {limit} bars",
    }


def _histogram(trades: list[Any], bins: int = 10) -> dict[str, Any]:
    if not trades:
        return {"bins": [], "counts": [], "omitted": True, "reason": "no trades"}
    values = np.array([t.r_multiple for t in trades], dtype=float)
    lo, hi = float(values.min()), float(values.max())
    if not np.isfinite(lo) or not np.isfinite(hi):
        return {"bins": [], "counts": [], "omitted": True, "reason": "no finite returns"}
    if lo == hi:
        lo, hi = lo - 0.5, hi + 0.5
    counts, edges = np.histogram(values, bins=bins, range=(lo, hi))
    return {
        "bins": [round(float(x), 6) for x in edges],
        "counts": [int(x) for x in counts],
        "omitted": False,
        "unit": "R multiple per trade",
    }


def _stress(
    trades: list[Any], risk_per_trade: float, runs: int = 500, seed: int = 0
) -> dict[str, Any]:
    """Bootstrap the trade sequence and report drawdown percentiles (report only)."""
    if not trades:
        return {
            "status": "not_run",
            "reason": "no trades",
            "report_only": True,
        }
    r = np.array([float(t.r_multiple) for t in trades], dtype=float)
    rng = np.random.default_rng(seed)
    dds = np.empty(runs, dtype=float)
    for n in range(runs):
        sample = r[rng.integers(0, len(r), len(r))]
        equity = np.concatenate(([1.0], np.cumprod(1.0 + sample * risk_per_trade)))
        peak = np.maximum.accumulate(equity)
        dds[n] = float(np.max(1.0 - equity / peak)) if len(equity) else 0.0
    return {
        "status": "ok",
        "method": "bootstrap of the trade sequence (R multiples, fixed seed)",
        "runs": runs,
        "seed": seed,
        "report_only": True,
        "max_drawdown_percentiles": {
            "p50": _round(float(np.percentile(dds, 50))),
            "p90": _round(float(np.percentile(dds, 90))),
            "p95": _round(float(np.percentile(dds, 95))),
        },
        "note": "report only: the stress test never changes risk limits or promotes a strategy",
    }


def replay_risk_hits(
    result: BacktestResult,
    profile: dict[str, Any] | None,
    *,
    symbol_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Replay every simulated trade through ``research.trading.risk.evaluate``
    against the immutable active profile. Report-only: counts the failed
    checks; never relaxes a limit."""
    from research.trading.contracts import SymbolSpec
    from research.trading.risk import (
        AccountState,
        MarketState,
        OrderIntent,
        RiskContext,
        evaluate,
    )

    if profile is None:
        return {
            "status": "unavailable",
            "reason": "no active risk profile was provided",
            "trades_checked": 0,
            "limit_hits": {},
            "approved": 0,
        }
    try:
        inst = instruments.get(result.instrument)
        base_spec = SymbolSpec(
            symbol=inst.symbol,
            source="instrument_registry",
            as_of=0.0,
            digits=inst.price_precision,
            point=inst.tick_size,
            tick_size=inst.tick_size,
            tick_value=None,
            asset_class=inst.asset_class,
        )
        if symbol_spec:
            base_spec = SymbolSpec.from_dict(symbol_spec)
    except Exception:
        base_spec = SymbolSpec(symbol=result.instrument, source="unavailable", as_of=0.0)
    counts: dict[str, int] = {}
    approved = 0
    equity = float(result.initial_equity)
    for i, t in enumerate(result.trades):
        account = AccountState(
            equity=equity,
            balance=equity,
            margin_used=0.0,
            free_margin=equity,
            as_of=float(t.entry_time),
            day_start_equity=equity,
            week_start_equity=equity,
            peak_equity=equity,
        )
        spread = 0.0
        if result.costs.get("spread") is not None:
            spread = float(result.costs["spread"])
        market = MarketState(
            bid=float(t.entry_price),
            ask=float(t.entry_price) + spread,
            as_of=float(t.entry_time),
            market_open=True,
            typical_spread=spread if spread > 0 else None,
        )
        intent = OrderIntent(
            symbol=result.instrument,
            direction=int(t.direction),
            entry=float(t.entry_price),
            stop=float(t.stop),
            target=float(t.target),
            volume=abs(float(t.size)),
            strategy_version=result.strategy_fingerprint,
            account_id="report-replay",
        )
        ctx = RiskContext(
            now=float(t.entry_time),
            account=account,
            positions=[],
            market=market,
            spec=base_spec,
        )
        out = evaluate(profile, intent, ctx)
        if out["approved"]:
            approved += 1
        else:
            for name in out["failed"]:
                counts[name] = counts.get(name, 0) + 1
        equity = max(0.01, equity + float(t.pnl))
    return {
        "status": "ok",
        "trades_checked": len(result.trades),
        "limit_hits": counts,
        "approved": approved,
        "note": "report only: the simulated trades were replayed against the active profile",
    }


def _costs_section(
    request: dict[str, Any], bars: Bars | None, result: BacktestResult | None
) -> dict[str, Any]:
    assumptions = dict(request.get("assumptions") or {})
    fixed_spread = assumptions.get("fixed_spread")
    commission = float(assumptions.get("commission_rate") or 0.0)
    slippage = float(assumptions.get("slippage") or 0.0)
    has_spread = (
        bars is not None and bars.spread is not None and bool(np.isfinite(bars.spread).any())
    )
    if fixed_spread is not None:
        spread_source = "fixed_assumption"
    elif has_spread:
        spread_source = "measured"
    else:
        spread_source = "unavailable"
    labels = [
        f"commission_rate={commission} (labelled assumption)",
        f"slippage={slippage} (labelled assumption)",
    ]
    if spread_source == "measured":
        labels.append("spread: measured from the stored spread column")
    elif spread_source == "fixed_assumption":
        labels.append(f"spread: fixed assumption {fixed_spread} price units (not measured)")
    else:
        labels.append("spread: unavailable; 0.0 was assumed for the simulated fills")
    if result is not None:
        labels.extend(result.notes)
    return {
        "spread_source": spread_source,
        "commission_rate": commission,
        "slippage": slippage,
        "fixed_spread": fixed_spread,
        "spread_cost": (
            round(float(result.metrics.get("spread_cost", 0.0)), 6) if result else None
        ),
        "total_commission": (
            round(float(result.metrics.get("total_commission", 0.0)), 6) if result else None
        ),
        "slippage_cost": (
            round(float(result.metrics.get("slippage_cost", 0.0)), 6) if result else None
        ),
        "labels": labels,
        "caveat": (
            "spread is unavailable: the simulated fills assumed 0.0 spread; the result "
            "is optimistic on costs"
            if spread_source == "unavailable"
            else None
        ),
    }


def _data_section(
    *,
    bars: Bars | None,
    dataset_refs: list[dict[str, Any]],
    quality_state: str | None,
    lineage: list[dict[str, Any]],
    single_source: bool,
    single_source_reason: str,
    crosscheck_with: list[str],
    crosscheck: dict[str, Any] | None,
    labels: list[str],
    best_source_reason: str,
    session: str,
) -> dict[str, Any]:
    notes: list[str] = []
    rows = int(len(bars)) if bars is not None else 0
    start = int(bars.t[0]) if bars is not None and len(bars) else None
    end = int(bars.t[-1]) if bars is not None and len(bars) else None
    cov: dict[str, Any] = {}
    gaps: list[dict[str, Any]] = []
    session_gaps: Any = None
    if bars is not None and len(bars) >= 2:
        try:
            cov = quality.coverage(bars, int(bars.t[0]), int(bars.t[-1]) + bars.step, session)
            gaps = list(cov.get("gaps") or [])[:100]
            session_gaps = cov.get("session_gaps", cov.get("session_closed"))
            if session_gaps is None and "expected_bars" in cov:
                session_gaps = {
                    "expected_bars": cov.get("expected_bars"),
                    "present_bars": cov.get("present_bars"),
                    "coverage": cov.get("coverage"),
                }
        except Exception as exc:  # coverage is supporting detail, never hidden silently
            notes.append(f"coverage not computed: {type(exc).__name__}")
            session_gaps = "unavailable"
    raw_hashes = [
        {
            "dataset": d.get("dataset"),
            "raw_hash": d.get("raw_hash"),
            "normalized_hash": d.get("normalized_hash"),
            "content_hash": d.get("content_hash"),
        }
        for d in dataset_refs
    ]
    crosschecked = bool(crosscheck_with and crosscheck and crosscheck.get("status") != "not_run")
    return {
        "sources": sorted(
            {str(d.get("source") or d.get("provider_id") or "") for d in dataset_refs}
        ),
        "datasets": dataset_refs,
        "best_source_reason": best_source_reason,
        "rows": rows,
        "start": start,
        "end": end,
        "step_seconds": timeframe_seconds(bars.timeframe) if bars is not None else None,
        "gaps": gaps,
        "gap_count": int(cov.get("gap_count", len(gaps))) if cov else 0,
        "session_gaps": session_gaps,
        "quality_state": quality_state,
        "lineage": lineage,
        "raw_hashes": raw_hashes,
        "single_source": single_source,
        "single_source_reason": single_source_reason,
        "crosschecked": crosschecked,
        "crosscheck_with": crosscheck_with,
        "crosscheck": crosscheck,
        "labels": labels,
        "notes": notes,
    }


def build_report(
    *,
    request: dict[str, Any],
    instrument: str,
    timeframe: str,
    bars: Bars | None,
    dataset_refs: list[dict[str, Any]],
    quality_state: str | None,
    lineage: list[dict[str, Any]] | None = None,
    single_source: bool = False,
    single_source_reason: str = "",
    crosscheck_with: list[str] | None = None,
    crosscheck: dict[str, Any] | None = None,
    labels: list[str] | None = None,
    best_source_reason: str = "",
    strategy: dict[str, Any] | None = None,
    result: BacktestResult | None = None,
    risk_profile: dict[str, Any] | None = None,
    symbol_spec: dict[str, Any] | None = None,
    origin: str = "human",
    ladder_state: str | None = None,
    created_at: float | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """Build the canonical report body with its two hashes."""
    import time

    now = float(created_at if created_at is not None else time.time())
    labels = list(labels or [])
    crosscheck_with = list(crosscheck_with or [])
    request = _round(request or {})
    session = "fx_24x5"
    if bars is not None:
        try:
            session = instruments.get(bars.instrument).session
        except instruments.InstrumentError:
            session = "fx_24x5"
    data = _data_section(
        bars=bars,
        dataset_refs=dataset_refs or [],
        quality_state=quality_state,
        lineage=lineage or [],
        single_source=single_source,
        single_source_reason=single_source_reason,
        crosscheck_with=crosscheck_with,
        crosscheck=crosscheck,
        labels=labels,
        best_source_reason=best_source_reason,
        session=session,
    )
    costs = _costs_section(request, bars, result)
    verdict = verdict_for(ladder_state)
    kind = "strategy" if result is not None else "data"
    risk_per_trade = float(request.get("risk_per_trade") or 0.0)
    if result is not None:
        performance = {
            "label": SIM_LABEL,
            "simulated": True,
            "metrics": _round(dict(result.metrics)),
            "result_hash": result.result_hash,
            "strategy_fingerprint": result.strategy_fingerprint,
            "risk_per_trade": risk_per_trade,
            "initial_equity": float(result.initial_equity),
            "skipped_conflicts": int(result.skipped_conflicts),
            "notes": list(result.notes),
        }
        hits = replay_risk_hits(result, risk_profile, symbol_spec=symbol_spec)
        risk = {
            "risk_per_trade": risk_per_trade,
            "profile": {"id": risk_profile.get("id") if risk_profile else None},
            **hits,
        }
        stress = _stress(result.trades, risk_per_trade, seed=seed)
        charts = {
            "equity": _equity_curve(result.equity),
            "drawdown": _underwater(result.equity, float(result.initial_equity)),
            "price_entries": _price_entries(bars, result) if bars is not None else None,
            "histogram": _histogram(result.trades),
            "regime_strip": {
                "omitted": True,
                "reason": "no regime lanes exist for this dataset in the test report",
            },
        }
        trades = [
            {
                "trade_id": t.trade_id,
                "direction": int(t.direction),
                "signal_index": int(t.signal_index),
                "entry_index": int(t.entry_index),
                "exit_index": int(t.exit_index),
                "entry_time": int(t.entry_time),
                "exit_time": int(t.exit_time),
                "entry_price": round(float(t.entry_price), 8),
                "exit_price": round(float(t.exit_price), 8),
                "stop": round(float(t.stop), 8),
                "target": round(float(t.target), 8),
                "size": round(float(t.size), 8),
                "pnl": round(float(t.pnl), 6),
                "r_multiple": round(float(t.r_multiple), 6),
                "commission": round(float(t.commission), 6),
                "spread_cost": round(float(t.spread_cost), 6),
                "slippage_cost": round(float(t.slippage_cost), 6),
                "mae_r": round(float(t.mae_r), 6),
                "mfe_r": round(float(t.mfe_r), 6),
                "bars_held": int(t.bars_held),
                "exit_reason": t.exit_reason,
            }
            for t in result.trades
        ]
    else:
        # Data-only report: integrity, coverage and descriptive statistics. No PnL keys.
        close = bars.close if bars is not None and len(bars) else np.array([], dtype=float)
        performance = {
            "label": SIM_LABEL,
            "simulated": False,
            "kind": "data",
            "metrics": {
                "rows": int(len(bars)) if bars is not None else 0,
                "first_close": round(float(close[0]), 6) if len(close) else None,
                "last_close": round(float(close[-1]), 6) if len(close) else None,
                "min_close": round(float(close.min()), 6) if len(close) else None,
                "max_close": round(float(close.max()), 6) if len(close) else None,
                "mean_close": round(float(close.mean()), 6) if len(close) else None,
            },
            "note": "no strategy was named: a data report only, no PnL",
        }
        risk = {
            "risk_per_trade": None,
            "status": "not_run",
            "reason": "no strategy was named",
            "limit_hits": {},
        }
        stress = {"status": "not_run", "reason": "no strategy was named", "report_only": True}
        charts = {
            "equity": [],
            "drawdown": [],
            "price_entries": None,
            "histogram": {"bins": [], "counts": [], "omitted": True, "reason": "no trades"},
            "regime_strip": {
                "omitted": True,
                "reason": "no regime lanes exist for this dataset in the test report",
            },
        }
        trades = []

    if result is not None:
        metrics = result.metrics
        reasons: list[str] = []
        if int(metrics.get("trades", 0)) < 1:
            reasons.append("no simulated trades")
        if float(metrics.get("net_pnl", 0.0)) <= 0:
            reasons.append("net simulated PnL is not positive")
        if float(metrics.get("sharpe", 0.0)) <= 0:
            reasons.append("simulated Sharpe is not positive")
        outcome = "rejected" if reasons else "completed"
    else:
        reasons = []
        outcome = "data"
    body: dict[str, Any] = {
        "schema": SCHEMA,
        "created_at": round(now, 3),
        "origin": origin if origin in ("human", "system") else "human",
        "kind": kind,
        "outcome": outcome,
        "outcome_reasons": reasons,
        "request": request,
        "instrument": instrument,
        "timeframe": timeframe,
        "strategy": _round(strategy) if strategy is not None else None,
        "verdict": verdict,
        "data": data,
        "performance": performance,
        "risk": _round(risk),
        "costs": costs,
        "stress": _round(stress),
        "charts": _round(charts),
        "trades": trades,
        "not_live": True,
        "limitations": [
            "historical simulation only; not a live or paper trading permission",
            "spread, commission and slippage are labelled assumptions unless measured",
        ],
    }
    body = _round(body, 8)
    det = deterministic_hash(body)
    body["deterministic_hash"] = det
    body["report_hash"] = report_hash({k: v for k, v in body.items() if k != "report_hash"})
    return body


def trades_page(report: dict[str, Any], offset: int = 0, limit: int = 100) -> dict[str, Any]:
    trades = list(report.get("trades") or [])
    limit = max(1, min(int(limit), 500))
    start = max(0, int(offset))
    return {
        "total": len(trades),
        "offset": start,
        "limit": limit,
        "trades": trades[start : start + limit],
    }


def canonical_body(body: dict[str, Any]) -> str:
    return dumps(body)
