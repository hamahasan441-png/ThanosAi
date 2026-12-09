"""Liquidity intelligence: reference levels and what price did at them.

"Liquidity" here means a price level where resting orders are commonly
assumed to sit: previous day and week highs/lows, session highs/lows,
confirmed swing points and equal highs/lows. Bar data cannot show actual
orders. Every result describes observable price behaviour at a level and
makes no claim about who traded there or why.

A wick beyond a level is not automatically a sweep. ``SweepRules`` set the
evidence each classification needs, and a breach that meets none of them
stays ``breach_undetermined``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from research.discovery import chart
from research.discovery.bars import Bars, bucket_start
from research.discovery.features import atr
from research.intelligence import sessions
from research.intelligence.events import EventRecord, make_event

VERSION = "9.1"
OBSERVABILITY_NOTE = (
    "Observable price behaviour at reference levels. Order flow and resting orders are "
    "not observable in bar data, so nothing here claims institutional activity."
)

ALGORITHMS: dict[str, dict[str, str]] = {
    "liquidity_sweep": {
        "definition": "level breached by >= min_penetration_atr and <= max_penetration_atr "
        "(ATR14 of the bar before), no acceptance, and a close back on the original side "
        "within reject_within bars; confirmed at that close; direction away from the level"
    },
    "deep_breach_rejected": {
        "definition": "as liquidity_sweep but the breach was deeper than max_penetration_atr; "
        "not called a sweep"
    },
    "breakout_accepted": {
        "definition": "accept_closes consecutive closes beyond the level starting at the "
        "breach bar; direction of the breach"
    },
    "breakout_trap": {
        "definition": "an accepted breakout followed by a close back on the original side "
        "within trap_bars; direction against the breach"
    },
    "failed_liquidity_grab": {
        "definition": "a liquidity_sweep after which price closes beyond the level again "
        "within horizon bars; confirmed at that close; direction of the original breach"
    },
    "breach_undetermined": {
        "definition": "a breach that met neither acceptance nor rejection within the window"
    },
}
LEVEL_KINDS = (
    "previous_day_high",
    "previous_day_low",
    "previous_week_high",
    "previous_week_low",
    "session_high",
    "session_low",
    "swing_high",
    "swing_low",
    "equal_highs",
    "equal_lows",
)


@dataclass
class SweepRules:
    min_penetration_atr: float = 0.05
    max_penetration_atr: float = 1.0
    reject_within: int = 3
    accept_closes: int = 2
    trap_bars: int = 10
    displacement_atr: float = 1.0
    reaction_window: int = 5
    horizon: int = 10
    max_age: int = 500
    swing_k: int = 5
    day_roll: str = "new_york_17"


@dataclass
class Level:
    kind: str
    side: str  # "buy_side" above price (highs), "sell_side" below (lows)
    price: float
    confirm: int
    source_index: int
    detail: str = ""

    @property
    def above(self) -> bool:
        return self.side == "buy_side"


def _period_levels(bars: Bars, ids: np.ndarray, kind: str) -> list[Level]:
    out = []
    edges = np.flatnonzero(np.diff(ids)) + 1
    starts = np.concatenate(([0], edges))
    ends = np.concatenate((edges, [len(bars)]))
    # The last period is still open; its high and low are not final.
    for s, e in zip(starts[:-1], ends[:-1], strict=True):
        hi_i = s + int(np.argmax(bars.high[s:e]))
        lo_i = s + int(np.argmin(bars.low[s:e]))
        out.append(Level(f"{kind}_high", "buy_side", float(bars.high[hi_i]), e - 1, hi_i))
        out.append(Level(f"{kind}_low", "sell_side", float(bars.low[lo_i]), e - 1, lo_i))
    return out


def levels(bars: Bars, rules: SweepRules | None = None) -> list[Level]:
    """Every reference level with the bar at whose close it became known."""
    r = rules or SweepRules()
    out: list[Level] = []
    if bars.step < 86400:
        day = sessions.fx_day(bars.t) if r.day_roll == "new_york_17" else bars.t // 86400
        out += _period_levels(bars, day, "previous_day")
    if bars.step < 604800:
        out += _period_levels(bars, bucket_start(bars.t, "W1"), "previous_week")
    if bars.step <= 3600:
        flags = sessions.session_flags(bars.t)
        for name in ("asia", "london", "new_york"):
            f = flags[name].astype(int)
            run_id = np.cumsum(np.concatenate(([1], np.diff(f) != 0)))
            for rid in np.unique(run_id[f == 1]):
                idx = np.flatnonzero(run_id == rid)
                s, e = int(idx[0]), int(idx[-1]) + 1
                if e >= len(bars):
                    continue  # session still running at the end of the data
                hi_i = s + int(np.argmax(bars.high[s:e]))
                lo_i = s + int(np.argmin(bars.low[s:e]))
                out.append(
                    Level("session_high", "buy_side", float(bars.high[hi_i]), e - 1, hi_i, name)
                )
                out.append(
                    Level("session_low", "sell_side", float(bars.low[lo_i]), e - 1, lo_i, name)
                )
    highs, lows = chart.swings(bars, r.swing_k)
    out += [Level("swing_high", "buy_side", e.price, e.confirm, e.index) for e in highs]
    out += [Level("swing_low", "sell_side", e.price, e.confirm, e.index) for e in lows]
    for e in chart.equal_levels(bars, 3, 0.1):
        side = "buy_side" if e.name == "equal_highs" else "sell_side"
        out.append(Level(e.name, side, e.price, e.confirm, e.index))
    # One bar can be the extreme of two overlapping sessions. That is one
    # level, known at the earlier session close and named after that session
    # (the later name is not known yet at that time).
    merged: dict[tuple[str, str, float, int], Level] = {}
    for lv in sorted(out, key=lambda x: x.confirm):
        merged.setdefault((lv.kind, lv.side, lv.price, lv.source_index), lv)
    return sorted(merged.values(), key=lambda lv: (lv.confirm, lv.kind))


def _outcome(
    bars: Bars, a: np.ndarray, j: int, c: int, d: int, r: SweepRules, breach_dir: int
) -> dict[str, Any]:
    """What happened after the event became known (research label only).

    ``forward_atr``, MFE and MAE follow the event's direction; ``result`` is
    relative to the breach: continuation keeps going past the level, reversal
    comes back.
    """
    n = len(bars)
    unit = a[j - 1] if j > 0 and np.isfinite(a[j - 1]) else a[j]
    end = min(n - 1, c + r.horizon)
    if c + r.horizon >= n or not np.isfinite(unit) or unit <= 0:
        return {"complete": False}
    path_hi = bars.high[c + 1 : end + 1]
    path_lo = bars.low[c + 1 : end + 1]
    entry = bars.close[c]
    fwd = d * (bars.close[end] - entry) / unit
    mfe = (path_hi.max() - entry) / unit if d == 1 else (entry - path_lo.min()) / unit
    mae = (entry - path_lo.min()) / unit if d == 1 else (path_hi.max() - entry) / unit
    reach = np.flatnonzero((d * (bars.close[c + 1 : end + 1] - entry) / unit) >= 1.0)
    rw = min(n - 1, c + r.reaction_window)
    disp = float(np.max(bars.high[c + 1 : rw + 1] - bars.low[c + 1 : rw + 1]) / unit)
    after = a[end] if np.isfinite(a[end]) else np.nan
    moved = breach_dir * (bars.close[end] - entry) / unit
    return {
        "complete": True,
        "forward_atr": float(fwd),
        "mfe_atr": float(mfe),
        "mae_atr": float(mae),
        "bars_to_1atr": int(reach[0] + 1) if len(reach) else None,
        "displacement": disp >= r.displacement_atr,
        "max_range_atr_after": disp,
        "volatility_ratio": float(after / unit) if np.isfinite(after) else None,
        "result": "continuation" if moved >= 0.5 else ("reversal" if moved <= -0.5 else "neither"),
    }


def interactions(
    bars: Bars, rules: SweepRules | None = None, lvls: list[Level] | None = None
) -> list[EventRecord]:
    """Classify the first breach of each level after it became known."""
    r = rules or SweepRules()
    lvls = lvls if lvls is not None else levels(bars, r)
    a = atr(bars)
    n = len(bars)
    out: list[EventRecord] = []
    by_confirm: dict[int, list[Level]] = {}
    for lv in lvls:
        by_confirm.setdefault(lv.confirm, []).append(lv)
    active: list[Level] = []
    for j in range(n):
        still = []
        for lv in active:
            if j - lv.confirm > r.max_age:
                continue
            breached = bars.high[j] > lv.price if lv.above else bars.low[j] < lv.price
            unit = a[j - 1] if j > 0 else np.nan
            if not breached or not np.isfinite(unit) or unit <= 0:
                still.append(lv)
                continue
            pen = (bars.high[j] - lv.price if lv.above else lv.price - bars.low[j]) / unit
            if pen < r.min_penetration_atr:
                still.append(lv)  # a touch, not a breach; the level stays live
                continue
            ev = _classify(bars, a, lv, j, float(pen), r)  # [] while still pending
            out.extend(ev)
        active = still + by_confirm.get(j, [])
    return out


def _classify(
    bars: Bars, a: np.ndarray, lv: Level, j: int, pen: float, r: SweepRules
) -> list[EventRecord]:
    up = lv.above
    beyond = (lambda x: x > lv.price) if up else (lambda x: x < lv.price)
    breach_dir = 1 if up else -1
    n = len(bars)
    ctx = {
        "level_kind": lv.kind,
        "level_price": lv.price,
        "level_known_index": lv.confirm,
        "level_source_index": lv.source_index,
        "session": lv.detail or None,
        "breached": True,
        "penetration_atr": round(pen, 4),
    }
    closes = bars.close
    accept_end = j + r.accept_closes - 1
    accepted = accept_end < n and all(beyond(closes[m]) for m in range(j, accept_end + 1))
    events: list[EventRecord] = []

    def make(name: str, c: int, d: int, extra: dict[str, Any]) -> EventRecord:
        e = make_event(
            bars,
            name,
            "liquidity",
            j,
            c,
            d,
            lv.price,
            algorithm=f"liquidity.{name}",
            version=VERSION,
            invalidation="invalid if price closes beyond the level again in the breach direction"
            if name == "liquidity_sweep"
            else "invalid if price closes back across the level",
            context={**ctx, **extra},
            key=f"{lv.kind}:{lv.price:.10g}",
        )
        e.outcome = _outcome(bars, a, j, c, d, r, breach_dir)
        return e

    if accepted:
        c = j + r.accept_closes - 1
        events.append(make("breakout_accepted", c, breach_dir, {"acceptance": "accepted"}))
        for m in range(c + 1, min(n, c + 1 + r.trap_bars)):
            if not beyond(closes[m]):
                events.append(make("breakout_trap", m, -breach_dir, {"acceptance": "reclaimed"}))
                break
        return events
    # Only bars that exist are read: a close back across the level is final
    # when it happens, even if later bars are not available yet.
    back = next((m for m in range(j, min(j + r.reject_within, n)) if not beyond(closes[m])), None)
    if back is None:
        c = j + max(r.reject_within, r.accept_closes) - 1
        if c >= n or accept_end >= n:
            return []  # pending: not decidable with the data available
        return [make("breach_undetermined", c, 0, {"acceptance": "undetermined"})]
    name = "liquidity_sweep" if pen <= r.max_penetration_atr else "deep_breach_rejected"
    sweep = make(name, back, -breach_dir, {"acceptance": "rejected"})
    events.append(sweep)
    if name == "liquidity_sweep":
        for m in range(back + 1, min(n, back + 1 + r.horizon)):
            if beyond(closes[m]):
                sweep.outcome["sweep_failed"] = True
                events.append(
                    make("failed_liquidity_grab", m, breach_dir, {"acceptance": "re-broken"})
                )
                break
        else:
            sweep.outcome.setdefault("sweep_failed", False)
    return events


def liquidity_map(bars: Bars, j: int, lvls: list[Level], tol_atr: float = 0.3) -> dict[str, Any]:
    """Levels known and not yet breached at bar ``j``, grouped into pools."""
    a = atr(bars)
    unit = a[j] if np.isfinite(a[j]) else 0.0
    live = []
    for lv in lvls:
        if lv.confirm > j:
            continue
        seg_hi = bars.high[lv.confirm + 1 : j + 1]
        seg_lo = bars.low[lv.confirm + 1 : j + 1]
        hit = (seg_hi > lv.price).any() if lv.above else (seg_lo < lv.price).any()
        if not hit:
            live.append(lv)
    live.sort(key=lambda lv: lv.price)
    pools: list[dict[str, Any]] = []
    for lv in live:
        if (
            pools
            and unit
            and lv.price - pools[-1]["high"] <= tol_atr * unit
            and (pools[-1]["side"] == lv.side)
        ):
            pools[-1]["high"] = lv.price
            pools[-1]["count"] += 1
            pools[-1]["kinds"].append(lv.kind)
        else:
            pools.append(
                {"side": lv.side, "low": lv.price, "high": lv.price, "count": 1, "kinds": [lv.kind]}
            )
    return {
        "as_of_index": j,
        "as_of_known_at": int(bars.t[j]) + bars.step,
        "levels": [asdict(lv) for lv in live[-60:]],
        "pools": [p for p in pools if p["count"] >= 2],
        "note": OBSERVABILITY_NOTE,
    }


def summary(events: list[EventRecord]) -> list[dict[str, Any]]:
    """Counts and outcome averages per (classification, level kind)."""
    groups: dict[tuple[str, str], list[EventRecord]] = {}
    for e in events:
        groups.setdefault((e.name, e.context.get("level_kind", "")), []).append(e)
    rows = []
    for (name, kind), group in sorted(groups.items()):
        done = [e.outcome for e in group if e.outcome.get("complete")]
        rows.append(
            {
                "classification": name,
                "level_kind": kind,
                "count": len(group),
                "complete": len(done),
                "reversal_rate": _mean([o["result"] == "reversal" for o in done]),
                "continuation_rate": _mean([o["result"] == "continuation" for o in done]),
                "mean_forward_atr": _mean([o["forward_atr"] for o in done]),
                "mean_mfe_atr": _mean([o["mfe_atr"] for o in done]),
                "mean_mae_atr": _mean([o["mae_atr"] for o in done]),
                "displacement_rate": _mean([o["displacement"] for o in done]),
                "failed_rate": _mean([o.get("sweep_failed", False) for o in done])
                if name == "liquidity_sweep"
                else None,
            }
        )
    return rows


def _mean(values: list[Any]) -> float | None:
    return float(np.mean(values)) if values else None
