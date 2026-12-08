"""Chart intelligence: market-structure detectors with explicit definitions.

Every detector returns events with two indices: ``index`` (the bar the
pattern refers to) and ``confirm`` (the first bar at whose close the pattern
is knowable). Evidence is always measured from ``confirm``, so a swing that
needs k future bars to exist is never used before those bars close.

Names like BOS, CHoCH, order block or Wyckoff spring are trader vocabulary.
Here each one is a fixed, testable rule (see ``DEFINITIONS``); the engine
reports whether that rule had a measurable forward edge on this data, not
whether the school of thought is right.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from research.discovery import evidence as ev
from research.discovery.bars import Bars, align_closed, dataset_label, resample
from research.discovery.features import atr, efficiency_ratio, ema, log_returns, rolling_std, rsi


@dataclass
class Event:
    name: str
    index: int
    confirm: int
    direction: int
    price: float
    extra: dict[str, float] | None = None


DEFINITIONS: dict[str, str] = {
    "swing_high": "high[i] > max(high[i-k..i-1]) and high[i] >= max(high[i+1..i+k]); "
    "confirmed at i+k",
    "swing_low": "low[i] < min(low[i-k..i-1]) and low[i] <= min(low[i+1..i+k]); confirmed at i+k",
    "bos_bull": "close[j] > last confirmed swing high while structure trend is up (or undefined)",
    "bos_bear": "close[j] < last confirmed swing low while structure trend is down (or undefined)",
    "choch_bull": "close[j] > last confirmed swing high while structure trend is down",
    "choch_bear": "close[j] < last confirmed swing low while structure trend is up",
    "sweep_high": "high[j] > last unswept confirmed swing high and close[j] < that high",
    "sweep_low": "low[j] < last unswept confirmed swing low and close[j] > that low",
    "equal_highs": "two consecutive confirmed swing highs within tol*ATR of each other",
    "equal_lows": "two consecutive confirmed swing lows within tol*ATR of each other",
    "sr_rejection_support": "low[j] within tol*ATR of a support level built from swings confirmed "
    "before j and close[j] > level",
    "sr_rejection_resistance": "high[j] within tol*ATR of a resistance level and close[j] < level",
    "order_block_bull": "last bearish candle before a bullish BOS whose break bar range >= "
    "disp*ATR; event at the first later bar that trades into the candle's range and closes "
    "above its low",
    "order_block_bear": "mirror of order_block_bull",
    "fvg_bull": "low[i] > high[i-2] and the gap >= min_gap*ATR (three-candle imbalance)",
    "fvg_bear": "high[i] < low[i-2] and the gap >= min_gap*ATR",
    "rsi_div_bull": "swing low lower than the previous swing low while RSI(14) at it is higher",
    "rsi_div_bear": "swing high higher than the previous swing high while RSI(14) at it is lower",
    "wyckoff_spring": "range = last W bars with (max-min) <= R*ATR; low[j] < range low and "
    "close[j] > range low",
    "wyckoff_upthrust": "range as above; high[j] > range high and close[j] < range high",
    "engulfing_bull": "close[j-1] < open[j-1], close[j] > open[j], open[j] <= close[j-1], "
    "close[j] >= open[j-1]",
    "engulfing_bear": "mirror of engulfing_bull",
    "pin_bar_bull": "lower wick >= 2/3 of range and range >= ATR",
    "pin_bar_bear": "upper wick >= 2/3 of range and range >= ATR",
    "inside_bar_break_bull": "bar j-1 inside bar j-2; close[j] > high[j-2]",
    "inside_bar_break_bear": "bar j-1 inside bar j-2; close[j] < low[j-2]",
    "amt_reentry_value": "session opens outside the previous session's 70% value area and a bar "
    "closes back inside it; direction toward the previous point of control",
    "mtf_bos_with_htf_trend": "lower-timeframe BOS in the direction of the last closed "
    "higher-timeframe structure trend",
}

FAILURE: dict[str, str] = {
    "default": "invalid when price closes beyond the pattern's extreme by 1 ATR before the horizon",
    "sweep": "invalid when the next close re-crosses the swept level in the sweep's direction",
    "fvg": "invalid when the gap is fully filled before the horizon",
    "order_block": "invalid when a bar closes through the far side of the block",
}


def swings(bars: Bars, k: int = 3) -> tuple[list[Event], list[Event]]:
    highs, lows = [], []
    h, lo = bars.high, bars.low
    for i in range(k, len(bars) - k):
        if h[i] > h[i - k : i].max() and h[i] >= h[i + 1 : i + k + 1].max():
            highs.append(Event("swing_high", i, i + k, -1, float(h[i])))
        if lo[i] < lo[i - k : i].min() and lo[i] <= lo[i + 1 : i + k + 1].min():
            lows.append(Event("swing_low", i, i + k, 1, float(lo[i])))
    return highs, lows


def _by_confirm(events: list[Event], n: int) -> list[list[Event]]:
    out: list[list[Event]] = [[] for _ in range(n)]
    for e in events:
        if e.confirm < n:
            out[e.confirm].append(e)
    return out


def structure(bars: Bars, k: int = 3) -> tuple[list[Event], np.ndarray]:
    """BOS / CHoCH / sweeps and the structure trend per bar (1, -1, 0)."""
    highs, lows = swings(bars, k)
    hq, lq = _by_confirm(highs, len(bars)), _by_confirm(lows, len(bars))
    last_h: Event | None = None
    last_l: Event | None = None
    h_broken = l_broken = h_swept = l_swept = False
    trend = 0
    trend_arr = np.zeros(len(bars), dtype=int)
    events: list[Event] = []
    a = atr(bars)
    for j in range(len(bars)):
        for e in hq[j]:
            last_h, h_broken, h_swept = e, False, False
        for e in lq[j]:
            last_l, l_broken, l_swept = e, False, False
        c = bars.close[j]
        if last_h is not None and not h_broken and c > last_h.price:
            name = "choch_bull" if trend == -1 else "bos_bull"
            events.append(
                Event(
                    name,
                    j,
                    j,
                    1,
                    float(c),
                    {"level": last_h.price, "swing": last_h.index, "range_atr": _ratio(bars, j, a)},
                )
            )
            h_broken, trend = True, 1
        elif last_h is not None and not h_broken and not h_swept and bars.high[j] > last_h.price:
            events.append(
                Event("sweep_high", j, j, -1, float(bars.high[j]), {"level": last_h.price})
            )
            h_swept = True
        if last_l is not None and not l_broken and c < last_l.price:
            name = "choch_bear" if trend == 1 else "bos_bear"
            events.append(
                Event(
                    name,
                    j,
                    j,
                    -1,
                    float(c),
                    {"level": last_l.price, "swing": last_l.index, "range_atr": _ratio(bars, j, a)},
                )
            )
            l_broken, trend = True, -1
        elif last_l is not None and not l_broken and not l_swept and bars.low[j] < last_l.price:
            events.append(Event("sweep_low", j, j, 1, float(bars.low[j]), {"level": last_l.price}))
            l_swept = True
        trend_arr[j] = trend
    return events, trend_arr


def _ratio(bars: Bars, j: int, a: np.ndarray) -> float:
    return (
        float((bars.high[j] - bars.low[j]) / a[j])
        if np.isfinite(a[j]) and a[j] > 0
        else float("nan")
    )


def equal_levels(bars: Bars, k: int = 3, tol: float = 0.1) -> list[Event]:
    highs, lows = swings(bars, k)
    a = atr(bars)
    out = []
    for group, name, direction in ((highs, "equal_highs", 1), (lows, "equal_lows", -1)):
        for prev, cur in zip(group, group[1:], strict=False):
            unit = a[cur.confirm] if np.isfinite(a[cur.confirm]) else np.nan
            if np.isfinite(unit) and abs(cur.price - prev.price) <= tol * unit:
                out.append(
                    Event(name, cur.index, cur.confirm, direction, cur.price, {"first": prev.index})
                )
    return out


def sr_levels(prices: list[float], tol_abs: float) -> list[dict[str, float]]:
    """1-D clustering of swing prices: neighbours within tol join a level."""
    if not prices:
        return []
    ordered = sorted(prices)
    clusters = [[ordered[0]]]
    for p in ordered[1:]:
        if p - clusters[-1][-1] <= tol_abs:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    return [{"price": float(np.mean(c)), "touches": float(len(c))} for c in clusters]


def sr_rejections(
    bars: Bars, k: int = 3, tol: float = 0.25, min_touches: int = 2, lookback: int = 300
) -> list[Event]:
    highs, lows = swings(bars, k)
    a = atr(bars)
    pivots = sorted(highs + lows, key=lambda e: e.confirm)
    out = []
    start = 0
    for j in range(len(bars)):
        if not np.isfinite(a[j]):
            continue
        while start < len(pivots) and pivots[start].confirm < j - lookback:
            start += 1
        known = [p.price for p in pivots[start:] if p.confirm < j]
        if len(known) < min_touches:
            continue
        unit = tol * a[j]
        for level in sr_levels(known, unit):
            if level["touches"] < min_touches:
                continue
            lv = level["price"]
            if abs(bars.low[j] - lv) <= unit and bars.close[j] > lv and bars.open[j] > lv:
                out.append(
                    Event("sr_rejection_support", j, j, 1, lv, {"touches": level["touches"]})
                )
                break
            if abs(bars.high[j] - lv) <= unit and bars.close[j] < lv and bars.open[j] < lv:
                out.append(
                    Event("sr_rejection_resistance", j, j, -1, lv, {"touches": level["touches"]})
                )
                break
    return out


def order_blocks(bars: Bars, k: int = 3, disp: float = 1.5, max_wait: int = 50) -> list[Event]:
    events, _ = structure(bars, k)
    a = atr(bars)
    out = []
    for e in events:
        if e.name not in ("bos_bull", "bos_bear", "choch_bull", "choch_bear"):
            continue
        j = e.index
        if not np.isfinite(a[j]) or (bars.high[j] - bars.low[j]) < disp * a[j]:
            continue
        bull = e.direction == 1
        start = int(e.extra["swing"]) if e.extra else max(0, j - 20)
        ob = None
        for i in range(j - 1, max(start, j - 30) - 1, -1):
            if (bars.close[i] < bars.open[i]) if bull else (bars.close[i] > bars.open[i]):
                ob = i
                break
        if ob is None:
            continue
        lo_, hi_ = bars.low[ob], bars.high[ob]
        for m in range(j + 1, min(len(bars), j + 1 + max_wait)):
            if bull and bars.low[m] <= hi_:
                if bars.close[m] > lo_:
                    out.append(
                        Event(
                            "order_block_bull",
                            ob,
                            m,
                            1,
                            float(hi_),
                            {"low": lo_, "high": hi_, "bos": j},
                        )
                    )
                break
            if not bull and bars.high[m] >= lo_:
                if bars.close[m] < hi_:
                    out.append(
                        Event(
                            "order_block_bear",
                            ob,
                            m,
                            -1,
                            float(lo_),
                            {"low": lo_, "high": hi_, "bos": j},
                        )
                    )
                break
    return out


def fvgs(bars: Bars, min_gap: float = 0.2) -> list[Event]:
    a = atr(bars)
    out = []
    for i in range(2, len(bars)):
        if not np.isfinite(a[i]):
            continue
        up_gap = bars.low[i] - bars.high[i - 2]
        dn_gap = bars.low[i - 2] - bars.high[i]
        if up_gap >= min_gap * a[i]:
            fill = _first(bars.low[i + 1 :] <= bars.high[i - 2])
            out.append(
                Event(
                    "fvg_bull",
                    i - 1,
                    i,
                    1,
                    float(bars.high[i - 2]),
                    {
                        "top": float(bars.low[i]),
                        "bottom": float(bars.high[i - 2]),
                        "filled_after": -1 if fill < 0 else fill + 1,
                    },
                )
            )
        elif dn_gap >= min_gap * a[i]:
            fill = _first(bars.high[i + 1 :] >= bars.low[i - 2])
            out.append(
                Event(
                    "fvg_bear",
                    i - 1,
                    i,
                    -1,
                    float(bars.low[i - 2]),
                    {
                        "top": float(bars.low[i - 2]),
                        "bottom": float(bars.high[i]),
                        "filled_after": -1 if fill < 0 else fill + 1,
                    },
                )
            )
    return out


def _first(mask: np.ndarray) -> int:
    hit = np.flatnonzero(mask)
    return int(hit[0]) if len(hit) else -1


def volume_profile(bars: Bars, bins: int = 40, value_area: float = 0.7) -> dict[str, object]:
    """Volume by price, spreading each bar's volume evenly over its range."""
    if len(bars) == 0 or not np.any(bars.volume > 0):
        return {"available": False, "reason": "no volume"}
    lo, hi = float(bars.low.min()), float(bars.high.max())
    if hi <= lo:
        return {"available": False, "reason": "flat prices"}
    edges = np.linspace(lo, hi, bins + 1)
    hist = np.zeros(bins)
    for low, high, vol in zip(bars.low, bars.high, bars.volume, strict=True):
        a, b = np.searchsorted(edges, low, "right") - 1, np.searchsorted(edges, high, "left")
        a, b = max(0, min(a, bins - 1)), max(a + 1, min(b, bins))
        hist[a:b] += vol / (b - a)
    poc = int(np.argmax(hist))
    total = hist.sum()
    lo_i = hi_i = poc
    acc = hist[poc]
    while acc < value_area * total and (lo_i > 0 or hi_i < bins - 1):
        down = hist[lo_i - 1] if lo_i > 0 else -1
        up = hist[hi_i + 1] if hi_i < bins - 1 else -1
        if up >= down:
            hi_i += 1
            acc += up
        else:
            lo_i -= 1
            acc += down
    centers = (edges[:-1] + edges[1:]) / 2
    return {
        "available": True,
        "poc": float(centers[poc]),
        "val": float(edges[lo_i]),
        "vah": float(edges[hi_i + 1]),
        "bins": [
            {"price": float(p), "volume": float(v)} for p, v in zip(centers, hist, strict=True)
        ],
    }


def amt_reentries(bars: Bars, session_seconds: int = 86400) -> list[Event]:
    session = bars.t // session_seconds
    ids = np.unique(session)
    out = []
    for prev_s, cur_s in zip(ids, ids[1:], strict=False):
        prev = np.flatnonzero(session == prev_s)
        cur = np.flatnonzero(session == cur_s)
        prof = volume_profile(bars.slice(int(prev[0]), int(prev[-1]) + 1))
        if not prof.get("available"):
            continue
        val, vah, poc = prof["val"], prof["vah"], prof["poc"]
        first_open = bars.open[cur[0]]
        if val <= first_open <= vah:
            continue
        for j in cur:
            if val <= bars.close[j] <= vah:
                out.append(
                    Event(
                        "amt_reentry_value",
                        int(j),
                        int(j),
                        1 if poc > bars.close[j] else -1,
                        float(bars.close[j]),
                        {"val": val, "vah": vah, "poc": poc},
                    )
                )
                break
    return out


def divergences(bars: Bars, k: int = 3) -> list[Event]:
    highs, lows = swings(bars, k)
    r = rsi(bars.close, 14)
    out = []
    for prev, cur in zip(highs, highs[1:], strict=False):
        if (
            np.isfinite(r[prev.index])
            and np.isfinite(r[cur.index])
            and cur.price > prev.price
            and r[cur.index] < r[prev.index]
        ):
            out.append(
                Event(
                    "rsi_div_bear",
                    cur.index,
                    cur.confirm,
                    -1,
                    cur.price,
                    {"rsi": float(r[cur.index]), "prev_rsi": float(r[prev.index])},
                )
            )
    for prev, cur in zip(lows, lows[1:], strict=False):
        if (
            np.isfinite(r[prev.index])
            and np.isfinite(r[cur.index])
            and cur.price < prev.price
            and r[cur.index] > r[prev.index]
        ):
            out.append(
                Event(
                    "rsi_div_bull",
                    cur.index,
                    cur.confirm,
                    1,
                    cur.price,
                    {"rsi": float(r[cur.index]), "prev_rsi": float(r[prev.index])},
                )
            )
    return out


def wyckoff(bars: Bars, window: int = 40, max_range_atr: float = 6.0) -> list[Event]:
    a = atr(bars)
    out = []
    for j in range(window, len(bars)):
        if not np.isfinite(a[j - 1]):
            continue
        hi = bars.high[j - window : j].max()
        lo = bars.low[j - window : j].min()
        if hi - lo > max_range_atr * a[j - 1]:
            continue
        if bars.low[j] < lo and bars.close[j] > lo:
            out.append(
                Event(
                    "wyckoff_spring",
                    j,
                    j,
                    1,
                    float(bars.low[j]),
                    {"range_low": lo, "range_high": hi},
                )
            )
        elif bars.high[j] > hi and bars.close[j] < hi:
            out.append(
                Event(
                    "wyckoff_upthrust",
                    j,
                    j,
                    -1,
                    float(bars.high[j]),
                    {"range_low": lo, "range_high": hi},
                )
            )
    return out


def price_action(bars: Bars) -> list[Event]:
    a = atr(bars)
    o, h, lo, c = bars.open, bars.high, bars.low, bars.close
    out = []
    for j in range(2, len(bars)):
        if c[j - 1] < o[j - 1] and c[j] > o[j] and o[j] <= c[j - 1] and c[j] >= o[j - 1]:
            out.append(Event("engulfing_bull", j, j, 1, float(c[j])))
        elif c[j - 1] > o[j - 1] and c[j] < o[j] and o[j] >= c[j - 1] and c[j] <= o[j - 1]:
            out.append(Event("engulfing_bear", j, j, -1, float(c[j])))
        rng_ = h[j] - lo[j]
        if np.isfinite(a[j]) and rng_ >= a[j] and rng_ > 0:
            if (min(o[j], c[j]) - lo[j]) >= 2 / 3 * rng_:
                out.append(Event("pin_bar_bull", j, j, 1, float(c[j])))
            elif (h[j] - max(o[j], c[j])) >= 2 / 3 * rng_:
                out.append(Event("pin_bar_bear", j, j, -1, float(c[j])))
        if h[j - 1] <= h[j - 2] and lo[j - 1] >= lo[j - 2]:
            if c[j] > h[j - 2]:
                out.append(Event("inside_bar_break_bull", j, j, 1, float(c[j])))
            elif c[j] < lo[j - 2]:
                out.append(Event("inside_bar_break_bear", j, j, -1, float(c[j])))
    return out


def regimes(bars: Bars, er_threshold: float = 0.3, lookback: int = 500) -> dict[str, np.ndarray]:
    """Per-bar regime labels using only past data.

    trend: 1 up, -1 down, 0 range (efficiency ratio below threshold)
    volatility: 0 low, 1 normal, 2 high by the percentile of 20-bar volatility
    within the previous ``lookback`` bars.
    """
    er = efficiency_ratio(bars.close, 20)
    slope = np.sign(ema(bars.close, 20) - ema(bars.close, 50))
    trend = np.where(np.isfinite(er) & (er >= er_threshold), slope, 0).astype(int)
    vol = rolling_std(log_returns(bars.close), 20)
    vreg = np.ones(len(bars), dtype=int)
    for i in range(len(bars)):
        if not np.isfinite(vol[i]):
            continue
        hist = vol[max(0, i - lookback) : i + 1]
        hist = hist[np.isfinite(hist)]
        if len(hist) < 50:
            continue
        pct = np.mean(hist <= vol[i])
        vreg[i] = 0 if pct < 1 / 3 else (2 if pct > 2 / 3 else 1)
    return {"trend": trend, "volatility": vreg}


DETECTORS = {
    "structure": lambda b, p: structure(b, p.get("k", 3))[0],
    "equal_levels": lambda b, p: equal_levels(b, p.get("k", 3), p.get("tol", 0.1)),
    "sr": lambda b, p: sr_rejections(b, p.get("k", 3)),
    "order_blocks": lambda b, p: order_blocks(b, p.get("k", 3), p.get("disp", 1.5)),
    "fvg": lambda b, p: fvgs(b, p.get("min_gap", 0.2)),
    "divergence": lambda b, p: divergences(b, p.get("k", 3)),
    "wyckoff": lambda b, p: wyckoff(b),
    "price_action": lambda b, p: price_action(b),
    "amt": lambda b, p: amt_reentries(b),
}


def analyze(
    bars: Bars,
    *,
    params: dict[str, object] | None = None,
    horizon: int = 10,
    seed: int = 0,
    detectors: list[str] | None = None,
    higher_timeframe: str | None = None,
    n_perm: int = 1000,
) -> dict[str, object]:
    """Run detectors, attach evidence, correct for multiple testing."""
    params = dict(params or {})
    dataset = dataset_label(bars)
    events: list[Event] = []
    for name in detectors or list(DETECTORS):
        events.extend(DETECTORS[name](bars, params))
    if higher_timeframe:
        events.extend(_mtf_events(bars, higher_timeframe, int(params.get("k", 3))))
    grouped: dict[str, list[Event]] = {}
    for e in events:
        grouped.setdefault(e.name, []).append(e)
    records = []
    for i, (name, group) in enumerate(sorted(grouped.items())):
        direction = np.array([e.direction for e in group])
        confirm = np.array([e.confirm for e in group])
        evidence = ev.evaluate(
            bars, confirm, direction, horizon=horizon, seed=seed + i, n_perm=n_perm
        )
        family = (
            "fvg"
            if name.startswith("fvg")
            else (
                "sweep"
                if name.startswith("sweep")
                else ("order_block" if name.startswith("order_block") else "default")
            )
        )
        rec_params = {**params, "horizon": horizon, "htf": higher_timeframe}
        records.append(
            ev.PatternRecord(
                pattern_id=ev.pattern_id(name, rec_params, dataset),
                name=name,
                family="chart",
                instrument=bars.instrument,
                timeframe=bars.timeframe,
                definition=DEFINITIONS.get(name, name),
                params=rec_params,
                occurrences=[
                    {
                        "index": e.index,
                        "confirm": e.confirm,
                        "time": int(bars.t[e.confirm]),
                        "price": e.price,
                        **(e.extra or {}),
                    }
                    for e in group
                ],
                evidence=evidence,
                failure_conditions=[
                    FAILURE[family],
                    "edge must hold out of sample and after costs",
                ],
                significance="",
                confidence="",
                dataset=dataset,
                series=bars.series,
            )
        )
    ev.apply_correction(records)
    reg = regimes(bars)
    _, trend = structure(bars, int(params.get("k", 3)))
    highs, lows = swings(bars, int(params.get("k", 3)))
    a = atr(bars)
    last_atr = float(a[-1]) if len(a) and np.isfinite(a[-1]) else 0.0
    return {
        "dataset": dataset,
        "series": bars.series,
        "instrument": bars.instrument,
        "timeframe": bars.timeframe,
        "patterns": records,
        "structure_trend": int(trend[-1]) if len(trend) else 0,
        "regime": {"trend": int(reg["trend"][-1]), "volatility": int(reg["volatility"][-1])},
        "levels": sr_levels([e.price for e in highs[-30:] + lows[-30:]], 0.25 * last_atr)
        if last_atr
        else [],
        "volume_profile": {
            k: v
            for k, v in volume_profile(bars.slice(max(0, len(bars) - 500), len(bars))).items()
            if k != "bins"
        },
    }


def _mtf_events(bars: Bars, timeframe: str, k: int) -> list[Event]:
    htf = resample(bars, timeframe)
    _, htf_trend = structure(htf, k)
    mapping = align_closed(htf, bars)
    ltf_events, _ = structure(bars, k)
    out = []
    for e in ltf_events:
        if e.name not in ("bos_bull", "bos_bear"):
            continue
        h = mapping[e.confirm]
        if h >= 0 and htf_trend[h] == e.direction:
            out.append(
                Event(
                    "mtf_bos_with_htf_trend",
                    e.index,
                    e.confirm,
                    e.direction,
                    e.price,
                    {"htf_index": float(h)},
                )
            )
    return out
