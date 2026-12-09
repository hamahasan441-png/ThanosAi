"""Price-action intelligence: candle anatomy, named candle events and a
search over combinations of candle features.

Combinations are mined on the training split only and every combination that
met the support threshold is counted in the multiple-testing correction, not
just the ones that looked good.
"""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np

from research.discovery import chart, discovery
from research.discovery.bars import Bars
from research.discovery.evidence import forward_atr_returns
from research.discovery.features import atr
from research.intelligence import sessions
from research.intelligence.events import EventRecord, make_event

VERSION = "9.1"
ALGORITHMS = {
    "outside_bar_bull": {"definition": "high > high[j-1], low < low[j-1], close > open"},
    "outside_bar_bear": {"definition": "high > high[j-1], low < low[j-1], close < open"},
    "momentum_bull": {"definition": "body >= 1.2*ATR14[j-1] and close location >= 0.8"},
    "momentum_bear": {"definition": "body >= 1.2*ATR14[j-1] and close location <= 0.2"},
    "rejection_bull": {"definition": "lower wick >= 0.6*range, range >= ATR14[j-1], CLV >= 0.6"},
    "rejection_bear": {"definition": "upper wick >= 0.6*range, range >= ATR14[j-1], CLV <= 0.4"},
    "exhaustion_after_up_run": {
        "definition": ">= 4 consecutive higher closes, then range >= 1.5*ATR14[j-1] with CLV "
        "<= 0.3; direction -1"
    },
    "exhaustion_after_down_run": {"definition": "mirror; direction +1"},
    "gap_up": {"definition": "open - close[j-1] >= 0.3*ATR14[j-1]"},
    "gap_down": {"definition": "close[j-1] - open >= 0.3*ATR14[j-1]"},
    "three_up_closes": {"definition": "third consecutive higher close"},
    "three_down_closes": {"definition": "third consecutive lower close"},
}
CLASSIC = {
    "engulfing_bull",
    "engulfing_bear",
    "pin_bar_bull",
    "pin_bar_bear",
    "inside_bar_break_bull",
    "inside_bar_break_bear",
}


def anatomy(bars: Bars) -> dict[str, np.ndarray]:
    """Causal per-bar candle features (bar j uses bars <= j only)."""
    o, h, lo, c = bars.open, bars.high, bars.low, bars.close
    rng = h - lo
    safe = np.where(rng > 0, rng, np.nan)
    a = atr(bars)
    prev_a = np.concatenate(([np.nan], a[:-1]))
    up = np.concatenate(([0], np.sign(np.diff(c))))
    run = np.zeros(len(c))
    for j in range(1, len(c)):
        if up[j] > 0:
            run[j] = run[j - 1] + 1 if run[j - 1] > 0 else 1
        elif up[j] < 0:
            run[j] = run[j - 1] - 1 if run[j - 1] < 0 else -1
    prev_c = np.concatenate(([np.nan], c[:-1]))
    return {
        "body_frac": np.abs(c - o) / safe,
        "upper_wick": (h - np.maximum(o, c)) / safe,
        "lower_wick": (np.minimum(o, c) - lo) / safe,
        "clv": (c - lo) / safe,
        "range_atr": rng / prev_a,
        "body_atr": np.abs(c - o) / prev_a,
        "gap_atr": (o - prev_c) / prev_a,
        "run": run,
        "outside": np.concatenate(([False], (h[1:] > h[:-1]) & (lo[1:] < lo[:-1]))),
        "inside": np.concatenate(([False], (h[1:] <= h[:-1]) & (lo[1:] >= lo[:-1]))),
        "direction": np.sign(c - o),
    }


def _ev(bars: Bars, name: str, j: int, d: int) -> EventRecord:
    return make_event(
        bars,
        name,
        "price_action",
        j,
        j,
        d,
        float(bars.close[j]),
        algorithm=f"candles.{name}" if name not in CLASSIC else f"chart.{name}",
        version=VERSION,
        invalidation="invalid if price closes beyond the candle's extreme against its direction",
    )


def detect(bars: Bars) -> list[EventRecord]:
    f = anatomy(bars)
    out = [_ev(bars, e.name, e.index, e.direction) for e in chart.price_action(bars)]
    with np.errstate(invalid="ignore"):
        for j in range(1, len(bars)):
            ra, ba, clv = f["range_atr"][j], f["body_atr"][j], f["clv"][j]
            if not (np.isfinite(ra) and np.isfinite(clv)):
                continue
            d = int(f["direction"][j])
            if f["outside"][j] and d:
                out.append(_ev(bars, "outside_bar_bull" if d > 0 else "outside_bar_bear", j, d))
            if ba >= 1.2 and clv >= 0.8 and d > 0:
                out.append(_ev(bars, "momentum_bull", j, 1))
            elif ba >= 1.2 and clv <= 0.2 and d < 0:
                out.append(_ev(bars, "momentum_bear", j, -1))
            if ra >= 1 and f["lower_wick"][j] >= 0.6 and clv >= 0.6:
                out.append(_ev(bars, "rejection_bull", j, 1))
            elif ra >= 1 and f["upper_wick"][j] >= 0.6 and clv <= 0.4:
                out.append(_ev(bars, "rejection_bear", j, -1))
            prev_run = f["run"][j - 1]
            if prev_run >= 4 and ra >= 1.5 and clv <= 0.3:
                out.append(_ev(bars, "exhaustion_after_up_run", j, -1))
            elif prev_run <= -4 and ra >= 1.5 and clv >= 0.7:
                out.append(_ev(bars, "exhaustion_after_down_run", j, 1))
            g = f["gap_atr"][j]
            if np.isfinite(g) and g >= 0.3:
                out.append(_ev(bars, "gap_up", j, 1))
            elif np.isfinite(g) and g <= -0.3:
                out.append(_ev(bars, "gap_down", j, -1))
            if f["run"][j] == 3:
                out.append(_ev(bars, "three_up_closes", j, 1))
            elif f["run"][j] == -3:
                out.append(_ev(bars, "three_down_closes", j, -1))
    return sorted(out, key=lambda e: (e.confirm, e.name))


def states(bars: Bars) -> dict[str, np.ndarray]:
    """Binary candle states used to build combinations."""
    f = anatomy(bars)
    with np.errstate(invalid="ignore"):
        s = {
            "large_body": f["body_atr"] >= 1.0,
            "small_body": f["body_frac"] <= 0.2,
            "close_high": f["clv"] >= 0.8,
            "close_low": f["clv"] <= 0.2,
            "long_upper_wick": f["upper_wick"] >= 0.5,
            "long_lower_wick": f["lower_wick"] >= 0.5,
            "range_expanded": f["range_atr"] >= 1.5,
            "range_contracted": f["range_atr"] <= 0.5,
            "run_up3": f["run"] >= 3,
            "run_down3": f["run"] <= -3,
            "outside": f["outside"].astype(bool),
            "inside": f["inside"].astype(bool),
        }
    if bars.step <= 3600:
        lab = sessions.session_labels(bars.t)
        for name in ("asia", "london", "new_york", "overlap_london_new_york"):
            s[f"session_{name}"] = lab == name
    return {k: np.nan_to_num(v.astype(float)).astype(bool) for k, v in s.items()}


def combinations(
    bars: Bars,
    *,
    horizon: int = 10,
    max_size: int = 2,
    min_support: int = 30,
    seed: int = 0,
    split: discovery.Split | None = None,
) -> dict[str, Any]:
    split = split or discovery.chrono_split(len(bars))
    st = states(bars)
    fwd = forward_atr_returns(bars, horizon)
    train = np.zeros(len(bars), dtype=bool)
    train[split.train] = True
    names = sorted(st)
    candidates = []
    considered = 0
    for size in range(1, max_size + 1):
        for combo in itertools.combinations(names, size):
            if (
                any(c.startswith("session_") for c in combo)
                and sum(c.startswith("session_") for c in combo) > 1
            ):
                continue
            mask = np.logical_and.reduce([st[c] for c in combo])
            idx = np.flatnonzero(mask)
            tr = idx[train[idx] & np.isfinite(fwd[idx])]
            if len(tr) < min_support:
                continue
            considered += 1
            sign = 1.0 if np.mean(fwd[tr]) >= 0 else -1.0
            rule = {"all": list(combo)}
            candidates.append(
                discovery.Candidate(
                    discovery._cid("price_action_combo", rule),
                    "price_action_combo",
                    " AND ".join(combo) + f" -> {'up' if sign > 0 else 'down'} over {horizon} bars",
                    rule,
                    idx,
                    np.full(len(idx), sign),
                )
            )
    discovery.evaluate_candidates(
        bars, candidates, horizon=horizon, split=split, seed=seed, n_perm=200
    )
    return {
        "considered": considered,
        "accepted": [c.to_dict() for c in candidates if c.verdict == "accepted"],
        "rejected_count": sum(c.verdict != "accepted" for c in candidates),
        "note": "direction chosen on train; every combination with enough support counts in "
        "the Benjamini-Hochberg correction",
        "split": split.to_dict(),
    }
