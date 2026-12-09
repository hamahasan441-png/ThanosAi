"""Validation of event-style findings and the evidence ladder.

A finding is a set of event bars (known indices) with a direction per event.
Its outcome is the direction-adjusted forward move in ATR units. This module
measures it in-sample, out of sample, walk-forward, under purged k-fold,
against circularly shifted placements, and with a power estimate, then
assigns one evidence level. No single score is treated as proof: every level
comes with the numbers and the rule that produced it.
"""

from __future__ import annotations

from statistics import NormalDist
from typing import Any

import numpy as np

from research.discovery import stats
from research.discovery.bars import Bars
from research.discovery.discovery import Split, _edge, chrono_split
from research.discovery.evidence import forward_atr_returns

VERSION = "9.2"  # 9.2: out-of-sample levels need combined significance and bounded coverage
MAX_COVERAGE = 0.5

LEVELS = (
    "experimental",
    "preliminary",
    "statistically_supported",
    "out_of_sample_validated",
    "walk_forward_validated",
    "robust_under_adversarial_testing",
    "rejected",
    "inconclusive",
    "requires_more_data",
)
POSITIVE_ORDER = {name: i for i, name in enumerate(LEVELS[:6])}
LADDER_RULES = [
    "requires_more_data: fewer than min_n training events",
    "preliminary: nominal p < alpha on train but not after Benjamini-Hochberg",
    "rejected: no effect after correction although the test could detect 0.1 ATR "
    "(minimum detectable effect <= 0.1), or validation reverses the training sign",
    "inconclusive: no effect after correction and the test was underpowered",
    "statistically_supported: q < alpha on train",
    "out_of_sample_validated: also the same sign on validation and on the untouched test split "
    "(>= 10 events each) and their combined one-sided p (Stouffer, training direction) < alpha; "
    "a finding that fires on more than half of all bars describes the baseline and stays at "
    "statistically_supported",
    "walk_forward_validated: also >= 70% of walk-forward windows keep the sign and the "
    "circular-shift control p < alpha",
    "robust_under_adversarial_testing: set only by challenge.challenge after it passes",
]


def at_least(level: str, target: str) -> bool:
    return level in POSITIVE_ORDER and POSITIVE_ORDER[level] >= POSITIVE_ORDER[target]


def _region_p(fwd: np.ndarray, idx: np.ndarray, dirs: np.ndarray, region: slice) -> float:
    mask = (
        (idx >= region.start)
        & (idx < region.stop)
        & np.isfinite(fwd[np.clip(idx, 0, len(fwd) - 1)])
    )
    base = fwd[region]
    base = base[np.isfinite(base)]
    if mask.sum() < 5 or len(base) <= mask.sum():
        return 1.0
    return float(stats.random_subset_p(fwd[idx[mask]], dirs[mask], base))


def walk_forward(
    fwd: np.ndarray, idx: np.ndarray, dirs: np.ndarray, stop: int, windows: int = 5
) -> list[dict[str, Any]]:
    edges = np.linspace(0, stop, windows + 1).astype(int)
    out = []
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        e, n = _edge(fwd, idx, dirs, slice(int(a), int(b)))
        out.append({"start": int(a), "end": int(b), "edge_atr": e, "n": n})
    return out


def purged_kfold(n: int, k: int = 5, embargo: int = 20) -> list[tuple[np.ndarray, slice]]:
    """Contiguous test folds; training rows within ``embargo`` bars of a fold
    on either side are removed so overlapping outcomes cannot leak."""
    edges = np.linspace(0, n, k + 1).astype(int)
    folds = []
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        train = np.ones(n, dtype=bool)
        train[max(0, a - embargo) : min(n, b + embargo)] = False
        folds.append((train, slice(int(a), int(b))))
    return folds


def circular_shift_p(
    fwd: np.ndarray, idx: np.ndarray, dirs: np.ndarray, region: slice, n: int = 300, seed: int = 0
) -> float:
    """Shift every event by the same random offset (wrapping inside the
    region). Clustering of events is kept; their alignment with outcomes is
    broken. p = share of shifts at least as extreme as the real placement."""
    mask = (idx >= region.start) & (idx < region.stop)
    i, d = idx[mask] - region.start, dirs[mask]
    seg = fwd[region]
    ok = np.isfinite(seg)
    if len(i) < 5 or ok.sum() < 50:
        return 1.0
    base = float(np.nanmean(seg))

    def edge(pos: np.ndarray) -> float:
        v = d * seg[pos]
        keep = np.isfinite(v)
        return float(np.mean(v[keep]) - np.mean(d[keep]) * base) if keep.any() else 0.0

    observed = abs(edge(i))
    rng = np.random.default_rng(seed)
    length = len(seg)
    hits = 0
    for _ in range(n):
        off = int(rng.integers(1, length))
        if abs(edge((i + off) % length)) >= observed:
            hits += 1
    return (hits + 1) / (n + 1)


def oos_combined_p(sign: float, *splits: tuple[float, float]) -> float:
    """One-sided p that the holdouts continue the training direction.

    Each split is (difference, two-sided p). Two holdouts agree in sign by
    chance a quarter of the time, so the sign alone is not confirmation:
    the one-sided p-values are combined with Stouffer's method."""
    norm = NormalDist()
    z = []
    for diff, p in splits:
        p = float(p) if np.isfinite(p) else 1.0
        one = p / 2 if np.sign(diff) == sign else 1 - p / 2
        z.append(norm.inv_cdf(1 - min(max(one, 1e-12), 1 - 1e-12)))
    return float(1 - norm.cdf(sum(z) / np.sqrt(len(z))))


def mde(n: int, sd: float, alpha: float = 0.05, power: float = 0.8) -> float:
    """Smallest mean difference the test detects with the given power."""
    if n <= 1 or not np.isfinite(sd):
        return float("inf")
    z_a = stats._norm_ppf(1 - alpha / 2)
    z_b = stats._norm_ppf(power)
    return float((z_a + z_b) * sd / np.sqrt(n))


def validate(
    bars: Bars,
    idx: np.ndarray,
    dirs: np.ndarray | int,
    *,
    horizon: int = 10,
    split: Split | None = None,
    seed: int = 0,
    fwd: np.ndarray | None = None,
) -> dict[str, Any]:
    split = split or chrono_split(len(bars))
    fwd = forward_atr_returns(bars, horizon) if fwd is None else fwd
    idx = np.asarray(idx, dtype=int)
    d = np.asarray(dirs, dtype=float)
    d = np.full(len(idx), float(d)) if d.ndim == 0 else d
    keep = (idx >= 0) & (idx < len(bars))
    idx, d = idx[keep], d[keep]
    out: dict[str, Any] = {
        "horizon": horizon,
        "split": split.to_dict(),
        "events": int(len(idx)),
        "coverage": float(len(np.unique(idx)) / len(bars)) if len(bars) else 0.0,
    }
    for name, region in (
        ("train", split.train),
        ("validation", split.validation),
        ("test", split.test),
    ):
        e, n = _edge(fwd, idx, d, region)
        out[name] = {"edge_atr": e, "n": n, "p": _region_p(fwd, idx, d, region)}
    tm = (idx >= split.train.start) & (idx < split.train.stop)
    vals = d[tm] * fwd[idx[tm]]
    vals = vals[np.isfinite(vals)]
    out["train"]["ci95"] = (
        stats.bootstrap_ci(vals, seed=seed, n_boot=1000) if len(vals) >= 5 else None
    )
    sd = float(np.nanstd(fwd[split.train])) if np.isfinite(fwd[split.train]).any() else float("nan")
    out["train"]["effect_size"] = (
        (out["train"]["edge_atr"] / sd) if sd and np.isfinite(out["train"]["edge_atr"]) else None
    )
    out["train"]["mde_atr"] = mde(out["train"]["n"], sd)
    wf = walk_forward(fwd, idx, d, split.validation.stop)
    sign = np.sign(out["train"]["edge_atr"]) if np.isfinite(out["train"]["edge_atr"]) else 0
    usable = [w for w in wf if w["n"] >= 5 and np.isfinite(w["edge_atr"])]
    out["walk_forward"] = {
        "windows": wf,
        "same_sign_share": float(np.mean([np.sign(w["edge_atr"]) == sign for w in usable]))
        if usable and sign
        else None,
    }
    folds = []
    for train_mask, fold in purged_kfold(split.validation.stop, 5, split.embargo):
        e, n = _edge(fwd, idx, d, fold)
        folds.append({"fold": [fold.start, fold.stop], "edge_atr": e, "n": n})
    out["purged_kfold"] = {
        "folds": folds,
        "note": "rule is fixed, so folds measure stability; selection-adjusted CV is done "
        "by the discovery methods that refit per fold",
    }
    out["circular_shift_p"] = circular_shift_p(fwd, idx, d, split.train, seed=seed)
    return out


def correct(results: list[dict[str, Any]], alpha: float = 0.05) -> None:
    """Benjamini-Hochberg over the training p-values of a batch (in place)."""
    qs = stats.benjamini_hochberg([r["train"]["p"] for r in results]) if results else []
    for r, q in zip(results, qs, strict=True):
        r["train"]["q"] = float(q)
        r["multiple_testing"] = f"Benjamini-Hochberg over {len(results)} findings"


def classify(v: dict[str, Any], alpha: float = 0.05, min_n: int = 30) -> tuple[str, list[str]]:
    tr, va, te = v["train"], v["validation"], v["test"]
    q = tr.get("q", tr["p"])
    edge = tr["edge_atr"]
    if tr["n"] < min_n or not np.isfinite(edge):
        return "requires_more_data", [f"{tr['n']} training events; need {min_n}"]
    if q >= alpha:
        if tr["p"] < alpha:
            return "preliminary", [f"nominal p={tr['p']:.4g} but q={q:.4g} after correction"]
        if tr["mde_atr"] <= 0.1:
            return "rejected", [
                f"no effect (q={q:.3g}) although the test could detect {tr['mde_atr']:.3f} ATR"
            ]
        return "inconclusive", [f"no effect detected; underpowered (MDE {tr['mde_atr']:.3f} ATR)"]
    reasons = [f"train edge {edge:+.3f} ATR, q={q:.3g}"]
    if va["n"] >= 10 and np.isfinite(va["edge_atr"]) and np.sign(va["edge_atr"]) != np.sign(edge):
        return "rejected", reasons + ["validation reverses the sign: in-sample only"]
    if not (va["n"] >= 10 and te["n"] >= 10 and np.isfinite(te["edge_atr"])):
        return "statistically_supported", reasons + ["too few out-of-sample events to validate"]
    if np.sign(te["edge_atr"]) != np.sign(edge):
        return "rejected", reasons + ["test split reverses the sign"]
    reasons.append(f"validation {va['edge_atr']:+.3f}, test {te['edge_atr']:+.3f} ATR")
    p_oos = oos_combined_p(np.sign(edge), (va["edge_atr"], va["p"]), (te["edge_atr"], te["p"]))
    if p_oos >= alpha:
        return "statistically_supported", reasons + [
            f"holdouts keep the sign but their combined one-sided p={p_oos:.3g} is not significant"
        ]
    reasons.append(f"combined one-sided out-of-sample p={p_oos:.3g}")
    coverage = v.get("coverage")
    if coverage is not None and coverage > MAX_COVERAGE:
        return "statistically_supported", reasons + [
            f"fires on {coverage:.0%} of bars: it describes the baseline, not a pattern"
        ]
    share = v["walk_forward"]["same_sign_share"]
    if share is not None and share >= 0.7 and v["circular_shift_p"] < alpha:
        return "walk_forward_validated", reasons + [
            f"walk-forward same-sign share {share:.2f}; "
            f"circular-shift p={v['circular_shift_p']:.3g}"
        ]
    return "out_of_sample_validated", reasons + [
        f"walk-forward share {share}; circular-shift p={v['circular_shift_p']:.3g}"
    ]
