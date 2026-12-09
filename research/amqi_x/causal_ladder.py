"""Causal discovery ladder over the Phase 08 causal engine.

Claim levels, each strictly stronger than the one before:

* ``correlation``              lagged association survives BH
* ``predictive``               Granger: lags of the cause improve the forecast
* ``conditional``              predictive after conditioning on every other
                               measured variable and the effect's own lag
* ``causal_hypothesis``        conditional and sign-stable across windows
                               (Phase 08 ``causal_candidate``)
* ``independently_supported``  a causal hypothesis that reappears in at least
                               two of three independent chronological periods,
                               keeps its sign in every volatility regime with
                               enough rows, and survives the lag sensitivity
                               check

Even the top level is an observational result under stated assumptions. It
is never called "causal" without qualification. Only the research region is
used; the sealed holdout is left alone.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from research.amqi_x.study import StudyContext
from research.discovery import causal
from research.discovery.bars import Bars

VERSION = "12.0"
LEVELS = (
    "none",
    "correlation",
    "predictive",
    "conditional",
    "causal_hypothesis",
    "independently_supported",
)
PERIODS = 3
MIN_ROWS = 200
LAG_SENSITIVITY = (1, 3, 5)


def _level(rel: dict[str, Any], alpha: float) -> str:
    claim = rel["claim"]
    if claim == "causal_candidate":
        return "causal_hypothesis"
    if claim == "predictive":
        cp = rel.get("conditional_p")
        return "conditional" if cp is not None and cp < alpha else "predictive"
    if claim == "association":
        return "correlation"
    return "none"


def variables(bars: Bars) -> dict[str, np.ndarray]:
    """Single-instrument variables that are stationary enough for the tests."""
    c = bars.close
    r = np.concatenate(([np.nan], np.diff(np.log(c))))
    out = {
        f"{bars.instrument}.ret": r,
        f"{bars.instrument}.abs_ret": np.abs(r),
        f"{bars.instrument}.range": np.log(bars.high / bars.low),
    }
    v = np.asarray(bars.volume, dtype=float)
    if np.nanstd(v) > 0:
        lv = np.log1p(v)
        out[f"{bars.instrument}.log_volume_chg"] = np.concatenate(([np.nan], np.diff(lv)))
    return out


def aligned(bars_list: list[Bars]) -> dict[str, Any]:
    """Point-in-time alignment of several instruments on shared timestamps.

    Only identical bar open times are joined; a return across a gap in the
    shared index is dropped instead of being stretched.
    """
    if len({b.timeframe for b in bars_list}) != 1:
        return {"available": False, "reason": "instruments must share one timeframe"}
    t = bars_list[0].t
    for b in bars_list[1:]:
        t = np.intersect1d(t, b.t)
    if len(t) < MIN_ROWS:
        return {"available": False, "reason": f"only {len(t)} shared timestamps"}
    step = bars_list[0].step
    gap = np.concatenate(([True], np.diff(t) != step))
    data: dict[str, np.ndarray] = {}
    for b in bars_list:
        idx = np.searchsorted(b.t, t)
        for name, col in variables(b).items():
            x = col[idx].copy()
            if name.endswith((".ret", ".abs_ret", ".log_volume_chg")):
                x[gap] = np.nan
            data[name] = x
    return {"available": True, "t": t, "data": data, "rows": int(len(t))}


def _vol_regimes(data: dict[str, np.ndarray], target: str | None) -> np.ndarray:
    key = target or sorted(data)[0]
    base = np.abs(np.nan_to_num(data[key]))
    vol = np.convolve(base, np.ones(20) / 20, mode="full")[: len(base)]
    # Terciles from the whole window are a description of the sample, not a
    # signal, so using them here leaks nothing into a forecast.
    lo, hi = np.nanpercentile(vol[20:], [33.3, 66.7]) if len(vol) > 40 else (0.0, 0.0)
    return np.where(vol < lo, "low", np.where(vol > hi, "high", "normal")).astype(object)


def ladder(
    data: dict[str, np.ndarray],
    *,
    target: str | None = None,
    max_lag: int = 3,
    alpha: float = 0.05,
) -> dict[str, Any]:
    names = sorted(data)
    n = min(len(v) for v in data.values())
    data = {k: np.asarray(v[:n], dtype=float) for k, v in data.items()}
    regimes = _vol_regimes(data, target)
    full = causal.analyze(data, target=target, max_lag=max_lag, alpha=alpha, regimes=regimes)
    if "error" in full:
        return {"available": False, "reason": full["error"], "rows": full.get("rows", 0)}
    bounds = np.linspace(0, n, PERIODS + 1).astype(int)
    periods = []
    for p in range(PERIODS):
        part = {k: v[bounds[p] : bounds[p + 1]] for k, v in data.items()}
        res = causal.analyze(part, target=target, max_lag=max_lag, alpha=alpha)
        periods.append(
            {
                "rows": [int(bounds[p]), int(bounds[p + 1])],
                "result": None if "error" in res else res,
            }
        )
    sens = {
        lag: causal.analyze(data, target=target, max_lag=lag, alpha=alpha)
        for lag in LAG_SENSITIVITY
    }
    relations = []
    for rel in full["relations"]:
        key = (rel["cause"], rel["effect"])
        level = _level(rel, alpha)
        per = []
        for p in periods:
            match = None
            if p["result"]:
                match = next(
                    (r for r in p["result"]["relations"] if (r["cause"], r["effect"]) == key),
                    None,
                )
            per.append(
                {
                    "rows": p["rows"],
                    "level": _level(match, alpha) if match else "not_tested",
                    "sign": float(np.sign(match["correlation"])) if match else None,
                }
            )
        sign = float(np.sign(rel["correlation"]))
        replicated = sum(
            1
            for x in per
            if x["level"] in LEVELS
            and LEVELS.index(x["level"]) >= LEVELS.index("predictive")
            and x["sign"] == sign
        )
        regime_signs = {k: float(np.sign(v)) for k, v in rel["regime_effects"].items()}
        regime_consistent = bool(regime_signs) and all(s == sign for s in regime_signs.values())
        lag_levels = {}
        for lag, res in sens.items():
            m = next(
                (r for r in res.get("relations", []) if (r["cause"], r["effect"]) == key), None
            )
            lag_levels[str(lag)] = _level(m, alpha) if m else "not_tested"
        lag_robust = (
            sum(1 for v in lag_levels.values() if v in LEVELS and LEVELS.index(v) >= 2) >= 2
        )
        reasons = []
        if level == "causal_hypothesis":
            if replicated >= 2 and regime_consistent and lag_robust:
                level = "independently_supported"
                reasons.append(
                    f"replicated in {replicated}/{PERIODS} periods, same sign in every "
                    "volatility regime, robust to the lag window"
                )
            else:
                reasons.append(
                    f"replicated in {replicated}/{PERIODS} periods; regime sign "
                    f"{'consistent' if regime_consistent else 'inconsistent'}; lag window "
                    f"{'robust' if lag_robust else 'sensitive'}"
                )
        cf = None
        if LEVELS.index(level) >= LEVELS.index("conditional"):
            sd = float(np.nanstd(data[rel["cause"]]))
            cf = causal.counterfactual(data, rel["cause"], rel["effect"], rel["lag"], sd)
            cf.pop("assumptions", None)
        relations.append(
            {
                "cause": rel["cause"],
                "effect": rel["effect"],
                "lag": rel["lag"],
                "level": level,
                "phase08_claim": rel["claim"],
                "correlation": rel["correlation"],
                "granger_q": rel["granger_q"],
                "conditional_p": rel["conditional_p"],
                "conditioned_on": rel["conditioned_on"],
                "explained_by": rel["explained_by"],
                "stability": rel["stability"],
                "periods": per,
                "regime_effects": rel["regime_effects"],
                "lag_sensitivity": lag_levels,
                "counterfactual_one_sd": cf,
                "reasons": reasons,
            }
        )
    relations.sort(key=lambda r: -LEVELS.index(r["level"]))
    return {
        "available": True,
        "version": VERSION,
        "rows": full["rows"],
        "variables": names,
        "levels": list(LEVELS),
        "relations": relations,
        "graph": full["graph"],
        "assumptions": causal.ASSUMPTIONS,
        "limitations": causal.LIMITATIONS
        + [
            "independently_supported means replicated in disjoint periods of one sample; it is "
            "still observational and can be produced by an unmeasured common driver",
            "counterfactuals are linear-model answers, not observed outcomes",
        ],
    }


def study(
    ctx: StudyContext, others: list[Bars] | None = None, *, max_lag: int = 3
) -> dict[str, Any]:
    """Causal ladder on the research region of ``ctx`` and any other instruments."""
    research = [ctx.research]
    for b in others or []:
        cut = int(np.searchsorted(b.t, ctx.research.t[-1], side="right"))
        research.append(b.slice(0, cut))
    if len(research) == 1:
        data = variables(ctx.research)
        target = f"{ctx.instrument}.ret"
    else:
        al = aligned(research)
        if not al["available"]:
            return {**ctx.head(), "available": False, "reason": al["reason"]}
        data = al["data"]
        target = None
    out = ladder(data, target=target, max_lag=max_lag)
    series = "synthetic" if any(b.series == "synthetic" for b in research) else "historical"
    return {**ctx.head(), **out, "series": series, "instruments": [b.instrument for b in research]}
