"""Market Genome: a versioned, reproducible feature description of market
behaviour, plus genome-based regimes.

A genome is computed for the whole dataset and for consecutive windows. The
window genomes are standardised, reduced with PCA (SVD) and clustered with
k-means; clusters are *genome regimes*. They are compared with the Phase 09
regime engines (rule states, forward-filtered HMM, volatility CUSUM), which
are reused, not rebuilt.

A regime is a description of a past window. Its stability is measured
(persistence and agreement across k-means seeds), and regime-specific
forward behaviour is reported with an F test, but no regime is assumed to
be permanent or to transfer to another market.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from research.amqi_x.knowledge import digest
from research.amqi_x.study import StudyContext
from research.discovery.bars import Bars
from research.discovery.features import atr, efficiency_ratio
from research.intelligence import regimes
from research.intelligence.profiles import _anova

VERSION = "12.0"
FEATURES = (
    "ret_mean",
    "ret_sd",
    "ret_skew",
    "ret_kurt",
    "acf1",
    "abs_acf1",
    "trend_er",
    "range_atr_mean",
    "range_to_close",
    "up_share",
    "volume_cv",
    "volume_abs_ret_corr",
    "spread_to_close",
    "asia_share",
    "london_share",
    "newyork_share",
)


def _acf1(x: np.ndarray) -> float:
    x = x[np.isfinite(x)]
    if len(x) < 10 or x.std() == 0:
        return float("nan")
    return float(np.corrcoef(x[:-1], x[1:])[0, 1])


def vector(bars: Bars) -> dict[str, float | None]:
    """The genome of one stretch of bars. Missing inputs give None, never 0."""
    c = bars.close
    r = np.diff(np.log(c))
    out: dict[str, float | None] = {k: None for k in FEATURES}
    if len(r) < 30:
        return out
    sd = float(r.std())
    out["ret_mean"] = float(r.mean())
    out["ret_sd"] = sd
    if sd > 0:
        z = (r - r.mean()) / sd
        out["ret_skew"] = float((z**3).mean())
        out["ret_kurt"] = float((z**4).mean())
    out["acf1"] = _acf1(r)
    out["abs_acf1"] = _acf1(np.abs(r))
    er = efficiency_ratio(c, 20)
    out["trend_er"] = float(np.nanmean(er)) if np.isfinite(er).any() else None
    a = atr(bars)
    with np.errstate(invalid="ignore", divide="ignore"):
        ra = (bars.high - bars.low) / a
    out["range_atr_mean"] = float(np.nanmean(ra)) if np.isfinite(ra).any() else None
    out["range_to_close"] = float(np.mean((bars.high - bars.low) / c))
    out["up_share"] = float(np.mean(r > 0))
    v = bars.volume
    if np.isfinite(v).all() and v.sum() > 0 and v.mean() > 0:
        out["volume_cv"] = float(v.std() / v.mean())
        if v[1:].std() > 0:
            out["volume_abs_ret_corr"] = float(np.corrcoef(v[1:], np.abs(r))[0, 1])
    if bars.spread is not None and np.isfinite(bars.spread).any():
        out["spread_to_close"] = float(np.nanmedian(bars.spread / c))
    hours = (bars.t[1:] // 3600) % 24
    total = np.abs(r).sum()
    if total > 0:
        for name, lo, hi in (
            ("asia_share", 0, 8),
            ("london_share", 8, 13),
            ("newyork_share", 13, 21),
        ):
            out[name] = float(np.abs(r[(hours >= lo) & (hours < hi)]).sum() / total)
    return {k: (None if v is None or not np.isfinite(v) else float(v)) for k, v in out.items()}


def _matrix(rows: list[dict[str, float | None]]) -> tuple[np.ndarray, list[str]]:
    cols = [k for k in FEATURES if all(r[k] is not None for r in rows)]
    return np.array([[float(r[k]) for k in cols] for r in rows]), cols  # type: ignore[arg-type]


def kmeans(x: np.ndarray, k: int, seed: int = 0, iters: int = 100) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    # k-means++ initialisation.
    centers = [x[int(rng.integers(len(x)))]]
    for _ in range(1, k):
        d = np.min([((x - c) ** 2).sum(axis=1) for c in centers], axis=0)
        p = d / d.sum() if d.sum() > 0 else None
        centers.append(x[int(rng.choice(len(x), p=p))])
    cen = np.array(centers)
    labels = np.zeros(len(x), dtype=int)
    for _ in range(iters):
        d = ((x[:, None, :] - cen[None, :, :]) ** 2).sum(axis=2)
        new = d.argmin(axis=1)
        if np.array_equal(new, labels) and _ > 0:
            break
        labels = new
        for j in range(k):
            if (labels == j).any():
                cen[j] = x[labels == j].mean(axis=0)
    return labels, cen


def _agreement(a: np.ndarray, b: np.ndarray) -> float:
    """Pairwise co-assignment agreement (Rand index) of two labelings."""
    same_a = a[:, None] == a[None, :]
    same_b = b[:, None] == b[None, :]
    iu = np.triu_indices(len(a), 1)
    return float(np.mean(same_a[iu] == same_b[iu])) if len(iu[0]) else 1.0


def build(ctx: StudyContext, *, window: int = 250, k: int = 3) -> dict[str, Any]:
    """Genome of the research region (the holdout is not described, so a
    genome never encodes information the sealed holdout should hide)."""
    bars = ctx.research
    whole = vector(bars)
    starts = list(range(0, len(bars) - window + 1, window))
    rows = [vector(bars.slice(s, s + window)) for s in starts]
    out: dict[str, Any] = {
        **ctx.head(),
        "kind": "genome",
        "algorithm_version": VERSION,
        "window": window,
        "genome": whole,
        "windows": len(rows),
    }
    out["genome_version"] = digest(
        {"dataset": ctx.label, "version": VERSION, "window": window, "k": k, "features": FEATURES}
    )[:20]
    if len(rows) < max(6, 2 * k):
        out["regimes"] = {"available": False, "reason": f"{len(rows)} windows; need {2 * k}"}
        return out
    x, cols = _matrix(rows)
    mu, sd = x.mean(axis=0), x.std(axis=0) + 1e-12
    z = (x - mu) / sd
    u, s, vt = np.linalg.svd(z - z.mean(axis=0), full_matrices=False)
    explained = (s**2 / (s**2).sum()).tolist()
    coords = (z @ vt[:2].T).tolist()
    labels, centers = kmeans(z, k, seed=ctx.seed)
    seeds = [kmeans(z, k, seed=ctx.seed + j + 1)[0] for j in range(4)]
    agreement = float(np.mean([_agreement(labels, other) for other in seeds]))
    persistence = float(np.mean(labels[1:] == labels[:-1])) if len(labels) > 1 else None
    transitions = [
        {"from": int(labels[i - 1]), "to": int(labels[i]), "at": int(bars.t[starts[i]])}
        for i in range(1, len(labels))
        if labels[i] != labels[i - 1]
    ]
    # Forward behaviour by regime: research region only, outcomes after each bar.
    fwd = ctx.fwd[: len(bars)]
    per_bar = np.full(len(bars), -1)
    for lab, s0 in zip(labels, starts, strict=True):
        per_bar[s0 : s0 + window] = lab
    groups = {str(j): fwd[per_bar == j] for j in range(k)}
    f, p = _anova(groups)
    vol_groups = {str(j): np.abs(fwd[per_bar == j]) for j in range(k)}
    fv, pv = _anova(vol_groups)
    rule = regimes.rule_states(bars)
    vol_state = rule["volatility"]
    crosstab = {
        str(j): {
            s_: int(np.sum((per_bar == j) & (vol_state == s_))) for s_ in ("low", "normal", "high")
        }
        for j in range(k)
    }
    r = np.diff(np.log(bars.close), prepend=np.nan)
    cusum = regimes.cusum_volatility(r)
    hmm = regimes.hmm_states(bars, train_end=int(len(bars) * 0.6), seed=ctx.seed)
    out["regimes"] = {
        "available": True,
        "method": "k-means (k-means++) on standardised window genomes",
        "features_used": cols,
        "scaling": {"mean": mu.tolist(), "sd": sd.tolist()},
        "centers": (centers * sd + mu).tolist(),
        "labels": labels.tolist(),
        "window_starts": [int(bars.t[s0]) for s0 in starts],
        "pca": {"explained": explained[:3], "coords": coords},
        "transitions": transitions,
        "stability": {
            "persistence": persistence,
            "seed_agreement": agreement,
            "note": "persistence = share of consecutive windows in the same regime; "
            "seed agreement = Rand index against 4 other k-means seeds",
        },
        "forward_by_regime": {
            j: {
                "n": int(np.isfinite(groups[j]).sum()),
                "mean_fwd_atr": float(np.nanmean(groups[j]))
                if np.isfinite(groups[j]).any()
                else None,
                "mean_abs_fwd_atr": float(np.nanmean(vol_groups[j]))
                if np.isfinite(vol_groups[j]).any()
                else None,
            }
            for j in groups
        },
        "regime_effect": {
            "signed_f": f,
            "signed_p": p,
            "absolute_f": fv,
            "absolute_p": pv,
            "note": "F tests over bars, which overlap in their forward windows: p is optimistic",
        },
        "phase09_volatility_crosstab": crosstab,
        "phase09_cusum_alarms": len(cusum),
        "phase09_hmm": {k_: v for k_, v in hmm.items() if k_ in ("available", "reason", "states")},
    }
    return out


def distance(a: dict[str, float | None], b: dict[str, float | None]) -> dict[str, Any]:
    """Standardised distance over the features both genomes have."""
    common = [k for k in FEATURES if a.get(k) is not None and b.get(k) is not None]
    if len(common) < 4:
        return {"distance": None, "features": common}
    va = np.array([a[k] for k in common], dtype=float)
    vb = np.array([b[k] for k in common], dtype=float)
    scale = np.maximum(np.abs(va) + np.abs(vb), 1e-12) / 2
    return {
        "distance": float(np.sqrt(np.mean(((va - vb) / scale) ** 2))),
        "features": common,
    }


def similar(target: dict[str, float | None], library: list[dict[str, Any]], top: int = 5):
    """Nearest stored genomes (records of kind ``genome``)."""
    scored = []
    for rec in library:
        g = rec.get("payload", {}).get("genome") or {}
        d = distance(target, g)
        if d["distance"] is not None:
            scored.append(
                {
                    "record_id": rec.get("record_id"),
                    "dataset": rec.get("dataset"),
                    "instrument": rec.get("instrument"),
                    "timeframe": rec.get("timeframe"),
                    **d,
                }
            )
    return sorted(scored, key=lambda s: s["distance"])[:top]


def novelty(ctx: StudyContext, genome: dict[str, Any]) -> dict[str, Any]:
    """Is the newest window of the research region unlike the regimes found
    before it? The final holdout is not described: it stays untouched."""
    reg = genome.get("regimes") or {}
    if not reg.get("available"):
        return {"available": False}
    w = genome["window"]
    bars = ctx.research
    latest = vector(bars.slice(max(0, len(bars) - w), len(bars)))
    cols = reg["features_used"]
    if any(latest.get(c) is None for c in cols):
        return {"available": False, "reason": "latest window lacks features"}
    mu, sd = np.array(reg["scaling"]["mean"]), np.array(reg["scaling"]["sd"])
    z = (np.array([latest[c] for c in cols]) - mu) / sd
    cz = (np.array(reg["centers"]) - mu) / sd
    d = np.sqrt(((cz - z) ** 2).mean(axis=1))
    return {
        "available": True,
        "nearest_regime": int(np.argmin(d)),
        "distance": float(d.min()),
        "new_state": bool(d.min() > 2.0),
        "rule": "a window more than 2 standard deviations (RMS over features) from every "
        "regime centre is reported as a new market state",
    }
