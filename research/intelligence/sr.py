"""Support and resistance measured from reactions, not drawn by eye.

Levels are clusters of confirmed swing prices (known at the swing's
confirmation). In one forward pass the module records rejections, breaks,
break-and-retest role reversals, failed levels and dynamic (EMA) support or
resistance. Strength is the touch count; decay is the reaction rate by level
age. Higher-timeframe confluence uses only closed higher bars.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from research.discovery import chart
from research.discovery.bars import Bars, align_closed, resample
from research.discovery.evidence import forward_atr_returns
from research.discovery.features import atr, ema
from research.intelligence.events import EventRecord, make_event

VERSION = "9.1"
ALGORITHMS = {
    "sr_rejection_support": {
        "definition": "low within tol*ATR of an unbroken level below price; open and close above it"
    },
    "sr_rejection_resistance": {"definition": "mirror of sr_rejection_support"},
    "sr_break_up": {"definition": "close above a resistance level by >= break_atr*ATR"},
    "sr_break_down": {"definition": "close below a support level by >= break_atr*ATR"},
    "role_reversal_support": {
        "definition": "after sr_break_up, a later low within tol*ATR of the level with a close "
        "above it (break-and-retest)"
    },
    "role_reversal_resistance": {"definition": "mirror of role_reversal_support"},
    "failed_level": {
        "definition": "a level with at least min_touches reactions that is then broken"
    },
    "dynamic_support_ema": {"definition": "EMA(n) rising, low <= EMA <= close and open > EMA"},
    "dynamic_resistance_ema": {"definition": "mirror of dynamic_support_ema"},
}


@dataclass
class SrParams:
    k: int = 3
    tol: float = 0.25
    break_atr: float = 0.2
    min_touches: int = 2
    max_levels: int = 60
    max_age: int = 2000
    ema_periods: tuple[int, ...] = (20, 50)
    htf: str | None = None


def _ev(bars: Bars, name: str, j: int, d: int, price: float, **ctx: Any) -> EventRecord:
    return make_event(
        bars,
        name,
        "support_resistance",
        j,
        j,
        d,
        price,
        algorithm=f"sr.{name}",
        version=VERSION,
        invalidation="invalid on a close beyond the level against the event direction",
        context=ctx,
    )


def _htf_levels(bars: Bars, timeframe: str, k: int) -> tuple[np.ndarray, list[tuple[int, float]]]:
    htf = resample(bars, timeframe)
    mapping = align_closed(htf, bars)
    highs, lows = chart.swings(htf, k)
    return mapping, sorted((e.confirm, e.price) for e in highs + lows)


def detect(bars: Bars, p: SrParams | None = None) -> list[EventRecord]:
    p = p or SrParams()
    a = atr(bars)
    highs, lows = chart.swings(bars, p.k)
    pivots = sorted(highs + lows, key=lambda e: e.confirm)
    htf_map, htf_piv = (None, [])
    if p.htf:
        htf_map, htf_piv = _htf_levels(bars, p.htf, p.k)
    levels: list[dict[str, Any]] = []
    out: list[EventRecord] = []
    pi = 0
    for j in range(len(bars)):
        unit = a[j]
        if not np.isfinite(unit) or unit <= 0:
            while pi < len(pivots) and pivots[pi].confirm <= j:
                pi += 1
            continue
        c, o, lo, hi = bars.close[j], bars.open[j], bars.low[j], bars.high[j]
        htf_known = []
        if htf_map is not None and htf_map[j] >= 0:
            htf_known = [price for conf, price in htf_piv if conf <= htf_map[j]][-40:]
        for lv in levels:
            price = lv["price"]
            confl = any(abs(h - price) <= p.tol * unit for h in htf_known)
            ctx = {
                "touches": lv["touches"],
                "age": j - lv["created"],
                "htf_confluence": confl if p.htf else None,
            }
            if lv["broken"] is None:
                below = bars.close[j - 1] <= price if j else True
                if below and c > price + p.break_atr * unit:
                    lv["broken"], lv["broken_at"] = 1, j
                    out.append(_ev(bars, "sr_break_up", j, 1, price, **ctx))
                    if lv["touches"] >= p.min_touches:
                        out.append(_ev(bars, "failed_level", j, 1, price, **ctx, role="resistance"))
                elif not below and c < price - p.break_atr * unit:
                    lv["broken"], lv["broken_at"] = -1, j
                    out.append(_ev(bars, "sr_break_down", j, -1, price, **ctx))
                    if lv["touches"] >= p.min_touches:
                        out.append(_ev(bars, "failed_level", j, -1, price, **ctx, role="support"))
                elif lv["touches"] >= p.min_touches:
                    if abs(lo - price) <= p.tol * unit and c > price and o > price:
                        lv["reactions"] += 1
                        out.append(_ev(bars, "sr_rejection_support", j, 1, price, **ctx))
                    elif abs(hi - price) <= p.tol * unit and c < price and o < price:
                        lv["reactions"] += 1
                        out.append(_ev(bars, "sr_rejection_resistance", j, -1, price, **ctx))
            elif not lv["retested"] and j > lv["broken_at"]:
                if lv["broken"] == 1 and abs(lo - price) <= p.tol * unit and c > price:
                    lv["retested"] = True
                    out.append(_ev(bars, "role_reversal_support", j, 1, price, **ctx))
                elif lv["broken"] == -1 and abs(hi - price) <= p.tol * unit and c < price:
                    lv["retested"] = True
                    out.append(_ev(bars, "role_reversal_resistance", j, -1, price, **ctx))
        # Swings confirmed at this bar's close join the level set afterwards.
        while pi < len(pivots) and pivots[pi].confirm <= j:
            sw = pivots[pi]
            pi += 1
            near = [
                lv
                for lv in levels
                if lv["broken"] is None and abs(lv["price"] - sw.price) <= p.tol * unit
            ]
            if near:
                lv = near[0]
                lv["price"] = (lv["price"] * lv["touches"] + sw.price) / (lv["touches"] + 1)
                lv["touches"] += 1
            else:
                levels.append(
                    {
                        "price": float(sw.price),
                        "touches": 1,
                        "created": j,
                        "broken": None,
                        "broken_at": None,
                        "retested": False,
                        "reactions": 0,
                    }
                )
        levels = [lv for lv in levels if j - lv["created"] <= p.max_age][-p.max_levels :]
    for n in p.ema_periods:
        e = ema(bars.close, n)
        for j in range(1, len(bars)):
            if not np.isfinite(e[j]) or not np.isfinite(e[j - 1]):
                continue
            if e[j] > e[j - 1] and bars.low[j] <= e[j] <= bars.close[j] and bars.open[j] > e[j]:
                out.append(_ev(bars, "dynamic_support_ema", j, 1, float(e[j]), period=n))
            elif e[j] < e[j - 1] and bars.high[j] >= e[j] >= bars.close[j] and bars.open[j] < e[j]:
                out.append(_ev(bars, "dynamic_resistance_ema", j, -1, float(e[j]), period=n))
    return sorted(out, key=lambda e: (e.confirm, e.name))


def strength_and_decay(bars: Bars, events: list[EventRecord], horizon: int = 10) -> dict[str, Any]:
    """Mean direction-adjusted forward move of rejections by touch count and
    by level age. Falling values with age is decay; rising with touches is
    strength. Descriptive: see the pattern tests for significance."""
    fwd = forward_atr_returns(bars, horizon)
    rej = [e for e in events if e.name.startswith(("sr_rejection", "role_reversal"))]

    def bucket(values: list[tuple[str, float]]) -> dict[str, Any]:
        out: dict[str, list[float]] = {}
        for key, v in values:
            if np.isfinite(v):
                out.setdefault(key, []).append(v)
        return {
            k: {"n": len(v), "mean_forward_atr": float(np.mean(v))} for k, v in sorted(out.items())
        }

    def touches(e: EventRecord) -> str:
        t = int(e.context.get("touches") or 0)
        return "2" if t <= 2 else ("3" if t == 3 else "4+")

    def age(e: EventRecord) -> str:
        g = int(e.context.get("age") or 0)
        return "0-100" if g <= 100 else ("101-500" if g <= 500 else "500+")

    vals = [(e, e.direction * fwd[e.confirm]) for e in rej]
    return {
        "by_touches": bucket([(touches(e), v) for e, v in vals]),
        "by_age_bars": bucket([(age(e), v) for e, v in vals]),
        "horizon": horizon,
    }
