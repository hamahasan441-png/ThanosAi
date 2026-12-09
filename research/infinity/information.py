"""Information-theoretic discovery: mutual information and transfer entropy.

Estimators are plug-in entropies on quantile bins with the Miller-Madow bias
correction. Bin edges are fitted on the training split only and then applied
to every split, so no future quantile leaks into the past.

Significance never comes from the estimate alone. Each statistic is compared
with a null distribution built by circularly shifting the source series: a
shift keeps each series' own autocorrelation and destroys only the alignment
between them, which is the dependence being tested. p-values across a scan
are corrected with Benjamini-Hochberg over the full family of tests.

A relation is ``interesting`` only when it survives BH on the training split
and the same direction of dependence is significant on the later,
untouched test split. Information does not imply a usable or causal effect.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from research.discovery.stats import benjamini_hochberg


def normal_sf(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def fit_edges(x: np.ndarray, bins: int) -> np.ndarray:
    """Interior quantile edges from finite training values."""
    v = x[np.isfinite(x)]
    if v.size < bins * 5:
        raise ValueError("too few finite values to fit bins")
    qs = np.quantile(v, np.linspace(0, 1, bins + 1)[1:-1])
    return np.unique(qs)


def discretize(x: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Bin index per value; -1 marks a missing (non-finite) value."""
    out = np.searchsorted(edges, x, side="right").astype(np.int64)
    out[~np.isfinite(x)] = -1
    return out


def _entropy(counts: np.ndarray) -> float:
    n = counts.sum()
    if n <= 0:
        return 0.0
    p = counts[counts > 0] / n
    nonzero = int((counts > 0).sum())
    # Miller-Madow: plug-in entropy underestimates by (m - 1) / 2n nats.
    return float(-(p * np.log(p)).sum() + (nonzero - 1) / (2.0 * n))


def _joint_entropy(*cols: np.ndarray) -> float:
    keys = np.zeros(cols[0].shape[0], dtype=np.int64)
    for c in cols:
        keys = keys * (int(c.max()) + 1 if c.size else 1) + c
    _, counts = np.unique(keys, return_counts=True)
    return _entropy(counts)


def _valid(*cols: np.ndarray) -> np.ndarray:
    m = np.ones(cols[0].shape[0], dtype=bool)
    for c in cols:
        m &= c >= 0
    return m


def mutual_information(x: np.ndarray, y: np.ndarray) -> float:
    """I(X;Y) in nats for discretized series (rows with a missing value dropped)."""
    m = _valid(x, y)
    a, b = x[m], y[m]
    if a.size < 30:
        return float("nan")
    return max(0.0, _joint_entropy(a) + _joint_entropy(b) - _joint_entropy(a, b))


def conditional_mi(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> float:
    """I(X;Y|Z) = H(X,Z) + H(Y,Z) - H(X,Y,Z) - H(Z)."""
    m = _valid(x, y, z)
    a, b, c = x[m], y[m], z[m]
    if a.size < 30:
        return float("nan")
    return max(
        0.0,
        _joint_entropy(a, c) + _joint_entropy(b, c) - _joint_entropy(a, b, c) - _joint_entropy(c),
    )


def transfer_entropy(source: np.ndarray, target: np.ndarray, lag: int = 1) -> float:
    """TE(source -> target) = I(target_t ; source_{t-lag} | target_{t-1}).

    Both inputs are discretized and aligned on the same clock."""
    if lag < 1:
        raise ValueError("lag must be at least 1")
    n = target.shape[0]
    k = max(lag, 1)
    y_now = target[k:]
    y_past = target[k - 1 : n - 1]
    x_past = source[k - lag : n - lag]
    return conditional_mi(y_now, x_past, y_past)


def _shifted(x: np.ndarray, shift: int) -> np.ndarray:
    return np.roll(x, shift)


def shift_null(
    stat: Any, x: np.ndarray, y: np.ndarray, *, permutations: int, rng: np.random.Generator
) -> tuple[float, np.ndarray]:
    """p-value of stat(x, y) against circular shifts of x (minimum shift n/10)."""
    observed = float(stat(x, y))
    n = x.shape[0]
    lo = max(1, n // 10)
    shifts = rng.integers(lo, n - lo, size=permutations)
    null = np.array([stat(_shifted(x, int(s)), y) for s in shifts], dtype=np.float64)
    null = null[np.isfinite(null)]
    if not np.isfinite(observed) or null.size == 0:
        return float("nan"), null
    exceed = float((null >= observed).sum())
    p = (1.0 + exceed) / (1.0 + null.size)
    if exceed == 0 and null.size >= 30 and null.std() > 0:
        # No shift reached the observed value, so the permutation p-value is
        # only its resolution floor. Refine it with the Gaussian tail of the
        # null (mean, sd), never below 1e-6 and never above the floor.
        z = (observed - float(null.mean())) / float(null.std())
        p = min(p, max(1e-6, normal_sf(z)))
    return p, null


@dataclass
class Relation:
    source: str
    target: str
    measure: str  # "mi" (contemporaneous source vs forward target) or "te"
    lag: int
    train_value: float
    train_null_mean: float
    train_p: float
    train_q: float = float("nan")
    test_value: float = float("nan")
    test_p: float = float("nan")
    status: str = "newly_generated"
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "measure": self.measure,
            "lag": self.lag,
            "train_value_nats": self.train_value,
            "train_excess_over_null_nats": self.train_value - self.train_null_mean,
            "train_p": self.train_p,
            "train_q_bh": self.train_q,
            "test_value_nats": self.test_value,
            "test_p": self.test_p,
            "status": self.status,
            "reasons": list(self.reasons),
        }


def scan(
    features: dict[str, np.ndarray],
    targets: dict[str, np.ndarray],
    *,
    split: int,
    lags: tuple[int, ...] = (1,),
    bins: int = 6,
    permutations: int = 199,
    alpha: float = 0.05,
    seed: int = 0,
    max_tests: int = 400,
) -> dict[str, Any]:
    """MI of feature_t with target_t (targets are already forward-looking) and
    TE(feature -> target) for each lag, on the training region [0, split);
    survivors are re-tested once on [split, n). Bounded by ``max_tests``."""
    rng = np.random.default_rng(seed)
    disc_train: dict[str, np.ndarray] = {}
    disc_test: dict[str, np.ndarray] = {}
    skipped: list[str] = []
    for name, arr in {**features, **targets}.items():
        try:
            edges = fit_edges(arr[:split], bins)
        except ValueError:
            skipped.append(name)
            continue
        d = discretize(arr, edges)
        disc_train[name], disc_test[name] = d[:split], d[split:]
    plan: list[tuple[str, str, str, int]] = []
    for f in features:
        for t in targets:
            if f == t or f not in disc_train or t not in disc_train:
                continue
            plan.append((f, t, "mi", 0))
            for lag in lags:
                plan.append((f, t, "te", lag))
    truncated = len(plan) > max_tests
    plan = plan[:max_tests]

    def stat_for(measure: str, lag: int) -> Any:
        if measure == "mi":
            return mutual_information
        return lambda a, b: transfer_entropy(a, b, lag)

    relations: list[Relation] = []
    for f, t, measure, lag in plan:
        st = stat_for(measure, lag)
        p, null = shift_null(st, disc_train[f], disc_train[t], permutations=permutations, rng=rng)
        relations.append(
            Relation(
                source=f,
                target=t,
                measure=measure,
                lag=lag,
                train_value=float(st(disc_train[f], disc_train[t])),
                train_null_mean=float(null.mean()) if null.size else float("nan"),
                train_p=p,
            )
        )
    ps = [r.train_p if np.isfinite(r.train_p) else 1.0 for r in relations]
    qs = benjamini_hochberg(ps) if ps else []
    survivors = 0
    for r, q in zip(relations, qs, strict=True):
        r.train_q = float(q)
        if q > alpha:
            r.status = "rejected"
            r.reasons.append(f"BH q={q:.3g} > {alpha} on the training split")
            continue
        survivors += 1
        st = stat_for(r.measure, r.lag)
        tp, _ = shift_null(
            st, disc_test[r.source], disc_test[r.target], permutations=permutations, rng=rng
        )
        r.test_value = float(st(disc_test[r.source], disc_test[r.target]))
        r.test_p = tp
        if np.isfinite(tp) and tp <= alpha:
            r.status = "statistically_interesting"
        else:
            r.status = "inconclusive"
            r.reasons.append(f"not confirmed on the later test split (p={tp:.3g})")
    return {
        "tests": len(relations),
        "family_size_for_bh": len(relations),
        "truncated_to_budget": truncated,
        "skipped_series": skipped,
        "train_survivors": survivors,
        "confirmed": sum(r.status == "statistically_interesting" for r in relations),
        "relations": [r.as_dict() for r in relations],
        "method": {
            "estimator": "plug-in entropy, Miller-Madow correction, nats",
            "bins": bins,
            "bin_edges_fitted_on": "training split only",
            "null": "circular shift of the source, minimum shift n/10",
            "p_value": (
                "permutation; Gaussian tail of the null when no shift reaches the observed value"
            ),
            "permutations": permutations,
            "multiple_testing": "Benjamini-Hochberg over every test in the scan",
            "confirmation": "one re-test on the later split, alpha unchanged",
        },
        "limitations": [
            "dependence, not causation and not a tradable effect",
            "quantile binning loses information inside bins",
            "TE conditions on one past target value only",
        ],
    }
