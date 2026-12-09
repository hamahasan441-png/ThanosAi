"""Multi-market analytics on registered dataset versions.

Every input is converted explicitly to one common timeframe with the Phase 08
``resample`` (closed buckets only: a bucket that is still forming at the end
of a series is dropped), then aligned with the Phase 09 ``crossmarket.align``
inner join. Sample sizes and dropped bars are reported for every pair.
Nothing here is causal: correlation, co-movement and lead-lag describe
association only.
"""

from __future__ import annotations

import math
from itertools import combinations
from typing import Any

import numpy as np

from research.discovery import stats
from research.discovery.bars import Bars, resample, timeframe_seconds
from research.intelligence import crossmarket, regimes, sessions
from research.quant import analytics, instruments

MAX_INSTRUMENTS = 6
ROLLING_WINDOW = 100
EVENT_SIGMA = 4.0
EVENT_HORIZONS = (1, 3, 6, 12)


class MultiMarketError(ValueError):
    pass


def _session(symbol: str) -> str:
    try:
        return instruments.get(symbol).session
    except instruments.InstrumentError:
        return "fx_24x5"


def to_timeframe(bars: Bars, timeframe: str) -> tuple[Bars, dict[str, Any]]:
    tf = timeframe.upper()
    if tf == bars.timeframe:
        return bars, {"from": bars.timeframe, "to": tf, "dropped_incomplete_last_bucket": False}
    if timeframe_seconds(tf) < bars.step:
        raise MultiMarketError(f"cannot convert {bars.timeframe} down to {tf}")
    out = resample(bars, tf)
    # The last bucket is complete only if the source reaches its final bar.
    step = timeframe_seconds(tf)
    last_needed = int(out.t[-1]) + step - bars.step
    dropped = bool(bars.t[-1] < last_needed)
    if dropped and len(out) > 1:
        out = out.slice(0, len(out) - 1)
    return out, {"from": bars.timeframe, "to": tf, "dropped_incomplete_last_bucket": dropped}


def _log_returns(bars: Bars) -> np.ndarray:
    r = np.concatenate(([np.nan], np.diff(np.log(bars.close))))
    gap = np.concatenate(([True], np.diff(bars.t) != bars.step))
    r[gap] = np.nan
    return r


def _profile(bars: Bars) -> dict[str, Any]:
    r = _log_returns(bars)
    ok = r[np.isfinite(r)]
    per_year = analytics.periods_per_year(_session(bars.instrument), bars.step)
    eq = bars.close / bars.close[0]
    labels = sessions.session_labels(bars.t)
    by_session = {}
    for lab in sessions.LABELS:
        m = (labels == lab) & np.isfinite(r)
        if m.sum() >= 30:
            by_session[lab] = {
                "bars": int(m.sum()),
                "mean_abs_return": round(float(np.mean(np.abs(r[m]))), 8),
                "volatility": round(float(np.std(r[m], ddof=1)), 8),
            }
    regime_share: dict[str, Any] = {}
    if len(bars) >= 200:
        st = regimes.rule_states(bars)
        for key in ("trend", "volatility"):
            vals, counts = np.unique(st[key].astype(str), return_counts=True)
            regime_share[key] = {
                str(v): round(float(c / len(bars)), 4) for v, c in zip(vals, counts, strict=True)
            }
    return {
        "instrument": bars.instrument,
        "bars": int(len(bars)),
        "return_total": round(float(eq[-1] - 1), 6),
        "return_mean_per_bar": round(float(ok.mean()), 10) if len(ok) else None,
        "volatility_annualised": round(float(ok.std(ddof=1) * math.sqrt(per_year)), 6)
        if len(ok) > 1
        else None,
        "annualisation_bars_per_year": round(per_year, 2),
        "max_drawdown_buy_and_hold": round(stats.max_drawdown(eq), 6),
        "sessions": by_session,
        "session_definition": sessions.DEFINITION,
        "regime_share": regime_share,
    }


def _event_study(al: dict[str, Any], leader: str) -> dict[str, Any]:
    """Average follower returns after a large leader move (|z| > EVENT_SIGMA)."""
    x = al["ra"] if leader == "a" else al["rb"]
    y = al["rb"] if leader == "a" else al["ra"]
    ok = x[np.isfinite(x)]
    if len(ok) < 100:
        return {"events": 0, "reason": "fewer than 100 aligned returns"}
    mad = float(np.median(np.abs(ok - np.median(ok))) * 1.4826)
    if mad == 0:
        return {"events": 0, "reason": "no leader return variation"}
    idx = np.flatnonzero(np.isfinite(x) & (np.abs(x) > EVENT_SIGMA * mad))
    out: dict[str, Any] = {"events": int(len(idx)), "threshold_sigma": EVENT_SIGMA, "horizons": {}}
    for h in EVENT_HORIZONS:
        vals = []
        for i in idx:
            seg = y[i + 1 : i + 1 + h]
            if len(seg) == h and np.isfinite(seg).all():
                vals.append(float(np.sign(x[i]) * seg.sum()))
        if len(vals) >= 10:
            t_stat, p = stats.one_sample_t(np.array(vals))
            out["horizons"][str(h)] = {
                "n": len(vals),
                "mean_signed_follow_return": round(float(np.mean(vals)), 8),
                "t": round(float(t_stat), 4),
                "p": round(float(p), 6),
            }
        else:
            out["horizons"][str(h)] = {"n": len(vals), "reason": "fewer than 10 complete events"}
    return out


def _pair(a: Bars, b: Bars) -> dict[str, Any]:
    al = crossmarket.align(a, b)
    if not al["available"]:
        return {"pair": [a.instrument, b.instrument], "available": False, "reason": al["reason"]}
    c = crossmarket.corr(al["ra"], al["rb"])
    roll = crossmarket.rolling_corr(al["ra"], al["rb"], ROLLING_WINDOW)
    rf = roll[np.isfinite(roll)]
    both = np.isfinite(al["ra"]) & np.isfinite(al["rb"])
    same_sign = (
        float(np.mean(np.sign(al["ra"][both]) == np.sign(al["rb"][both]))) if both.any() else None
    )
    ca, cb = al["close_a"], al["close_b"]
    rel = (ca / ca[0]) / (cb / cb[0])
    ll = crossmarket.lead_lag(al["ra"], al["rb"])
    return {
        "pair": [a.instrument, b.instrument],
        "available": True,
        "aligned_bars": al["rows"],
        "dropped": {a.instrument: al["dropped_a"], b.instrument: al["dropped_b"]},
        "returns_used": int(both.sum()),
        "correlation": c,
        "rolling_correlation": {
            "window": ROLLING_WINDOW,
            "windows": int(len(rf)),
            "min": round(float(rf.min()), 4) if len(rf) else None,
            "median": round(float(np.median(rf)), 4) if len(rf) else None,
            "max": round(float(rf.max()), 4) if len(rf) else None,
            "share_negative": round(float(np.mean(rf < 0)), 4) if len(rf) else None,
        },
        "co_movement_same_sign_share": round(same_sign, 4) if same_sign is not None else None,
        "relative_strength": {
            "definition": f"({a.instrument} / first) / ({b.instrument} / first) on shared bars",
            "end": round(float(rel[-1]), 6),
            "min": round(float(rel.min()), 6),
            "max": round(float(rel.max()), 6),
        },
        "lead_lag": {
            "claim": ll["claim"],
            "confirmed": [
                {
                    "leader": r["leader"],
                    "lag": r["lag"],
                    "train_r": r["train"]["r"],
                    "test_r": r["test"]["r"],
                    "train_q": r["train_q"],
                }
                for r in ll["confirmed"]
            ],
            "granger": ll["granger"],
            "note": ll["note"],
        },
        "event_study": {
            f"{a.instrument}_leads": _event_study(al, "a"),
            f"{b.instrument}_leads": _event_study(al, "b"),
        },
    }


def analyze(series: list[Bars], timeframe: str | None = None) -> dict[str, Any]:
    if not 2 <= len(series) <= MAX_INSTRUMENTS:
        raise MultiMarketError(f"between 2 and {MAX_INSTRUMENTS} datasets are required")
    target = (timeframe or max((b.timeframe for b in series), key=timeframe_seconds)).upper()
    converted, conversions = [], []
    for b in series:
        c, note = to_timeframe(b, target)
        converted.append(c)
        conversions.append(
            {
                "instrument": b.instrument,
                "dataset": b.meta.get("dataset_id"),
                "version": b.meta.get("dataset_version"),
                **note,
                "bars": int(len(c)),
            }
        )
    return {
        "timeframe": target,
        "conversions": conversions,
        "rules": [
            "timeframes are converted explicitly with closed buckets; "
            "an incomplete final bucket is dropped",
            "pairs use an inner join on bar open time; "
            "returns spanning a gap are excluded, never filled",
            "crypto trades 7 days a week and FX 5: weekend crypto bars have no FX counterpart "
            "and are dropped from that pair",
        ],
        "profiles": [_profile(c) for c in converted],
        "pairs": [_pair(a, b) for a, b in combinations(converted, 2)],
        "statement": (
            "correlation, co-movement and lead-lag are associations; no causal claim is made"
        ),
    }
