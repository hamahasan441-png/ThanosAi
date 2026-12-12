"""Cross-source checks of one instrument's prices (M27).

Two stored datasets of the same instrument from different providers are
compared bar by bar on their common timeframe, and each may be compared
with the ECB reference rate of the days it covers. Nothing is blended:
no bar of one source fills, corrects or replaces a bar of another. The
report says where the sources agree, where they differ, and by how much,
with the thresholds of its verdict stated.

Sources measure different prices. Dukascopy candles are BID quotes; Kraken
and Binance are last trades on one venue. A difference of about half a
spread is therefore expected and is not an error in either source.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any

import numpy as np

from research.discovery.bars import Bars, resample, timeframe_seconds
from research.quant import reference

MIN_OVERLAP = 30
AGREE_MEDIAN_BP = 5.0
AGREE_RETURN_CORR = 0.8
ECB_MEDIAN_BP = 15.0
ECB_IN_RANGE_SHARE = 0.6
ECB_RANGE_TOLERANCE_BP = 5.0
MAX_SOURCES = 4


class CrossCheckError(ValueError):
    pass


def _pip(symbol: str) -> float:
    # The conventional pip: 0.01 for yen pairs, 0.0001 for other FX pairs.
    return 0.01 if symbol.upper().endswith("JPY") else 0.0001


def common_timeframe(series: list[Bars]) -> str:
    return max((b.timeframe for b in series), key=timeframe_seconds)


def _to(b: Bars, timeframe: str) -> Bars:
    return b if b.timeframe == timeframe else resample(b, timeframe)


def _stats(x: np.ndarray, t: np.ndarray) -> dict[str, Any]:
    i = int(np.argmax(x))
    return {
        "median": round(float(np.median(x)), 4),
        "p95": round(float(np.percentile(x, 95)), 4),
        "max": round(float(x[i]), 4),
        "max_at": int(t[i]),
    }


def _returns(b: Bars, t: np.ndarray, step: int) -> tuple[np.ndarray, np.ndarray]:
    """Log returns ending at each common bar whose previous bar is also common."""
    idx = {int(v): k for k, v in enumerate(b.t)}
    have = set(int(v) for v in t)
    ends = [int(v) for v in t if int(v) - step in have]
    r = np.array([np.log(b.close[idx[e]] / b.close[idx[e - step]]) for e in ends])
    return np.array(ends, dtype=np.int64), r


def compare_pair(a: Bars, b: Bars, label_a: str, label_b: str) -> dict[str, Any]:
    step = int(a.step)
    lo = max(int(a.t[0]), int(b.t[0]))
    hi = min(int(a.t[-1]), int(b.t[-1]))
    window = [lo, hi + step] if lo <= hi else None
    out: dict[str, Any] = {"a": label_a, "b": label_b, "window": window}
    if lo > hi:
        return {**out, "overlap_bars": 0, "verdict": "insufficient_overlap",
                "reason": "the two sources do not cover a common period"}
    in_a = a.t[(a.t >= lo) & (a.t <= hi)]
    in_b = b.t[(b.t >= lo) & (b.t <= hi)]
    common = np.intersect1d(in_a, in_b)
    out.update({
        "overlap_bars": int(len(common)),
        "only_in_a": int(len(in_a) - len(common)),
        "only_in_b": int(len(in_b) - len(common)),
    })
    if len(common) < MIN_OVERLAP:
        return {**out, "verdict": "insufficient_overlap",
                "reason": f"fewer than {MIN_OVERLAP} bars present in both sources"}
    ca = a.close[np.searchsorted(a.t, common)]
    cb = b.close[np.searchsorted(b.t, common)]
    diff = np.abs(ca - cb)
    bp = diff / ((ca + cb) / 2.0) * 1e4
    pip = _pip(a.instrument)
    mean_signed_bp = float(np.mean((ca - cb) / ((ca + cb) / 2.0) * 1e4))
    ra_t, ra = _returns(a, common, step)
    rb_t, rb = _returns(b, common, step)
    corr = None
    if len(ra) >= MIN_OVERLAP and np.std(ra) > 0 and np.std(rb) > 0:
        corr = round(float(np.corrcoef(ra, rb)[0, 1]), 4)
    median_bp = float(np.median(bp))
    agree = median_bp <= AGREE_MEDIAN_BP and corr is not None and corr >= AGREE_RETURN_CORR
    reasons = []
    if median_bp > AGREE_MEDIAN_BP:
        reasons.append(f"median |close difference| {median_bp:.2f} bp > {AGREE_MEDIAN_BP} bp")
    if corr is None:
        reasons.append(f"fewer than {MIN_OVERLAP} consecutive common bars for returns")
    elif corr < AGREE_RETURN_CORR:
        reasons.append(f"return correlation {corr} < {AGREE_RETURN_CORR}")
    return {
        **out,
        "close_diff_bp": _stats(bp, common),
        "close_diff_pips": {k: (round(v / pip, 3) if k in ("median", "p95", "max") else v)
                            for k, v in _stats(diff, common).items()},
        "mean_signed_diff_bp": round(mean_signed_bp, 4),
        "return_pairs": int(len(ra)),
        "return_correlation": corr,
        "verdict": "agree" if agree else "disagree",
        "reasons": reasons,
    }


def compare_ecb(b: Bars, label: str, rates: dict[str, float]) -> dict[str, Any]:
    """Each fixing against the bar of ``b`` that contains its time."""
    step = int(b.step)
    rows = []
    for day, rate in sorted(rates.items()):
        ft = reference.fixing_time(day)
        k = int(np.searchsorted(b.t, ft, side="right")) - 1
        if k < 0 or not b.t[k] <= ft < b.t[k] + step:
            continue
        tol = rate * ECB_RANGE_TOLERANCE_BP / 1e4
        rows.append({
            "day": day,
            "fixing": rate,
            "bar_t": int(b.t[k]),
            "close": float(b.close[k]),
            "diff_bp": round(abs(float(b.close[k]) - rate) / rate * 1e4, 3),
            "in_range": bool(b.low[k] - tol <= rate <= b.high[k] + tol),
        })
    out: dict[str, Any] = {"source": label, "fixings_compared": len(rows)}
    if not rows:
        return {**out, "verdict": "insufficient_overlap",
                "reason": "no stored bar contains a fixing time"}
    bp = np.array([r["diff_bp"] for r in rows])
    share = sum(r["in_range"] for r in rows) / len(rows)
    ok = float(np.median(bp)) <= ECB_MEDIAN_BP and share >= ECB_IN_RANGE_SHARE
    return {
        **out,
        "median_diff_bp": round(float(np.median(bp)), 3),
        "max_diff_bp": round(float(bp.max()), 3),
        "in_bar_range_share": round(share, 4),
        "verdict": "consistent" if ok else "inconsistent",
        "days": rows[-10:],
    }


def check(
    instrument: str,
    series: list[tuple[str, Bars]],
    ecb: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare 2..4 labelled series of ``instrument`` and, optionally, ECB rates."""
    if not 1 <= len(series) <= MAX_SOURCES:
        raise CrossCheckError(f"a cross-check takes 1..{MAX_SOURCES} datasets")
    if len(series) == 1 and ecb is None:
        raise CrossCheckError("one dataset needs the ECB reference to compare against")
    for label, b in series:
        if b.instrument.upper() != instrument.upper():
            raise CrossCheckError(f"{label} is {b.instrument}, not {instrument}")
        if len(b) < 2:
            raise CrossCheckError(f"{label} has fewer than two bars")
    tf = common_timeframe([b for _, b in series])
    conv = [(label, _to(b, tf)) for label, b in series]
    pairs = [compare_pair(a, b, la, lb) for (la, a), (lb, b) in combinations(conv, 2)]
    out: dict[str, Any] = {
        "instrument": instrument.upper(),
        "timeframe": tf,
        "sources": [{"label": label, "source": b.source, "timeframe": b.timeframe,
                     "bars": len(b), "first": int(b.t[0]), "last": int(b.t[-1])}
                    for label, b in series],
        "pairs": pairs,
        "thresholds": {
            "min_overlap_bars": MIN_OVERLAP,
            "agree_median_close_diff_bp": AGREE_MEDIAN_BP,
            "agree_return_correlation": AGREE_RETURN_CORR,
            "ecb_median_diff_bp": ECB_MEDIAN_BP,
            "ecb_in_bar_range_share": ECB_IN_RANGE_SHARE,
            "ecb_range_tolerance_bp": ECB_RANGE_TOLERANCE_BP,
        },
        "notes": [
            "no source is blended with, filled from or corrected by another",
            "BID quotes (Dukascopy) and last trades (Kraken, Binance) differ by about half a "
            "spread by construction",
        ],
    }
    if ecb is not None:
        out["ecb"] = {
            "method": ecb["method"],
            "fixing": ecb["fixing"],
            "by_source": [compare_ecb(b, label, ecb["rates"]) for label, b in conv],
        }
    return out
