"""Multi-timeframe market context.

``TemporalContext`` records, for every base bar, what each higher timeframe
had shown by that bar's close: the last *closed* higher bar, its structure
trend and volatility state. ``combo_study`` asks whether a lower-timeframe
event behaves differently when a higher-timeframe condition was already
known, compared with the same event without it.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from research.discovery import chart, stats
from research.discovery.bars import Bars, BarsError, align_closed, resample, timeframe_seconds
from research.discovery.evidence import forward_atr_returns
from research.intelligence import validation
from research.intelligence.events import EventRecord

ADJACENT = [
    ("M1", "M5"),
    ("M5", "M15"),
    ("M15", "M30"),
    ("M30", "H1"),
    ("H1", "H4"),
    ("H4", "D1"),
    ("D1", "W1"),
]


def frames(base: Bars, timeframes: list[str]) -> dict[str, Bars]:
    """Base bars plus every requested timeframe that the base can build."""
    out = {base.timeframe: base}
    for tf in timeframes:
        tf = tf.upper()
        if tf == base.timeframe:
            continue
        try:
            if timeframe_seconds(tf) > base.step:
                out[tf] = resample(base, tf)
        except BarsError:
            continue
    return dict(sorted(out.items(), key=lambda kv: timeframe_seconds(kv[0])))


class TemporalContext:
    def __init__(self, base: Bars, fr: dict[str, Bars], k: int = 3) -> None:
        self.base = base
        self.layers: dict[str, dict[str, np.ndarray]] = {}
        for tf, bars in fr.items():
            if tf == base.timeframe:
                mapping = np.arange(len(base))
            else:
                mapping = align_closed(bars, base)
            _, trend = chart.structure(bars, k)
            vol = chart.regimes(bars)["volatility"]
            safe = np.clip(mapping, 0, max(0, len(bars) - 1))
            known = mapping >= 0
            self.layers[tf] = {
                "closed_index": mapping,
                "trend": np.where(known, trend[safe], 0),
                "volatility": np.where(known, vol[safe], -1),
                "closed_time": np.where(known, bars.t[safe] + bars.step, -1),
            }

    def snapshot(self, i: int) -> dict[str, Any]:
        known_at = int(self.base.t[i]) + self.base.step
        out: dict[str, Any] = {"index": i, "known_at": known_at, "timeframes": {}}
        trends = []
        for tf, layer in self.layers.items():
            ci = int(layer["closed_index"][i])
            out["timeframes"][tf] = {
                "last_closed_index": ci,
                "last_closed_time": int(layer["closed_time"][i]),
                "structure_trend": int(layer["trend"][i]),
                "volatility_state": ["low", "normal", "high"][int(layer["volatility"][i])]
                if layer["volatility"][i] >= 0
                else "unknown",
            }
            if ci >= 0 and layer["trend"][i] != 0:
                trends.append(int(layer["trend"][i]))
        out["trend_agreement"] = float(abs(sum(trends)) / len(trends)) if trends else None
        out["conflict"] = bool(trends and min(trends) != max(trends))
        return out

    def agreement(self) -> np.ndarray:
        stack = np.vstack([layer["trend"] for layer in self.layers.values()])
        nz = (stack != 0).sum(axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(nz > 0, np.abs(stack.sum(axis=0)) / nz, np.nan)


def _welch(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    if len(a) < 10 or len(b) < 10:
        return float("nan"), 1.0
    se = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
    if se == 0:
        return 0.0, 1.0
    diff = float(a.mean() - b.mean())
    return diff, stats.normal_sf_two_sided(diff / se)


def combo_study(
    base: Bars,
    ltf_events: list[EventRecord],
    *,
    condition: str,
    htf_events: list[EventRecord] | None = None,
    htf_trend: np.ndarray | None = None,
    window_bars: int = 24,
    horizon: int = 10,
    same_direction: bool = True,
    regimes: np.ndarray | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """Split lower-timeframe events by a higher-timeframe condition.

    ``htf_events``: condition holds if such an event became known within
    ``window_bars`` base bars before the lower event became known (and, with
    ``same_direction``, points the same way). ``htf_trend``: condition holds
    if the closed higher-timeframe trend (aligned per base bar) agrees.
    """
    fwd = forward_atr_returns(base, horizon)
    known = np.array([e.known_at for e in htf_events or []], dtype=np.int64)
    order = np.argsort(known)
    known = known[order]
    hdir = np.array([e.direction for e in htf_events or []])[order] if htf_events else np.zeros(0)
    cond, alone = [], []
    cond_idx = []
    for e in ltf_events:
        if htf_trend is not None:
            ok = htf_trend[e.confirm] == e.direction and e.direction != 0
        else:
            lo = np.searchsorted(known, e.known_at - window_bars * base.step, side="left")
            hi = np.searchsorted(known, e.known_at, side="right")
            dirs = hdir[lo:hi]
            ok = bool(len(dirs)) and (not same_direction or bool((dirs == e.direction).any()))
        v = e.direction * fwd[e.confirm]
        if not np.isfinite(v):
            continue
        (cond if ok else alone).append(v)
        if ok:
            cond_idx.append(e)
    a, b = np.array(cond), np.array(alone)
    diff, p = _welch(a, b)
    by_regime: dict[str, Any] = {}
    if regimes is not None:
        for r in sorted({str(x) for x in regimes}):
            vals = [e.direction * fwd[e.confirm] for e in cond_idx if str(regimes[e.confirm]) == r]
            vals = [v for v in vals if np.isfinite(v)]
            if len(vals) >= 10:
                by_regime[r] = {"n": len(vals), "mean_forward_atr": float(np.mean(vals))}
    ladder = None
    if cond_idx:
        v = validation.validate(
            base,
            np.array([e.confirm for e in cond_idx]),
            np.array([e.direction for e in cond_idx], dtype=float),
            horizon=horizon,
            seed=seed,
        )
        ladder = v
    return {
        "condition": condition,
        "with_condition": {"n": len(a), "mean_forward_atr": float(a.mean()) if len(a) else None},
        "without_condition": {"n": len(b), "mean_forward_atr": float(b.mean()) if len(b) else None},
        "difference_atr": diff,
        "p_value": p,
        "by_regime": by_regime,
        "failing_regimes": [r for r, x in by_regime.items() if x["mean_forward_atr"] < 0],
        "validation": ladder,
        "selected": sorted(e.event_id for e in cond_idx),
    }


def finalize(studies: list[dict[str, Any]], alpha: float = 0.05) -> list[dict[str, Any]]:
    """BH across studies, a robustness verdict, and redundancy between
    conditions that select nearly the same lower-timeframe events."""
    qs = stats.benjamini_hochberg([s["p_value"] for s in studies]) if studies else []
    for s, q in zip(studies, qs, strict=True):
        s["q_value"] = float(q)
        diff = s["difference_atr"]
        s["verdict"] = (
            "adds_information"
            if q < alpha and np.isfinite(diff) and diff > 0
            else ("hurts" if q < alpha else "no_measurable_difference")
        )
    for i, s in enumerate(studies):
        s["redundant_with"] = []
        for j, other in enumerate(studies):
            if i == j or not s["selected"] or not other["selected"]:
                continue
            a, b = set(s["selected"]), set(other["selected"])
            if len(a & b) / len(a | b) >= 0.8:
                s["redundant_with"].append(other["condition"])
    for s in studies:
        s["selected_count"] = len(s.pop("selected"))
    return studies
