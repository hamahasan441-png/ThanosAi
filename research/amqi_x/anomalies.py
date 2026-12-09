"""Market anomaly and novelty discovery.

Per-bar features use only past data (rolling medians and MADs of earlier
bars). Four independent detectors vote:

* an isolation forest (numpy implementation, fitted on the training split);
* robust z-scores (median / MAD) of single features;
* k-nearest-neighbour density (distance to the 10th neighbour in a training
  sample);
* information content: the surprisal of each bar's return state given the
  previous state, from training transition counts.

Structural changes come from the Phase 09 volatility CUSUM, confirmed by a
two-sample KS test before/after. Discords (the most isolated shapes in the
matrix profile) come from ``motifs``.

Classification is rule-based and written down in ``CLASSES``. An anomaly is
never an opportunity by itself: ``potential_research_opportunity`` only
means a recurring anomaly type whose forward behaviour differs from the
baseline enough to deserve a hypothesis test.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np

from research.amqi_x import motifs
from research.amqi_x.study import LIMITATIONS, StudyContext, evaluate
from research.discovery.bars import Bars, timeframe_seconds
from research.discovery.discovery import chrono_split
from research.intelligence import regimes

VERSION = "12.0"
CLASSES = {
    "data_error": "the bar breaks OHLC consistency, has a non-positive or non-finite price, "
    "repeats a timestamp, or follows an unexplained gap of more than 5 bars",
    "market_event": "an extreme move (robust z >= 8 on the absolute return) with a volume "
    "spike (volume robust z >= 3) or, without volume, a range above 6 ATR; the cause is "
    "unknown because no news or calendar data exists here",
    "structural_change": "a CUSUM volatility alarm whose 200 bars before and after differ "
    "(KS p < 0.01)",
    "statistical_anomaly": "flagged by at least two detectors but none of the rules above",
    "potential_research_opportunity": "an anomaly type that recurs at least 30 times and whose "
    "forward behaviour already reached 'preliminary' or better on the training split",
    "unknown": "flagged by one detector only",
}


def _robust_z(x: np.ndarray, lookback: int = 500, min_hist: int = 100) -> np.ndarray:
    out = np.full(len(x), np.nan)
    med = mad = np.nan
    for i in range(min_hist, len(x)):
        if i % 25 == 0 or not np.isfinite(mad):
            past = x[max(0, i - lookback) : i]
            past = past[np.isfinite(past)]
            if len(past) >= min_hist // 2:
                med = float(np.median(past))
                mad = float(np.median(np.abs(past - med)) * 1.4826)
        if np.isfinite(mad) and mad > 0 and np.isfinite(x[i]):
            out[i] = (x[i] - med) / mad
    return out


def features(bars: Bars) -> dict[str, np.ndarray]:
    c = bars.close
    r = np.diff(np.log(c), prepend=np.nan)
    rng = bars.high - bars.low
    gap = np.abs(bars.open - np.concatenate(([np.nan], c[:-1])))
    f = {
        "abs_ret_z": _robust_z(np.abs(r)),
        "ret_z": _robust_z(r),
        "range_z": _robust_z(rng / c),
        "gap_z": _robust_z(gap / c),
    }
    if np.isfinite(bars.volume).all() and bars.volume.sum() > 0:
        f["volume_z"] = _robust_z(np.log1p(bars.volume))
    return f


# ----------------------------------------------------------- isolation forest
def _c(n: float) -> float:
    if n <= 1:
        return 0.0
    return 2 * (np.log(n - 1) + 0.5772156649) - 2 * (n - 1) / n


class IsolationForest:
    """Liu, Ting and Zhou (2008). Deterministic given the seed."""

    def __init__(self, trees: int = 100, sample: int = 256, seed: int = 0) -> None:
        self.trees, self.sample, self.seed = trees, sample, seed
        self.forest: list[Any] = []

    def fit(self, x: np.ndarray) -> IsolationForest:
        rng = np.random.default_rng(self.seed)
        size = min(self.sample, len(x))
        limit = int(np.ceil(np.log2(max(size, 2))))
        self.psi = size
        self.forest = [
            self._grow(x[rng.choice(len(x), size, replace=False)], 0, limit, rng)
            for _ in range(self.trees)
        ]
        return self

    def _grow(self, x: np.ndarray, depth: int, limit: int, rng: np.random.Generator) -> Any:
        if depth >= limit or len(x) <= 1:
            return ("leaf", len(x))
        col = int(rng.integers(x.shape[1]))
        lo, hi = x[:, col].min(), x[:, col].max()
        if lo == hi:
            return ("leaf", len(x))
        cut = float(rng.uniform(lo, hi))
        left = x[:, col] < cut
        return (
            "node",
            col,
            cut,
            self._grow(x[left], depth + 1, limit, rng),
            self._grow(x[~left], depth + 1, limit, rng),
        )

    def _path(self, row: np.ndarray, node: Any, depth: int) -> float:
        while node[0] == "node":
            node = node[3] if row[node[1]] < node[2] else node[4]
            depth += 1
        return depth + _c(node[1])

    def score(self, x: np.ndarray) -> np.ndarray:
        h = np.array([[self._path(row, t, 0) for t in self.forest] for row in x]).mean(axis=1)
        return 2 ** (-h / _c(self.psi))


def _knn_distance(sample: np.ndarray, x: np.ndarray, k: int = 10) -> np.ndarray:
    out = np.empty(len(x))
    for a in range(0, len(x), 512):
        d = np.sqrt(((x[a : a + 512, None, :] - sample[None, :, :]) ** 2).sum(axis=2))
        out[a : a + 512] = np.sort(d, axis=1)[:, min(k, d.shape[1] - 1)]
    return out


def _surprisal(r: np.ndarray, train_stop: int, bins: int = 5) -> np.ndarray:
    ok = np.isfinite(r)
    edges = np.nanquantile(r[:train_stop], np.linspace(0, 1, bins + 1)[1:-1])
    state = np.where(ok, np.searchsorted(edges, np.nan_to_num(r)), -1)
    counts = np.ones((bins, bins))  # Laplace smoothing
    for a, b in zip(state[: train_stop - 1], state[1:train_stop], strict=True):
        if a >= 0 and b >= 0:
            counts[a, b] += 1
    probs = counts / counts.sum(axis=1, keepdims=True)
    out = np.full(len(r), np.nan)
    for i in range(1, len(r)):
        if state[i] >= 0 and state[i - 1] >= 0:
            out[i] = -np.log2(probs[state[i - 1], state[i]])
    return out


def _data_errors(bars: Bars) -> dict[int, str]:
    errs: dict[int, str] = {}
    o, h, lo, c = bars.open, bars.high, bars.low, bars.close
    bad = ~np.isfinite(o) | ~np.isfinite(h) | ~np.isfinite(lo) | ~np.isfinite(c)
    bad |= (o <= 0) | (h <= 0) | (lo <= 0) | (c <= 0)
    for i in np.flatnonzero(bad):
        errs[int(i)] = "non-finite or non-positive price"
    for i in np.flatnonzero((h < np.maximum(o, c)) | (lo > np.minimum(o, c))):
        errs.setdefault(int(i), "OHLC inconsistent")
    dt = np.diff(bars.t)
    step = timeframe_seconds(bars.timeframe)
    for i in np.flatnonzero(dt <= 0):
        errs.setdefault(int(i + 1), "repeated or non-monotonic timestamp")
    weekend_ok = bars.meta.get("session") != "crypto_24x7"
    for i in np.flatnonzero(dt > 5 * step):
        wd = int(((bars.t[i] // 86400) + 4) % 7)  # 0 = Monday
        if weekend_ok and wd in (4, 5, 6) and dt[i] <= 3 * 86400:
            continue  # FX weekend
        errs.setdefault(int(i + 1), f"gap of {int(dt[i] // step)} bars")
    return errs


def discover(ctx: StudyContext, *, contamination: float = 0.005) -> dict[str, Any]:
    bars = ctx.research
    split = chrono_split(len(bars))
    feats = features(bars)
    # A feature with no spread (for example gaps on a 24x7 feed) has no MAD.
    names = sorted(k for k, v in feats.items() if np.isfinite(v[: split.train.stop]).mean() > 0.5)
    x = np.column_stack([feats[k] for k in names])
    ok = np.isfinite(x).all(axis=1)
    rows = np.flatnonzero(ok)
    train_rows = rows[rows < split.train.stop]
    if len(train_rows) < 300:
        return {**ctx.head(), "kind": "anomaly", "available": False, "reason": "too few rows"}
    forest = IsolationForest(seed=ctx.seed).fit(x[train_rows])
    iso = np.full(len(bars), np.nan)
    iso[rows] = forest.score(x[rows])
    iso_cut = float(np.quantile(iso[train_rows], 1 - contamination))
    rng = np.random.default_rng(ctx.seed)
    sample = x[rng.choice(train_rows, size=min(1000, len(train_rows)), replace=False)]
    knn = np.full(len(bars), np.nan)
    knn[rows] = _knn_distance(sample, x[rows])
    knn_cut = float(np.quantile(knn[train_rows], 1 - contamination))
    r = np.diff(np.log(bars.close), prepend=np.nan)
    surprise = _surprisal(r, split.train.stop)
    sur_cut = float(np.nanquantile(surprise[: split.train.stop], 1 - contamination))
    votes = Counter()
    by_detector: dict[str, list[int]] = {
        "isolation_forest": [],
        "robust_z": [],
        "knn": [],
        "surprisal": [],
    }
    for i in rows:
        if iso[i] >= iso_cut:
            by_detector["isolation_forest"].append(int(i))
        if np.nanmax(np.abs(x[i])) >= 6:
            by_detector["robust_z"].append(int(i))
        if knn[i] >= knn_cut:
            by_detector["knn"].append(int(i))
        if np.isfinite(surprise[i]) and surprise[i] >= sur_cut:
            by_detector["surprisal"].append(int(i))
    for lst in by_detector.values():
        votes.update(lst)
    errors = _data_errors(bars)
    abs_z = feats["abs_ret_z"]
    vol_z = feats.get("volume_z")
    from research.discovery.features import atr

    a = atr(bars)
    items: list[dict[str, Any]] = []
    for i in sorted(set(votes) | set(errors)):
        if i in errors:
            cls, why = "data_error", errors[i]
        elif (
            np.isfinite(abs_z[i])
            and abs_z[i] >= 8
            and (
                (vol_z is not None and np.isfinite(vol_z[i]) and vol_z[i] >= 3)
                or (
                    vol_z is None
                    and np.isfinite(a[i - 1])
                    and (bars.high[i] - bars.low[i]) > 6 * a[i - 1]
                )
            )
        ):
            cls, why = "market_event", f"abs return robust z {abs_z[i]:.1f}"
        elif votes[i] >= 2:
            cls, why = "statistical_anomaly", f"{votes[i]} detectors"
        else:
            cls, why = "unknown", "one detector"
        items.append(
            {
                "index": int(i),
                "time": int(bars.t[i]),
                "class": cls,
                "reason": why,
                "votes": int(votes.get(i, 0)),
                "detectors": [k for k, v in by_detector.items() if i in v],
                "isolation_score": None if not np.isfinite(iso[i]) else float(iso[i]),
            }
        )
    # Structural changes: CUSUM alarm (known at its bar), KS before vs after.
    changes = []
    for alarm in regimes.cusum_volatility(r):
        i = alarm["index"]
        if i - 200 < 0 or i + 200 > len(bars):
            continue
        _, p = regimes.ks_2samp(np.abs(r[i - 200 : i]), np.abs(r[i : i + 200]))
        if p < 0.01:
            changes.append(
                {
                    "index": int(i),
                    "time": int(bars.t[i]),
                    "class": "structural_change",
                    "direction": alarm["direction"],
                    "ks_p": p,
                    "note": "the 'after' window is retrospective; the alarm itself is known "
                    "at its bar",
                }
            )
    # Discords: the most isolated 24-bar shapes in the training split.
    discords = []
    train_close = np.log(bars.close[: split.train.stop])
    if len(train_close) > 24 * 8:
        off = max(0, len(train_close) - (motifs.MAX_WINDOWS + 23))
        mp, _ = motifs.matrix_profile(train_close[off:], 24)
        for s in np.argsort(mp)[::-1][:3]:
            discords.append({"start": int(bars.t[s + off]), "distance": float(mp[s]), "window": 24})
    # Recurring statistical anomalies: is their forward behaviour different?
    opportunity = None
    stat_idx = np.array([it["index"] for it in items if it["class"] == "statistical_anomaly"])
    if len(stat_idx) >= 30:
        g = evaluate(
            ctx,
            [{"key": f"anomaly:{ctx.label}:statistical", "idx": stat_idx, "dirs": None}],
            family="anomaly",
            magnitude=True,
        )[0]
        opportunity = {"grade": g["grade"], "reasons": g["reasons"], "confidence": g["confidence"]}
        if g["grade"] not in ("rejected", "inconclusive", "requires_more_data", "experimental"):
            for it in items:
                if it["class"] == "statistical_anomaly":
                    it["class"] = "potential_research_opportunity"
    counts = Counter(it["class"] for it in items) + Counter(c["class"] for c in changes)
    return {
        **ctx.head(),
        "kind": "anomaly",
        "available": True,
        "algorithm_version": VERSION,
        "classes": CLASSES,
        "counts": dict(counts),
        "contamination": contamination,
        "thresholds": {"isolation": iso_cut, "knn": knn_cut, "surprisal": sur_cut, "robust_z": 6},
        "detector_counts": {k: len(v) for k, v in by_detector.items()},
        "items": items[:500],
        "structural_changes": changes,
        "discords": discords,
        "recurring_statistical_anomalies": opportunity,
        "limitations": LIMITATIONS
        + [
            "anomaly does not mean opportunity",
            "thresholds are set on the training split at the stated contamination",
            "no news, calendar or order book data: 'market_event' names a large observed move, "
            "not its cause",
        ],
    }
