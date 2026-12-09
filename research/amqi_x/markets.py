"""Cross-market and multi-timeframe intelligence.

Cross-market work reuses the Phase 09 ``crossmarket.study`` per pair and adds
volatility transmission (Granger on absolute returns), correlation stability
across disjoint periods and volatility-regime synchronisation measured
against chance (Cohen's kappa). Instruments are the ones the user selected;
nothing here picks markets.

Multi-timeframe work only aggregates upward from the bars that exist. A
higher bar becomes visible to a lower bar at the higher bar's close
(``align_closed``), so no lower bar sees an unfinished higher bar.
"""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np

from research.amqi_x import study as st
from research.amqi_x.causal_ladder import aligned
from research.amqi_x.hypothesis_lab import onsets
from research.discovery import causal
from research.discovery.bars import Bars, BarsError, align_closed, resample, timeframe_seconds
from research.intelligence import crossmarket, regimes

VERSION = "12.0"
MTF_LADDER = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
MAX_INSTRUMENTS = 6


def _research(b: Bars, end_t: int | None) -> Bars:
    if end_t is None:
        return b
    return b.slice(0, int(np.searchsorted(b.t, end_t, side="right")))


def _kappa(a: np.ndarray, b: np.ndarray) -> dict[str, Any]:
    ok = (a != "unknown") & (b != "unknown")
    a, b = a[ok], b[ok]
    if len(a) < 100:
        return {"n": int(len(a)), "kappa": None}
    labels = sorted(set(a) | set(b))
    po = float(np.mean(a == b))
    pe = float(sum(np.mean(a == lab) * np.mean(b == lab) for lab in labels))
    kappa = (po - pe) / (1 - pe) if pe < 1 else None
    return {"n": int(len(a)), "observed_agreement": po, "chance_agreement": pe, "kappa": kappa}


def pair(a: Bars, b: Bars, *, max_lag: int = 5) -> dict[str, Any]:
    base = crossmarket.study(a, b, max_lag=max_lag)
    if not base.get("available"):
        return base
    al = crossmarket.align(a, b)
    ra, rb = al["ra"], al["rb"]
    ok = np.isfinite(ra) & np.isfinite(rb)
    xa, xb = np.abs(ra[ok]), np.abs(rb[ok])
    trans = {}
    for name, x, y in (
        (f"{a.instrument}->{b.instrument}", xa, xb),
        (f"{b.instrument}->{a.instrument}", xb, xa),
    ):
        best = (0.0, 1.0, 1)
        for lag in range(1, max_lag + 1):
            f, p = causal.granger(x, y, lag)
            if p < best[1]:
                best = (f, p, lag)
        trans[name] = {"f": best[0], "p": best[1], "lag": best[2]}
    ps = [v["p"] for v in trans.values()]
    m = len(ps)
    for v in trans.values():
        v["p_bonferroni"] = min(1.0, v["p"] * m)
        v["transmits"] = v["p_bonferroni"] < 0.01
    thirds = np.array_split(np.flatnonzero(ok), 3)
    period_r = []
    for part in thirds:
        c = crossmarket.corr(ra[part], rb[part])
        period_r.append(c.get("r"))
    signs = {float(np.sign(r)) for r in period_r if r is not None}
    sa = regimes.rule_states(a)["volatility"][al["ia"]]
    sb = regimes.rule_states(b)["volatility"][al["ib"]]
    base.pop("computed_at", None)
    return {
        **base,
        "volatility_transmission": trans,
        "correlation_by_period": {"r": period_r, "sign_stable": len(signs) == 1},
        "volatility_regime_sync": _kappa(np.asarray(sa), np.asarray(sb)),
    }


def study(instruments: list[Bars], *, end_t: int | None = None, max_lag: int = 5) -> dict[str, Any]:
    """Pairwise study over user-selected instruments, cut at ``end_t``."""
    if len(instruments) < 2:
        return {"available": False, "reason": "select at least two instruments"}
    if len(instruments) > MAX_INSTRUMENTS:
        return {"available": False, "reason": f"at most {MAX_INSTRUMENTS} instruments per study"}
    bars = [_research(b, end_t) for b in instruments]
    pairs = [pair(a, b, max_lag=max_lag) for a, b in itertools.combinations(bars, 2)]
    al = aligned(bars)
    sync = None
    if al["available"]:
        rets = np.column_stack([al["data"][f"{b.instrument}.ret"] for b in bars])
        ok = np.isfinite(rets).all(axis=1)
        if ok.sum() > 100:
            cm = np.corrcoef(rets[ok].T)
            ev = np.linalg.eigvalsh(cm)[::-1]
            sync = {
                "rows": int(ok.sum()),
                "first_component_share": float(ev[0] / ev.sum()),
                "eigenvalues": [float(x) for x in ev],
            }
    series = "synthetic" if any(b.series == "synthetic" for b in bars) else "historical"
    return {
        "available": True,
        "version": VERSION,
        "instruments": [b.instrument for b in bars],
        "timeframe": bars[0].timeframe,
        "series": series,
        "pairs": pairs,
        "common_factor": sync,
        "causality": "not established: correlation, lead-lag and transmission are associations",
    }


def higher_timeframes(bars: Bars) -> list[str]:
    """Timeframes this series can be aggregated to. Lower ones are never made."""
    base = bars.step
    out = []
    for tf in MTF_LADDER:
        s = timeframe_seconds(tf)
        if s > base and s % base == 0:
            out.append(tf)
    return out


def mtf(ctx: st.StudyContext, timeframes: list[str] | None = None) -> dict[str, Any]:
    """Higher-timeframe context as hypotheses on the base timeframe.

    For each higher timeframe, the trend state of the last *closed* higher
    bar defines events on the base bars (state onsets). Each is graded with
    the shared evaluator, so the family correction covers them.
    """
    allowed = higher_timeframes(ctx.bars)
    asked = [t.upper() for t in (timeframes or allowed[:3])]
    refused = [t for t in asked if t not in allowed]
    out: dict[str, Any] = {
        **ctx.head(),
        "version": VERSION,
        "available_timeframes": allowed,
        "refused": [
            {
                "timeframe": t,
                "reason": "not a higher multiple of the stored bars; never synthesised",
            }
            for t in refused
        ],
        "layers": [],
    }
    candidates = []
    for tf in [t for t in asked if t in allowed]:
        try:
            htf = resample(ctx.bars, tf)
        except BarsError as exc:
            out["refused"].append({"timeframe": tf, "reason": str(exc)})
            continue
        if len(htf) < 120:
            out["refused"].append({"timeframe": tf, "reason": f"only {len(htf)} {tf} bars"})
            continue
        trend = regimes.rule_states(htf)["trend"]
        pos = align_closed(htf, ctx.bars)
        state = np.where(pos >= 0, trend[np.clip(pos, 0, None)], "unknown")
        layer = {"timeframe": tf, "bars": int(len(htf)), "states": {}}
        for name, labels, d in (
            ("bull", ("strong_bull", "weak_bull"), 1),
            ("bear", ("strong_bear", "weak_bear"), -1),
        ):
            idx = onsets(np.isin(state, labels))
            layer["states"][name] = int(len(idx))
            candidates.append(
                {
                    "key": f"mtf|{ctx.label}|{tf}|{name}|h{ctx.horizon}",
                    "idx": idx,
                    "dirs": np.full(len(idx), d),
                    "timeframe_context": tf,
                    "state": name,
                    "question": f"Does a {tf} {name} trend state predict the {ctx.timeframe} "
                    f"move {ctx.horizon} bars ahead?",
                }
            )
        out["layers"].append(layer)
    out["findings"] = st.evaluate(ctx, candidates, family="mtf") if candidates else []
    out["alignment"] = "a higher bar is used only after it closes (align_closed)"
    return out
