"""Price-structure intelligence.

Internal (small swing window) and external (large swing window) structure,
swing classification, market-structure shifts, displacement, volatility
compression and expansion, ranges, breakouts and failed breakouts, impulse
and corrective legs, trend exhaustion and structural reversals.

Each rule below is written out in ``ALGORITHMS``. An event's ``confirm`` is
the first bar at whose close every input of the rule existed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from research.discovery import chart
from research.discovery.bars import Bars
from research.discovery.features import atr, efficiency_ratio, sma, true_range
from research.intelligence.events import EventRecord, make_event

VERSION = "9.1"

ALGORITHMS: dict[str, dict[str, str]] = {
    "hh": {"definition": "confirmed swing high above the previous confirmed swing high"},
    "lh": {"definition": "confirmed swing high at or below the previous confirmed swing high"},
    "hl": {"definition": "confirmed swing low above the previous confirmed swing low"},
    "ll": {"definition": "confirmed swing low at or below the previous confirmed swing low"},
    "internal_bos_bull": {"definition": "chart.bos_bull with swing window k_internal"},
    "internal_bos_bear": {"definition": "chart.bos_bear with swing window k_internal"},
    "internal_choch_bull": {"definition": "chart.choch_bull with swing window k_internal"},
    "internal_choch_bear": {"definition": "chart.choch_bear with swing window k_internal"},
    "external_bos_bull": {"definition": "chart.bos_bull with swing window k_external"},
    "external_bos_bear": {"definition": "chart.bos_bear with swing window k_external"},
    "external_choch_bull": {"definition": "chart.choch_bull with swing window k_external"},
    "external_choch_bear": {"definition": "chart.choch_bear with swing window k_external"},
    "mss_bull": {
        "definition": "external CHoCH up whose break bar is a displacement candle "
        "(range >= disp*ATR[j-1] and body >= 0.6*range)"
    },
    "mss_bear": {"definition": "mirror of mss_bull"},
    "displacement_bull": {
        "definition": "close > open, body >= mult*ATR14[j-1] and body >= body_frac*range"
    },
    "displacement_bear": {"definition": "mirror of displacement_bull"},
    "compression_start": {
        "definition": "SMA5(true range)/SMA50(true range) crosses below `low` (default 0.6)"
    },
    "expansion_start": {
        "definition": "SMA5(true range)/SMA50(true range) crosses above `high` (default 1.6)"
    },
    "range_formed": {
        "definition": "ER(window) <= er_max and max(high)-min(low) over the window <= "
        "width_atr*ATR14 (first bar of a run)"
    },
    "breakout_bull": {
        "definition": "close above an active range high, then `confirm_bars` closes stay above; "
        "confirmed at the last of them"
    },
    "breakout_bear": {"definition": "mirror of breakout_bull"},
    "failed_breakout_bull": {
        "definition": "close above an active range high, then a close back below it within "
        "`confirm_bars`; confirmed at that close; direction -1"
    },
    "false_breakdown": {
        "definition": "close below an active range low, then a close back above it within "
        "`confirm_bars`; direction +1"
    },
    "impulse_leg_up": {
        "definition": "leg between alternating swings with size >= impulse_atr*ATR and speed "
        ">= min_speed ATR/bar; final when the next opposite swing confirms"
    },
    "impulse_leg_down": {"definition": "mirror of impulse_leg_up"},
    "corrective_leg_up": {"definition": "up leg that is not an impulse"},
    "corrective_leg_down": {"definition": "down leg that is not an impulse"},
    "trend_exhaustion_bull": {
        "definition": "three consecutive up impulse legs, each a higher high, each smaller than "
        "the previous one; direction -1"
    },
    "trend_exhaustion_bear": {"definition": "mirror of trend_exhaustion_bull; direction +1"},
    "structural_reversal_bear": {
        "definition": "external CHoCH down within `reversal_window` bars after "
        "trend_exhaustion_bull"
    },
    "structural_reversal_bull": {"definition": "mirror of structural_reversal_bear"},
}
INVALIDATION = {
    "default": "invalid if price closes 1 ATR beyond the event's reference level against "
    "its direction",
    "breakout": "invalid if a close returns inside the range",
    "range": "invalid when a breakout is confirmed",
    "exhaustion": "invalid if a new impulse leg larger than the last one follows",
}


@dataclass
class StructureParams:
    k_internal: int = 2
    k_external: int = 5
    disp: float = 1.5
    body_frac: float = 0.6
    comp_low: float = 0.6
    comp_high: float = 1.6
    range_window: int = 20
    er_max: float = 0.3
    width_atr: float = 4.0
    confirm_bars: int = 3
    impulse_atr: float = 2.0
    min_speed: float = 0.25
    reversal_window: int = 30


def _ev(bars: Bars, name: str, i: int, c: int, d: int, p: float, **ctx: Any) -> EventRecord:
    kind = (
        "breakout"
        if "breakout" in name or "breakdown" in name
        else ("range" if name == "range_formed" else "default")
    )
    if "exhaustion" in name:
        kind = "exhaustion"
    return make_event(
        bars,
        name,
        "structure",
        i,
        c,
        d,
        p,
        algorithm=f"structure.{name}",
        version=VERSION,
        invalidation=INVALIDATION[kind],
        context=ctx,
    )


def swing_events(bars: Bars, k: int) -> list[EventRecord]:
    highs, lows = chart.swings(bars, k)
    out = []
    for group, up, down in ((highs, "hh", "lh"), (lows, "hl", "ll")):
        for prev, cur in zip(group, group[1:], strict=False):
            name = up if cur.price > prev.price else down
            out.append(_ev(bars, name, cur.index, cur.confirm, cur.direction, cur.price, k=k))
    return out


def structure_events(bars: Bars, p: StructureParams) -> list[EventRecord]:
    a = atr(bars)
    out = []
    for scope, k in (("internal", p.k_internal), ("external", p.k_external)):
        events, _ = chart.structure(bars, k)
        for e in events:
            if not e.name.startswith(("bos", "choch")):
                continue
            level = (e.extra or {}).get("level", e.price)
            out.append(_ev(bars, f"{scope}_{e.name}", e.index, e.confirm, e.direction, level, k=k))
            if scope == "external" and e.name.startswith("choch"):
                j = e.index
                rng = bars.high[j] - bars.low[j]
                body = abs(bars.close[j] - bars.open[j])
                prev = a[j - 1] if j > 0 else np.nan
                if np.isfinite(prev) and rng >= p.disp * prev and body >= p.body_frac * rng:
                    name = "mss_bull" if e.direction == 1 else "mss_bear"
                    out.append(
                        _ev(bars, name, j, j, e.direction, level, range_atr=float(rng / prev))
                    )
    return out


def displacement_events(bars: Bars, p: StructureParams) -> list[EventRecord]:
    a = atr(bars)
    body = bars.close - bars.open
    rng = bars.high - bars.low
    out = []
    for j in range(1, len(bars)):
        prev = a[j - 1]
        if not np.isfinite(prev) or prev <= 0:
            continue
        if abs(body[j]) >= p.disp * prev and abs(body[j]) >= p.body_frac * rng[j]:
            d = 1 if body[j] > 0 else -1
            name = "displacement_bull" if d == 1 else "displacement_bear"
            out.append(
                _ev(bars, name, j, j, d, float(bars.close[j]), body_atr=float(abs(body[j]) / prev))
            )
    return out


def volatility_phase_events(bars: Bars, p: StructureParams) -> list[EventRecord]:
    tr = true_range(bars)
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = sma(tr, 5) / sma(tr, 50)
    out = []
    for j in range(1, len(bars)):
        r0, r1 = ratio[j - 1], ratio[j]
        if not (np.isfinite(r0) and np.isfinite(r1)):
            continue
        if r1 <= p.comp_low < r0:
            out.append(_ev(bars, "compression_start", j, j, 0, float(bars.close[j]), ratio=r1))
        elif r1 >= p.comp_high > r0:
            out.append(_ev(bars, "expansion_start", j, j, 0, float(bars.close[j]), ratio=r1))
    return out


def range_events(bars: Bars, p: StructureParams) -> list[EventRecord]:
    """Ranges and what happened at their edges. A breakout is only classified
    once ``confirm_bars`` later closes exist; until then it is pending and not
    emitted."""
    n, w = len(bars), p.range_window
    er = efficiency_ratio(bars.close, w)
    a = atr(bars)
    out: list[EventRecord] = []
    rng_hi = rng_lo = None
    in_range = False
    j = w
    while j < n:
        hi = float(bars.high[j - w + 1 : j + 1].max())
        lo = float(bars.low[j - w + 1 : j + 1].min())
        cond = (
            np.isfinite(er[j])
            and np.isfinite(a[j])
            and er[j] <= p.er_max
            and hi - lo <= p.width_atr * a[j]
        )
        c = bars.close[j]
        if rng_hi is not None and (c > rng_hi or c < rng_lo):
            up = c > rng_hi
            level = rng_hi if up else rng_lo
            end = j + p.confirm_bars
            back = None
            # A close back inside the range is knowable at that bar, even if
            # the full confirmation window has not elapsed yet.
            for m in range(j + 1, min(end, n - 1) + 1):
                if (bars.close[m] < level) if up else (bars.close[m] > level):
                    back = m
                    break
            if back is None and end >= n:
                break  # still pending at the end of the data
            ctx = {"range_high": rng_hi, "range_low": rng_lo, "break_index": j}
            if back is None:
                name = "breakout_bull" if up else "breakout_bear"
                out.append(_ev(bars, name, j, end, 1 if up else -1, level, **ctx))
                j = end + 1
            else:
                name = "failed_breakout_bull" if up else "false_breakdown"
                out.append(_ev(bars, name, j, back, -1 if up else 1, level, **ctx))
                j = back + 1
            rng_hi = rng_lo = None
            in_range = False
            continue
        if cond:
            if not in_range:
                out.append(_ev(bars, "range_formed", j, j, 0, float(c), high=hi, low=lo))
            in_range = True
            rng_hi, rng_lo = hi, lo
        else:
            in_range = False
        j += 1
    return out


def legs(bars: Bars, k: int, p: StructureParams) -> list[dict[str, Any]]:
    """Legs between alternating swings, built in confirmation order.

    A run of same-side swings keeps only the most extreme one, so a leg's end
    point can move until the next opposite swing confirms. The leg is final,
    and known, at that confirmation.
    """
    highs, lows = chart.swings(bars, k)
    pivots = sorted(highs + lows, key=lambda e: (e.confirm, e.index))
    a = atr(bars)
    chain: list[chart.Event] = []
    out: list[dict[str, Any]] = []
    for e in pivots:
        if chain and chain[-1].name == e.name:
            better = (
                e.price > chain[-1].price if e.name == "swing_high" else e.price < chain[-1].price
            )
            if better:
                chain[-1] = e
            continue
        if len(chain) >= 2:
            p0, p1 = chain[-2], chain[-1]
            unit = a[p1.index]
            if np.isfinite(unit) and unit > 0:
                size = abs(p1.price - p0.price) / unit
                nbars = max(1, p1.index - p0.index)
                up = p1.name == "swing_high"
                impulse = size >= p.impulse_atr and size / nbars >= p.min_speed
                prev = out[-1]["size_atr"] if out else None
                out.append(
                    {
                        "start": p0.index,
                        "end": p1.index,
                        "known": e.confirm,
                        "direction": 1 if up else -1,
                        "size_atr": float(size),
                        "bars": int(nbars),
                        "kind": "impulse" if impulse else "corrective",
                        "start_price": p0.price,
                        "end_price": p1.price,
                        "retracement_of_previous": (float(size / prev) if prev else None),
                    }
                )
        chain.append(e)
    return out


def leg_events(bars: Bars, legs_: list[dict[str, Any]]) -> list[EventRecord]:
    out = []
    for leg in legs_:
        name = f"{leg['kind']}_leg_{'up' if leg['direction'] == 1 else 'down'}"
        out.append(
            _ev(
                bars,
                name,
                leg["end"],
                leg["known"],
                leg["direction"],
                leg["end_price"],
                size_atr=leg["size_atr"],
                leg_bars=leg["bars"],
            )
        )
    return out


def exhaustion_events(
    bars: Bars, legs_: list[dict[str, Any]], structure: list[EventRecord], p: StructureParams
) -> list[EventRecord]:
    out = []
    for d in (1, -1):
        run: list[dict[str, Any]] = []
        for leg in legs_:
            if leg["direction"] != d:
                continue
            if leg["kind"] != "impulse":
                run = []
                continue
            if run and (
                (leg["end_price"] <= run[-1]["end_price"])
                if d == 1
                else (leg["end_price"] >= run[-1]["end_price"])
            ):
                run = []
            run.append(leg)
            if len(run) >= 3 and run[-1]["size_atr"] < run[-2]["size_atr"] < run[-3]["size_atr"]:
                last = run[-1]
                name = "trend_exhaustion_bull" if d == 1 else "trend_exhaustion_bear"
                out.append(
                    _ev(
                        bars,
                        name,
                        last["end"],
                        last["known"],
                        -d,
                        last["end_price"],
                        sizes=[round(x["size_atr"], 3) for x in run[-3:]],
                    )
                )
                run = []
    rev = []
    chochs = [e for e in structure if e.name.startswith("external_choch")]
    for ex in out:
        want = (
            "external_choch_bear" if ex.name == "trend_exhaustion_bull" else "external_choch_bull"
        )
        for c in chochs:
            if c.name == want and ex.confirm <= c.confirm <= ex.confirm + p.reversal_window:
                name = (
                    "structural_reversal_bear" if ex.direction == -1 else "structural_reversal_bull"
                )
                rev.append(
                    _ev(
                        bars,
                        name,
                        c.index,
                        c.confirm,
                        ex.direction,
                        c.price,
                        exhaustion=ex.event_id,
                    )
                )
                break
    return out + rev


def detect(bars: Bars, params: StructureParams | None = None) -> list[EventRecord]:
    p = params or StructureParams()
    struct = structure_events(bars, p)
    lg = legs(bars, p.k_external, p)
    events = (
        swing_events(bars, p.k_external)
        + struct
        + displacement_events(bars, p)
        + volatility_phase_events(bars, p)
        + range_events(bars, p)
        + leg_events(bars, lg)
        + exhaustion_events(bars, lg, struct, p)
    )
    return sorted(events, key=lambda e: (e.confirm, e.name))


def state_at(bars: Bars, j: int, p: StructureParams | None = None) -> dict[str, Any]:
    """Structural state using only bars up to ``j``."""
    p = p or StructureParams()
    sub = bars.slice(0, j + 1)
    _, trend_ext = chart.structure(sub, p.k_external)
    _, trend_int = chart.structure(sub, p.k_internal)
    lg = legs(sub, p.k_external, p)
    return {
        "external_trend": int(trend_ext[-1]) if len(trend_ext) else 0,
        "internal_trend": int(trend_int[-1]) if len(trend_int) else 0,
        "conflict": bool(len(trend_ext) and trend_ext[-1] * trend_int[-1] < 0),
        "last_leg": lg[-1] if lg else None,
    }
