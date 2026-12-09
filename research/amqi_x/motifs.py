"""Market motif mining with a matrix profile.

The matrix profile (STOMP, Zhu et al. 2016) gives, for every window of
``m`` bars, the z-normalised Euclidean distance to its nearest
non-trivial neighbour. Low values are motifs (recurring shapes), high
values are discords (rare shapes, used by ``anomalies``).

Look-ahead rules:

* motifs are *discovered* on the training part of the research region only;
* an occurrence is the window ``[s, s+m-1]`` and is confirmed at its last
  bar ``s+m-1``: its distance to the motif seed uses only those bars;
* forward behaviour is measured after the confirmation bar and graded by
  ``study.evaluate`` (validation, test and the sealed holdout).

DTW (Sakoe-Chiba band) is used only as a descriptive check of how much the
occurrences are warped versions of the seed; matching itself is Euclidean.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from research.amqi_x.study import LIMITATIONS, StudyContext, evaluate
from research.discovery.discovery import chrono_split

VERSION = "12.0"
MAX_WINDOWS = 8000
SCALES = (12, 24, 48)


def _moments(x: np.ndarray, m: int) -> tuple[np.ndarray, np.ndarray]:
    c1 = np.concatenate(([0.0], np.cumsum(x)))
    c2 = np.concatenate(([0.0], np.cumsum(x * x)))
    mu = (c1[m:] - c1[:-m]) / m
    var = np.maximum((c2[m:] - c2[:-m]) / m - mu**2, 0.0)
    return mu, np.sqrt(var)


def _dist(qt: np.ndarray, m: int, mu_i: float, sd_i: float, mu: np.ndarray, sd: np.ndarray):
    denom = m * sd_i * sd
    with np.errstate(invalid="ignore", divide="ignore"):
        corr = (qt - m * mu_i * mu) / denom
    corr = np.clip(np.where(denom > 0, corr, 0.0), -1.0, 1.0)
    return np.sqrt(np.maximum(2 * m * (1 - corr), 0.0))


def distance_profile(query: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Distance from one z-normalised query to every window of ``x`` (MASS)."""
    m = len(query)
    n = len(x) - m + 1
    if n < 1:
        return np.array([])
    mu, sd = _moments(x, m)
    qt = np.correlate(x, query, mode="valid")
    q_mu, q_sd = float(query.mean()), float(query.std())
    return _dist(qt, m, q_mu, q_sd, mu, sd)


def matrix_profile(x: np.ndarray, m: int) -> tuple[np.ndarray, np.ndarray]:
    """STOMP. Returns the profile and the index of each nearest neighbour."""
    x = np.asarray(x, dtype=float)
    n = len(x) - m + 1
    if n < 2 * m:
        raise ValueError("series too short for this window")
    if n > MAX_WINDOWS:
        raise ValueError(f"{n} windows exceeds the {MAX_WINDOWS} limit")
    mu, sd = _moments(x, m)
    excl = max(1, m // 2)
    first = np.correlate(x, x[:m], mode="valid")  # QT of window 0 against all
    qt = first.copy()
    profile = np.full(n, np.inf)
    index = np.zeros(n, dtype=int)
    for i in range(n):
        if i > 0:
            qt[1:] = qt[:-1] - x[i - 1] * x[: n - 1] + x[i + m - 1] * x[m : m + n - 1]
            qt[0] = first[i]
        d = _dist(qt, m, mu[i], sd[i], mu, sd)
        d[max(0, i - excl) : i + excl + 1] = np.inf
        j = int(np.argmin(d))
        profile[i], index[i] = d[j], j
    return profile, index


def dtw(a: np.ndarray, b: np.ndarray, band: float = 0.1) -> float:
    n, m = len(a), len(b)
    w = max(1, int(band * max(n, m)), abs(n - m))
    cost = np.full((n + 1, m + 1), np.inf)
    cost[0, 0] = 0.0
    for i in range(1, n + 1):
        lo, hi = max(1, i - w), min(m, i + w)
        for j in range(lo, hi + 1):
            c = (a[i - 1] - b[j - 1]) ** 2
            cost[i, j] = c + min(cost[i - 1, j], cost[i, j - 1], cost[i - 1, j - 1])
    return float(np.sqrt(cost[n, m]))


def _znorm(w: np.ndarray) -> np.ndarray:
    sd = w.std()
    return (w - w.mean()) / sd if sd > 0 else w - w.mean()


def _paa(w: np.ndarray, segments: int = 8) -> list[float]:
    return [float(s.mean()) for s in np.array_split(_znorm(w), segments)]


def _occurrences(dp: np.ndarray, radius: float, m: int) -> np.ndarray:
    """Greedy non-overlapping windows within ``radius``, nearest first."""
    cand = np.where(dp <= radius)[0]
    cand = cand[np.argsort(dp[cand])]
    taken = np.zeros(len(dp) + m, dtype=bool)
    out = []
    for s in cand:
        if not taken[s : s + m].any():
            out.append(int(s))
            taken[s : s + m] = True
    return np.array(sorted(out), dtype=int)


def discover(
    ctx: StudyContext,
    *,
    scales: tuple[int, ...] = SCALES,
    top: int = 4,
    radius_factor: float = 2.0,
) -> list[dict[str, Any]]:
    """Motif candidates per scale, each graded on forward behaviour."""
    x_all = np.log(ctx.bars.close)
    split = chrono_split(len(ctx.research))
    train = x_all[: split.train.stop]
    cands: list[dict[str, Any]] = []
    shapes: dict[str, dict[str, Any]] = {}
    for m in scales:
        if len(train) - m + 1 < 4 * m:
            continue
        # Long series: the profile covers the most recent MAX_WINDOWS training
        # windows; earlier windows stay unmatched (inf) rather than failing.
        off = max(0, len(train) - (MAX_WINDOWS + m - 1))
        mp_w, nn_w = matrix_profile(train[off:], m)
        mp = np.full(len(train) - m + 1, np.inf)
        nn = np.zeros(len(mp), dtype=int)
        mp[off:] = mp_w
        nn[off:] = nn_w + off
        used = np.zeros(len(mp), dtype=bool)
        order = np.argsort(mp)
        found = 0
        for s in order:
            if found >= top or not np.isfinite(mp[s]):
                break
            j = int(nn[s])
            if used[max(0, s - m) : s + m].any() or used[max(0, j - m) : j + m].any():
                continue
            used[max(0, s - m) : s + m] = True
            used[max(0, j - m) : j + m] = True
            seed = _znorm(train[s : s + m])
            dp = distance_profile(seed, x_all)
            # Radius: the tighter of a fixed similarity ceiling and the seed's own
            # 3rd-percentile distance on the training split, but never tighter
            # than twice the seed's nearest-neighbour distance.
            train_dp = dp[: max(1, split.train.stop - m + 1)]
            radius = float(
                max(
                    radius_factor * mp[s],
                    min(np.quantile(train_dp, 0.03), 0.6 * np.sqrt(2 * m)),
                )
            )
            occ = _occurrences(dp, radius, m)
            confirm = occ + m - 1
            confirm = confirm[confirm < len(ctx.bars) - 1]
            key = f"motif:{ctx.label}:m{m}:s{s}:r{radius:.4f}"
            train_occ = occ[occ + m - 1 < split.train.stop]
            warp = [
                dtw(seed, _znorm(x_all[o : o + m])) / np.sqrt(m) for o in train_occ[:30] if o != s
            ]
            shapes[key] = {
                "window": m,
                "seed_start": int(ctx.bars.t[s]),
                "seed_end": int(ctx.bars.t[s + m - 1]),
                "neighbour_start": int(ctx.bars.t[j]),
                "pair_distance": float(mp[s]),
                "profile_from": int(ctx.bars.t[off]),
                "radius": radius,
                "shape_paa8": _paa(train[s : s + m]),
                "seed": [round(float(v), 6) for v in seed],
                "occurrences": int(len(confirm)),
                "occurrences_in_training": int(len(train_occ)),
                "dtw_median_per_bar": float(np.median(warp)) if warp else None,
                "first_confirmation": int(ctx.bars.t[confirm[0]]) if len(confirm) else None,
            }
            cands.append({"key": key, "idx": confirm, "dirs": None, "window": m})
            found += 1
    if not cands:
        return []
    graded = evaluate(ctx, cands, family="motif")
    vol = {g["key"]: g for g in evaluate(ctx, cands, family="motif", magnitude=True)}
    out = []
    for g in graded:
        sh = shapes[g["key"]]
        mg = vol[g["key"]]
        out.append(
            {
                **ctx.head(),
                "kind": "motif",
                "key": g["key"],
                "title": f"{ctx.instrument} {ctx.timeframe} {sh['window']}-bar motif "
                f"({sh['occurrences']} occurrences)",
                "algorithm": "matrix profile (STOMP), z-normalised Euclidean",
                "algorithm_version": VERSION,
                "shape": sh,
                "_idx": next(c["idx"] for c in cands if c["key"] == g["key"]),
                "similarity": {"pair_distance": sh["pair_distance"], "radius": sh["radius"]},
                "forward": {
                    "direction": g["direction"],
                    "grade": g["grade"],
                    "reasons": g["reasons"],
                    "confidence": g["confidence"],
                    "holdout": g["holdout"],
                },
                "forward_magnitude": {
                    "grade": mg["grade"],
                    "reasons": mg["reasons"],
                    "confidence": mg["confidence"],
                },
                "grade": g["grade"],
                "confidence": g["confidence"],
                "feasibility": g["feasibility"],
                "limitations": LIMITATIONS
                + [
                    "the motif shape was chosen on the training split; occurrences are matched "
                    "with a fixed radius and confirmed at the window's last bar",
                    "direction and magnitude are separate outcomes; neither implies the other",
                ],
            }
        )
    return out


def replicate(ctx: StudyContext, shape: dict[str, Any]) -> np.ndarray:
    """Confirmation bars of a stored motif's occurrences on another dataset
    (same z-normalised seed and radius; nothing is re-selected)."""
    seed = np.asarray(shape["seed"], dtype=float)
    m = len(seed)
    x = np.log(ctx.bars.close)
    if len(x) < 2 * m:
        return np.array([], dtype=int)
    occ = _occurrences(distance_profile(seed, x), float(shape["radius"]), m)
    confirm = occ + m - 1
    return confirm[confirm < len(ctx.bars) - 1]
