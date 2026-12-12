"""Data quality intelligence on top of the Phase 08 gate.

``research.discovery.data_quality.assess`` stays the structural gate (OHLC,
timestamps, gaps, jumps, stale feeds, spreads, ticks). This module adds:

- an expected-bar calendar per session type, so a weekend close is not
  counted as missing data and a crypto weekend gap is;
- continuity, repeated-candle, outage, volume, volatility, discontinuity,
  and distribution-shift findings, each with a rule id, method, interval,
  severity, evidence, research impact and a suggested investigation;
- seven quality dimensions, an explicit state, and research eligibility.

Nothing is deleted or repaired. The aggregate score is shown next to the
critical failures and never replaces them.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from research.discovery import data_quality
from research.discovery.bars import Bars
from research.intelligence.regimes import distribution_shifts
from research.intelligence.sessions import _offset
from research.quant.instruments import Instrument, ProviderSymbol

VALIDATION_VERSION = "11.1"
STATES = (
    "accepted",
    "accepted_with_warnings",
    "quarantined",
    "rejected",
    "incomplete",
    "unavailable",
)
DIMENSIONS = (
    "completeness",
    "structural_validity",
    "timestamp_integrity",
    "continuity",
    "statistical_consistency",
    "source_reliability",
    "metadata_completeness",
)
TASKS = (
    "candle_research",
    "spread_sensitive_research",
    "tick_execution_research",
    "volume_research",
    "multi_market_research",
    "order_flow_research",
)
MAX_INTERVALS = 200
VOLUME_SEMANTICS = {
    "binance": "base-asset volume traded on Binance spot in the bar",
    "kraken": "base-currency volume traded on Kraken spot in the bar (one venue only)",
    "dukascopy": "Dukascopy candle volume field; units are not documented by the archive and it is "
    "not exchange traded volume",
    "dukascopy_ticks": "number of Dukascopy quotes in the bar (tick count), not traded size",
    "mt5_export": "MT5 <TICKVOL>: number of price updates, not traded size",
}

_STRUCTURAL = {
    "non_finite",
    "non_positive_price",
    "invalid_ohlc",
    "negative_volume",
    "negative_spread",
    "too_few_rows",
}
_TIMESTAMP = {
    "non_monotonic_time",
    "duplicate_time",
    "misaligned_time",
    "implausible_time",
    "timezone_offset_suspected",
    "timezone_inconsistent",
}
_CONTINUITY = {"missing_bars", "market_closed_gaps", "stale_prices"}
_STATISTICAL = {
    "price_jump",
    "range_outlier",
    "spread_spike",
    "spread_above_limit",
    "off_tick_price",
}

_IMPACT = {
    "structural_validity": "results computed on these rows are invalid",
    "timestamp_integrity": "bar alignment, sessions and look-ahead checks are unreliable",
    "completeness": "statistics are biased toward the periods that were acquired",
    "continuity": "returns across gaps span unequal intervals",
    "statistical_consistency": "single bars can dominate returns, volatility and backtests",
    "source_reliability": "the provider's own record limits what can be claimed",
    "metadata_completeness": "costs and position sizing cannot be modelled exactly",
}
_ADVICE = {
    "structural_validity": "inspect the raw file for these rows; reacquire or reject the version",
    "timestamp_integrity": "check the source timezone and DST handling before any research",
    "completeness": "resume the acquisition or narrow the research window",
    "continuity": "compare against a second source for the gap; do not interpolate",
    "statistical_consistency": "compare against a second source; confirm or quarantine the bars",
    "source_reliability": "record a successful live acquisition before relying on this provider",
    "metadata_completeness": "record the broker contract specification before execution research",
}


@dataclass
class Finding:
    rule_id: str
    dimension: str
    method: str
    severity: str  # critical | warning | info
    count: int
    start: int | None
    end: int | None
    evidence: str
    research_impact: str
    suggested_investigation: str
    sample: list[int] = field(default_factory=list)


@dataclass
class Assessment:
    state: str
    validation_version: str
    content_hash: str
    rows: int
    dimensions: dict[str, dict[str, Any]]
    aggregate_score: float
    critical_failures: list[str]
    findings: list[Finding]
    eligibility: dict[str, dict[str, Any]]
    coverage: dict[str, Any]
    base_report: dict[str, Any]
    assessed_at: float

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["findings"] = [asdict(f) for f in self.findings]
        return d


def _ny_closed(t: np.ndarray) -> np.ndarray:
    """FX weekend: Friday 17:00 to Sunday 17:00 America/New_York."""
    local = t + _offset(t, "America/New_York")
    wd = ((local // 86400) + 3) % 7  # Monday = 0
    minute = (local % 86400) // 60
    return (wd == 5) | ((wd == 4) & (minute >= 17 * 60)) | ((wd == 6) & (minute < 17 * 60))


def _fixed_holiday(t: np.ndarray) -> np.ndarray:
    """25 December and 1 January (New York date). A fixed-date rule, not a calendar."""
    local = t + _offset(t, "America/New_York")
    days = (local // 86400).astype("datetime64[D]")
    months = days.astype("datetime64[M]")
    month = months.astype(np.int64) % 12 + 1
    day = (days - months).astype(np.int64) + 1
    return ((month == 12) & (day == 25)) | ((month == 1) & (day == 1))


def expected_grid(start: int, end: int, step: int, session: str) -> tuple[np.ndarray, np.ndarray]:
    """Bar open times in [start, end) and a mask of those the market is closed for."""
    first = start + (-start) % step
    grid = np.arange(first, end, step, dtype=np.int64)
    if session == "crypto_24x7" or len(grid) == 0:
        return grid, np.zeros(len(grid), dtype=bool)
    return grid, _ny_closed(grid)


def coverage(bars: Bars, start: int, end: int, session: str) -> dict[str, Any]:
    step = bars.step
    grid, closed = expected_grid(start, end, step, session)
    have = np.isin(grid, bars.t)
    holiday = np.zeros(len(grid), dtype=bool)
    if session != "crypto_24x7" and len(grid) and step < 86400:
        holiday = ~closed & ~have & _fixed_holiday(grid)
    open_mask = ~closed & ~holiday
    missing = open_mask & ~have
    gaps: list[dict[str, Any]] = []
    if missing.any():
        idx = np.flatnonzero(missing)
        breaks = np.flatnonzero(np.diff(idx) > 1)
        starts = np.concatenate(([0], breaks + 1))
        ends = np.concatenate((breaks, [len(idx) - 1]))
        for a, b in zip(starts, ends, strict=True):
            gaps.append(
                {
                    "start": int(grid[idx[a]]),
                    "end": int(grid[idx[b]] + step),
                    "missing_bars": int(b - a + 1),
                    "kind": "missing",
                }
            )
    expected = int(open_mask.sum())
    present = int((have & open_mask).sum())
    return {
        "requested_start": int(start),
        "requested_end": int(end),
        "actual_start": int(bars.t.min()) if len(bars) else None,
        "actual_end": int(bars.t.max() + step) if len(bars) else None,
        "session": session,
        "expected_open_bars": expected,
        "present_bars": present,
        "outside_session_bars": int((have & ~open_mask).sum()),
        "missing_bars": int(missing.sum()),
        "closed_bars_excluded": int(closed.sum()),
        "holiday_bars_excluded": int(holiday.sum()),
        "holiday_rule": "25 Dec and 1 Jan only (no full holiday calendar)",
        "ratio": round(present / expected, 6) if expected else None,
        "gaps": sorted(gaps, key=lambda g: -g["missing_bars"])[:MAX_INTERVALS],
        "gap_count": len(gaps),
    }


def _robust_sigma(x: np.ndarray) -> float:
    x = x[np.isfinite(x)]
    if len(x) < 10:
        return float("nan")
    return float(np.median(np.abs(x - np.median(x))) * 1.4826)


def _span(bars: Bars, idx: np.ndarray) -> tuple[int | None, int | None, list[int]]:
    if len(idx) == 0:
        return None, None, []
    return (
        int(bars.t[idx.min()]),
        int(bars.t[idx.max()] + bars.step),
        [int(bars.t[i]) for i in idx[:10]],
    )


def _add(
    out: list[Finding],
    bars: Bars,
    rule: str,
    dim: str,
    method: str,
    sev: str,
    idx: np.ndarray,
    evidence: str,
) -> None:
    idx = np.asarray(idx, dtype=int)
    if len(idx) == 0:
        return
    a, b, sample = _span(bars, idx)
    out.append(
        Finding(
            rule,
            dim,
            method,
            sev,
            int(len(idx)),
            a,
            b,
            evidence,
            _IMPACT[dim],
            _ADVICE[dim],
            sample,
        )
    )


def _from_base(report: data_quality.QualityReport, bars: Bars) -> list[Finding]:
    out = []
    for issue in report.issues:
        if issue.code in _STRUCTURAL:
            dim = "structural_validity"
        elif issue.code in _TIMESTAMP:
            dim = "timestamp_integrity"
        elif issue.code in _CONTINUITY:
            dim = "continuity"
        elif issue.code in _STATISTICAL:
            dim = "statistical_consistency"
        else:
            dim = "metadata_completeness"
        if issue.code == "market_closed_gaps":
            continue  # recomputed from the session calendar below
        if issue.code == "missing_bars":
            continue  # recomputed from the session calendar below
        sample = [int(bars.t[i]) for i in issue.sample if 0 <= i < len(bars)]
        out.append(
            Finding(
                f"P08.{issue.code}",
                dim,
                "research.discovery.data_quality.assess",
                issue.severity,
                issue.count,
                sample[0] if sample else None,
                (sample[-1] + bars.step) if sample else None,
                issue.detail,
                _IMPACT[dim],
                _ADVICE[dim],
                sample,
            )
        )
    return out


def _statistical(bars: Bars, session: str) -> list[Finding]:
    out: list[Finding] = []
    n = len(bars)
    if n < 50:
        return out
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.diff(np.log(bars.close))
    sig = _robust_sigma(r)
    if np.isfinite(sig) and sig > 0:
        _add(
            out,
            bars,
            "Q.extreme_return",
            "statistical_consistency",
            "|log return| > 15 robust sigma (MAD)",
            "warning",
            np.flatnonzero(np.abs(r) > 15 * sig) + 1,
            f"robust sigma {sig:.3g}; threshold 15 sigma",
        )
        gap = np.log(bars.open[1:] / bars.close[:-1])
        contiguous = np.diff(bars.t) == bars.step
        disc = np.flatnonzero(contiguous & (np.abs(gap) > 10 * sig)) + 1
        _add(
            out,
            bars,
            "Q.price_discontinuity",
            "statistical_consistency",
            "open differs from the previous close by > 10 robust sigma on adjacent bars",
            "warning",
            disc,
            "adjacent bars should open near the previous close",
        )
        w = 50
        if n > 4 * w:
            vol = np.array(
                [np.std(r[max(0, i - w) : i]) if i >= w else np.nan for i in range(len(r))]
            )
            med = np.nanmedian(vol)
            if med > 0:
                hi = np.flatnonzero(vol > 6 * med) + 1
                _add(
                    out,
                    bars,
                    "Q.abnormal_volatility",
                    "statistical_consistency",
                    "50-bar return std above 6x its median",
                    "info",
                    hi,
                    f"median rolling std {med:.3g}",
                )
        shifts = distribution_shifts(
            r[np.isfinite(r)], window=min(500, n // 4), step=max(50, n // 40)
        )
        if shifts:
            idx = np.array([s["index"] for s in shifts]) + 1
            _add(
                out,
                bars,
                "Q.distribution_shift",
                "statistical_consistency",
                "two-sample KS on adjacent windows, BH q < 0.01",
                "info",
                idx,
                f"{len(shifts)} windows; strongest D {max(s['d'] for s in shifts):.3f}",
            )
    same = (
        (bars.open[1:] == bars.open[:-1])
        & (bars.high[1:] == bars.high[:-1])
        & (bars.low[1:] == bars.low[:-1])
        & (bars.close[1:] == bars.close[:-1])
        & (bars.high[1:] > bars.low[1:])
    )
    _add(
        out,
        bars,
        "Q.repeated_candle",
        "continuity",
        "a bar with a range repeats the previous bar's OHLC exactly",
        "warning",
        np.flatnonzero(same) + 1,
        "identical non-flat bars usually mean a copied or stuck feed",
    )
    v = bars.volume
    if np.any(v > 0):
        med = np.median(v[v > 0])
        _add(
            out,
            bars,
            "Q.volume_spike",
            "statistical_consistency",
            "volume above 50x the median positive volume",
            "info",
            np.flatnonzero(v > 50 * med),
            f"median positive volume {med:.3g}",
        )
        if session == "crypto_24x7":
            _add(
                out,
                bars,
                "Q.zero_volume",
                "statistical_consistency",
                "zero volume on a continuously traded market",
                "warning",
                np.flatnonzero(v == 0),
                "a 24x7 exchange should print volume every bar",
            )
    return out


def _dim_scores(findings: list[Finding]) -> dict[str, dict[str, Any]]:
    penalty = {"critical": 60.0, "warning": 10.0, "info": 0.0}
    out = {}
    for d in DIMENSIONS:
        fs = [f for f in findings if f.dimension == d]
        score = max(0.0, 100.0 - sum(penalty[f.severity] for f in fs))
        status = (
            "fail"
            if any(f.severity == "critical" for f in fs)
            else ("warn" if any(f.severity == "warning" for f in fs) else "pass")
        )
        out[d] = {"score": score, "status": status, "findings": len(fs)}
    return out


def assess(
    bars: Bars,
    *,
    instrument: Instrument | None,
    mapping: ProviderSymbol | None,
    requested: tuple[int, int] | None = None,
    acquisition: dict[str, Any] | None = None,
    provider_live_tested: bool | None = None,
    now: float | None = None,
) -> Assessment:
    """``acquisition`` carries chunk counts (failed, rate_limited, invalid records)."""
    acq = acquisition or {}
    session = instrument.session if instrument else "fx_24x5"
    if len(bars) == 0:
        return Assessment(
            "unavailable",
            VALIDATION_VERSION,
            "",
            0,
            {d: {"score": 0.0, "status": "fail", "findings": 0} for d in DIMENSIONS},
            0.0,
            ["no rows"],
            [],
            {t: {"eligible": False, "reasons": ["no rows"]} for t in TASKS},
            {},
            {},
            time.time(),
        )
    spec = None
    if instrument is not None:
        spec = data_quality.InstrumentSpec(
            instrument.symbol,
            mapping.price_increment if mapping else instrument.tick_size,
            session=session,
        )
    base = data_quality.assess(bars, spec=spec, now=now)
    findings = _from_base(base, bars)
    start, end = requested or (int(bars.t.min()), int(bars.t.max() + bars.step))
    cov = coverage(bars, start, end, session)
    if cov["missing_bars"]:
        ratio = cov["missing_bars"] / max(1, cov["expected_open_bars"])
        sev = "critical" if ratio > 0.05 else "warning"
        first = cov["gaps"][0] if cov["gaps"] else {}
        findings.append(
            Finding(
                "Q.missing_intervals",
                "completeness",
                f"expected {session} bar grid vs stored bars",
                sev,
                cov["missing_bars"],
                first.get("start"),
                first.get("end"),
                f"{cov['missing_bars']} of {cov['expected_open_bars']} open-session bars "
                f"missing in {cov['gap_count']} gaps ({ratio:.2%})",
                _IMPACT["completeness"],
                _ADVICE["completeness"],
            )
        )
    if cov["holiday_bars_excluded"]:
        findings.append(
            Finding(
                "Q.fixed_date_holiday",
                "continuity",
                "25 Dec / 1 Jan rule",
                "info",
                cov["holiday_bars_excluded"],
                None,
                None,
                "gaps on fixed-date holidays treated as closures; no full holiday calendar",
                _IMPACT["continuity"],
                _ADVICE["continuity"],
            )
        )
    if session == "crypto_24x7":
        long_gaps = [g for g in cov["gaps"] if g["end"] - g["start"] >= 6 * 3600]
        if long_gaps:
            g = long_gaps[0]
            findings.append(
                Finding(
                    "Q.provider_outage_suspected",
                    "continuity",
                    "gap >= 6h on a 24x7 market",
                    "warning",
                    len(long_gaps),
                    g["start"],
                    g["end"],
                    f"{len(long_gaps)} gaps of 6 hours or more",
                    _IMPACT["continuity"],
                    _ADVICE["continuity"],
                )
            )
    findings.extend(_statistical(bars, session))
    findings.extend(_flow(bars))
    failed = int(acq.get("failed_chunks", 0)) + int(acq.get("rate_limited_chunks", 0))
    pending = int(acq.get("pending_chunks", 0))
    if failed or pending:
        findings.append(
            Finding(
                "Q.incomplete_acquisition",
                "completeness",
                "acquisition chunk ledger",
                "critical",
                failed + pending,
                None,
                None,
                f"{failed} chunks failed or were rate limited, {pending} not fetched",
                _IMPACT["completeness"],
                _ADVICE["completeness"],
            )
        )
    if int(acq.get("invalid_records", 0)):
        findings.append(
            Finding(
                "Q.corrupt_records",
                "structural_validity",
                "provider parser",
                "warning",
                int(acq["invalid_records"]),
                None,
                None,
                f"{acq['invalid_records']} source records could not be parsed "
                "and are not in the dataset",
                _IMPACT["structural_validity"],
                _ADVICE["structural_validity"],
            )
        )
    if bars.series == "synthetic":
        findings.append(
            Finding(
                "Q.synthetic_series",
                "source_reliability",
                "series label",
                "warning",
                len(bars),
                None,
                None,
                "generated data; shows the pipeline, not a market",
                _IMPACT["source_reliability"],
                _ADVICE["source_reliability"],
            )
        )
    elif provider_live_tested is False:
        findings.append(
            Finding(
                "Q.provider_unverified",
                "source_reliability",
                "provider health ledger",
                "info",
                0,
                None,
                None,
                "no recorded successful live acquisition from this provider",
                _IMPACT["source_reliability"],
                _ADVICE["source_reliability"],
            )
        )
    if instrument is None:
        findings.append(
            Finding(
                "Q.unknown_instrument",
                "metadata_completeness",
                "instrument registry",
                "warning",
                0,
                None,
                None,
                f"{bars.instrument} is not in the instrument registry",
                _IMPACT["metadata_completeness"],
                _ADVICE["metadata_completeness"],
            )
        )
    elif instrument.contract_size is None:
        findings.append(
            Finding(
                "Q.contract_size_unknown",
                "metadata_completeness",
                "instrument registry",
                "info",
                0,
                None,
                None,
                instrument.contract_note,
                _IMPACT["metadata_completeness"],
                _ADVICE["metadata_completeness"],
            )
        )
    if mapping is None or mapping.price_side == "unknown":
        findings.append(
            Finding(
                "Q.price_side_unknown",
                "metadata_completeness",
                "provider mapping",
                "warning",
                0,
                None,
                None,
                "the side of the book these prices come from is not recorded",
                _IMPACT["metadata_completeness"],
                _ADVICE["metadata_completeness"],
            )
        )
    dims = _dim_scores(findings)
    critical = [f"{f.rule_id}: {f.evidence}" for f in findings if f.severity == "critical"]
    structural_bad = any(
        f.severity == "critical" and f.dimension in ("structural_validity", "timestamp_integrity")
        for f in findings
    )
    review = [
        f
        for f in findings
        if f.rule_id in ("P08.timezone_offset_suspected", "P08.timezone_inconsistent")
    ]
    if failed or pending:
        state = "incomplete"
    elif structural_bad or critical:
        state = "rejected"
    elif review:
        state = "quarantined"
    elif any(f.severity == "warning" for f in findings):
        state = "accepted_with_warnings"
    else:
        state = "accepted"
    elig = eligibility(state, dims, bars, mapping)
    agg = round(float(np.mean([d["score"] for d in dims.values()])), 2)
    return Assessment(
        state,
        VALIDATION_VERSION,
        bars.content_hash(),
        len(bars),
        dims,
        agg,
        critical,
        findings,
        elig,
        cov,
        base.to_dict(),
        time.time(),
    )


def _flow(bars: Bars) -> list[Finding]:
    """Taker-buy volume must lie in [0, volume] where it was observed."""
    if bars.buy_volume is None:
        return []
    buy = bars.buy_volume
    seen = np.isfinite(buy)
    tol = 1e-9 * np.maximum(1.0, np.abs(bars.volume))
    bad = seen & ((buy < -tol) | (buy > bars.volume + tol))
    out: list[Finding] = []
    if bad.any():
        idx = np.flatnonzero(bad)
        out.append(
            Finding(
                "Q.buy_volume_out_of_range",
                "structural_validity",
                "0 <= taker-buy volume <= volume",
                "critical",
                int(bad.sum()),
                int(bars.t[idx[0]]),
                int(bars.t[idx[-1]]),
                f"{int(bad.sum())} bars report taker-buy volume outside [0, volume]",
                _IMPACT["structural_validity"],
                _ADVICE["structural_validity"],
            )
        )
    missing = int((~seen).sum())
    if missing:
        out.append(
            Finding(
                "Q.buy_volume_unobserved",
                "completeness",
                "taker-buy volume column",
                "info",
                missing,
                None,
                None,
                f"{missing} bars have no taker-buy observation (stored as NaN, never zero)",
                "order-flow statistics use only the observed bars",
                "acquire the range again from a provider that reports taker volume",
            )
        )
    return out


def eligibility(
    state: str, dims: dict[str, dict[str, Any]], bars: Bars, mapping: ProviderSymbol | None
) -> dict[str, dict[str, Any]]:
    ok_state = state in ("accepted", "accepted_with_warnings")
    base_reasons = [] if ok_state else [f"quality state is {state}"]
    if bars.series == "synthetic":
        # Generated series test the software; they are never market evidence.
        ok_state = False
        base_reasons.append("synthetic series: generated data, not market data")
    out: dict[str, dict[str, Any]] = {}
    out["candle_research"] = {
        "eligible": ok_state,
        "reasons": list(base_reasons),
        "requires": "valid OHLC; state accepted or accepted_with_warnings",
    }
    spread_real = (
        bars.spread is not None
        and bars.series != "synthetic"
        and mapping is not None
        and "spread_observations" in mapping.data_types
        and bool(np.isfinite(bars.spread).any())
    )
    r = list(base_reasons)
    if not spread_real:
        r.append("no verified spread observations from the provider")
    out["spread_sensitive_research"] = {
        "eligible": ok_state and spread_real,
        "reasons": r,
        "requires": "provider spread observations",
    }
    out["tick_execution_research"] = {
        "eligible": False,
        "reasons": [
            "datasets hold bars, not quotes: tick-derived bars (dukascopy_ticks) keep a "
            "measured spread per bar, but fills between quotes cannot be simulated, and "
            "candles are never converted to ticks"
        ],
        "requires": "actual tick data",
    }
    vol_ok = bool(np.any(bars.volume > 0))
    r = list(base_reasons) + ([] if vol_ok else ["volume column is all zero"])
    out["volume_research"] = {
        "eligible": ok_state and vol_ok,
        "reasons": r,
        "requires": "non-zero volume; semantics differ by provider",
        "volume_semantics": VOLUME_SEMANTICS.get(mapping.provider_id if mapping else "", "unknown"),
    }
    ts_ok = dims["timestamp_integrity"]["status"] != "fail"
    r = list(base_reasons) + ([] if ts_ok else ["timestamp integrity failed"])
    out["multi_market_research"] = {
        "eligible": ok_state and ts_ok,
        "reasons": r,
        "requires": "candle eligibility and timestamp integrity",
    }
    observed = 0.0
    if bars.buy_volume is not None and len(bars):
        observed = float(np.isfinite(bars.buy_volume).mean())
    flow_real = (
        bars.series != "synthetic"
        and mapping is not None
        and "taker_buy_volume" in mapping.data_types
        and observed >= 0.95
    )
    r = list(base_reasons)
    if not flow_real:
        r.append(
            "no taker-buy volume from the provider"
            if observed == 0.0
            else f"taker-buy volume observed on {observed:.1%} of bars (95% required)"
        )
    out["order_flow_research"] = {
        "eligible": ok_state and flow_real,
        "reasons": r,
        "requires": "provider taker-buy volume on at least 95% of bars",
        "observed_share": round(observed, 4),
    }
    return out
