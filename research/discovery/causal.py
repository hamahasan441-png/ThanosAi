"""Causal research with explicit assumptions.

Claims are graded, never upgraded by wording:

* ``association``      significant correlation only
* ``predictive``       Granger: lags of x improve a forecast of y (after BH)
* ``causal_candidate`` predictive, survives conditioning on every other
                       measured variable, and keeps its sign in most windows

Nothing here returns "causal". Observational market data cannot rule out an
unmeasured common driver, so a candidate is a hypothesis for an experiment,
not a finding. Every result carries the assumptions it depends on.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import asdict, dataclass, field

import numpy as np

from research.discovery import stats

ASSUMPTIONS = [
    "causal sufficiency: no unmeasured variable drives two measured ones (untestable here)",
    "linear relations and Gaussian-like residuals for partial correlation and Granger tests",
    "stationarity within each analysis window (inputs should be returns, not price levels)",
    "faithfulness: independences in the data come from the graph, not from cancellation",
    "time order: a variable can only affect another at the same or a later bar",
]

LIMITATIONS = [
    "observational data only; no intervention was performed",
    "results depend on the variables supplied; an omitted driver can create every edge",
    "significance is corrected with Benjamini-Hochberg within one analysis call only",
]


@dataclass
class Relation:
    cause: str
    effect: str
    lag: int
    correlation: float
    corr_p: float
    granger_f: float
    granger_p: float
    granger_q: float | None
    conditional_p: float | None
    conditioned_on: list[str]
    stability: float
    regime_effects: dict[str, float]
    claim: str
    explained_by: list[str] = field(default_factory=list)


def _clean(data: dict[str, np.ndarray]) -> tuple[list[str], np.ndarray]:
    names = sorted(data)
    mat = np.column_stack([np.asarray(data[n], dtype=float) for n in names])
    mat = mat[np.isfinite(mat).all(axis=1)]
    return names, mat


def pearson(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    n = len(x)
    if n < 4 or x.std() == 0 or y.std() == 0:
        return 0.0, 1.0
    r = float(np.corrcoef(x, y)[0, 1])
    r = max(min(r, 0.999999), -0.999999)
    t = r * math.sqrt((n - 2) / (1 - r * r))
    return r, stats.t_sf_two_sided(t, n - 2)


def partial_corr(x: np.ndarray, y: np.ndarray, z: np.ndarray | None) -> tuple[float, float]:
    """Partial correlation via OLS residuals and the Fisher z test."""
    n = len(x)
    k = 0 if z is None or z.size == 0 else z.shape[1]
    if k:
        design = np.column_stack([np.ones(n), z])
        x = x - design @ np.linalg.lstsq(design, x, rcond=None)[0]
        y = y - design @ np.linalg.lstsq(design, y, rcond=None)[0]
    if n - k - 3 <= 0 or x.std() == 0 or y.std() == 0:
        return 0.0, 1.0
    r = float(np.corrcoef(x, y)[0, 1])
    r = max(min(r, 0.999999), -0.999999)
    zstat = 0.5 * math.log((1 + r) / (1 - r)) * math.sqrt(n - k - 3)
    return r, stats.normal_sf_two_sided(zstat)


def _lagmat(x: np.ndarray, lags: int) -> np.ndarray:
    return np.column_stack([x[lags - L : len(x) - L] for L in range(1, lags + 1)])


def granger(x: np.ndarray, y: np.ndarray, lags: int) -> tuple[float, float]:
    """F-test: do lags 1..L of x add to lags 1..L of y when predicting y?"""
    if len(y) <= 3 * lags + 10:
        return 0.0, 1.0
    target = y[lags:]
    restricted = np.column_stack([np.ones(len(target)), _lagmat(y, lags)])
    full = np.column_stack([restricted, _lagmat(x, lags)])
    rss_r = float(
        np.sum((target - restricted @ np.linalg.lstsq(restricted, target, rcond=None)[0]) ** 2)
    )
    rss_f = float(np.sum((target - full @ np.linalg.lstsq(full, target, rcond=None)[0]) ** 2))
    df2 = len(target) - full.shape[1]
    if rss_f <= 0 or df2 <= 0:
        return 0.0, 1.0
    f = ((rss_r - rss_f) / lags) / (rss_f / df2)
    return float(f), stats.f_sf(f, lags, df2)


def pc_skeleton(
    names: list[str], mat: np.ndarray, alpha: float = 0.01, max_cond: int = 2
) -> dict[str, object]:
    """PC algorithm skeleton with v-structure orientation (contemporaneous)."""
    p = len(names)
    adj = {i: set(range(p)) - {i} for i in range(p)}
    sepset: dict[tuple[int, int], list[int]] = {}
    for depth in range(max_cond + 1):
        for i, j in itertools.permutations(range(p), 2):
            if j not in adj[i]:
                continue
            others = sorted(adj[i] - {j})
            if len(others) < depth:
                continue
            for cond in itertools.combinations(others, depth):
                z = mat[:, list(cond)] if cond else None
                _, pv = partial_corr(mat[:, i], mat[:, j], z)
                if pv > alpha:
                    adj[i].discard(j)
                    adj[j].discard(i)
                    sepset[(i, j)] = sepset[(j, i)] = list(cond)
                    break
    edges = sorted({tuple(sorted((i, j))) for i in adj for j in adj[i]})
    oriented = []
    for k in range(p):
        for i, j in itertools.combinations(sorted(adj[k]), 2):
            if j not in adj[i] and k not in sepset.get((i, j), [k]):
                oriented.append((names[i], names[k]))
                oriented.append((names[j], names[k]))
    return {
        "nodes": names,
        "edges": [[names[i], names[j]] for i, j in edges],
        "v_structures": sorted({f"{a}->{b}" for a, b in oriented}),
        "separating_sets": {
            f"{names[i]}|{names[j]}": [names[c] for c in s] for (i, j), s in sepset.items() if i < j
        },
        "alpha": alpha,
    }


def analyze(
    data: dict[str, np.ndarray],
    *,
    target: str | None = None,
    max_lag: int = 3,
    alpha: float = 0.05,
    windows: int = 4,
    regimes: np.ndarray | None = None,
) -> dict[str, object]:
    """All ordered pairs (or pairs into ``target``) with graded claims.

    ``regimes``, if given, must align with the rows of ``data`` before NaN
    removal; rows with any NaN are dropped from both.
    """
    names = sorted(data)
    raw = np.column_stack([np.asarray(data[n], dtype=float) for n in names])
    finite = np.isfinite(raw).all(axis=1)
    mat = raw[finite]
    reg = None if regimes is None else np.asarray(regimes)[finite]
    if len(mat) < 60:
        return {"error": "need at least 60 complete rows", "rows": int(len(mat))}
    pairs = [
        (a, b)
        for a, b in itertools.permutations(range(len(names)), 2)
        if target is None or names[b] == target
    ]
    rels: list[Relation] = []
    for a, b in pairs:
        x, y = mat[:, a], mat[:, b]
        best_f, best_p, best_lag = 0.0, 1.0, 1
        for lag in range(1, max_lag + 1):
            f, pv = granger(x, y, lag)
            if pv < best_p:
                best_f, best_p, best_lag = f, pv, lag
        # Lagged association x[t-L] ~ y[t] is what a Granger edge is about.
        xl, yl = x[:-best_lag], y[best_lag:]
        r, rp = pearson(xl, yl)
        others = [c for c in range(len(names)) if c not in (a, b)]
        cond_p = None
        explained = []
        if others:
            z = np.column_stack([mat[:-best_lag, c] for c in others] + [mat[best_lag - 1 : -1, b]])
            _, cond_p = partial_corr(xl, yl, z)
            for c in others:
                _, pc = partial_corr(xl, yl, mat[:-best_lag, [c]])
                if rp < alpha <= pc:
                    explained.append(names[c])
        stability = _stability(x, y, best_lag, windows, np.sign(r))
        regime_effects = {}
        if reg is not None:
            for label in np.unique(reg):
                mask = reg[best_lag:] == label
                if mask.sum() >= 30:
                    regime_effects[str(label)] = round(pearson(xl[mask], yl[mask])[0], 4)
        rels.append(
            Relation(
                cause=names[a],
                effect=names[b],
                lag=best_lag,
                correlation=r,
                corr_p=rp,
                granger_f=best_f,
                granger_p=best_p,
                granger_q=None,
                conditional_p=cond_p,
                conditioned_on=[names[c] for c in others]
                + ([f"{names[b]} own lag"] if others else []),
                stability=stability,
                regime_effects=regime_effects,
                claim="none",
                explained_by=explained,
            )
        )
    qs = stats.benjamini_hochberg([r.granger_p for r in rels])
    corr_q = stats.benjamini_hochberg([r.corr_p for r in rels])
    for rel, q, cq in zip(rels, qs, corr_q, strict=True):
        rel.granger_q = float(q)
        rel.claim = "none"
        if cq < alpha:
            rel.claim = "association"
        if q < alpha:
            rel.claim = "predictive"
            survives = rel.conditional_p is None or rel.conditional_p < alpha
            if survives and rel.stability >= 2 / 3 and rel.conditional_p is not None:
                rel.claim = "causal_candidate"
    graph = pc_skeleton(names, mat, alpha=min(alpha, 0.01))
    return {
        "rows": int(len(mat)),
        "variables": names,
        "relations": [asdict(r) for r in rels],
        "graph": graph,
        "assumptions": ASSUMPTIONS,
        "limitations": LIMITATIONS,
        "claim_levels": ["none", "association", "predictive", "causal_candidate"],
    }


def _stability(x: np.ndarray, y: np.ndarray, lag: int, windows: int, sign: float) -> float:
    n = len(x) - lag
    size = n // windows
    if size < 30 or sign == 0:
        return 0.0
    agree = 0
    for w in range(windows):
        s = slice(w * size, (w + 1) * size)
        r, p = pearson(x[:-lag][s], y[lag:][s])
        if np.sign(r) == sign and p < 0.1:
            agree += 1
    return agree / windows


def counterfactual(
    data: dict[str, np.ndarray], cause: str, effect: str, lag: int, shift: float
) -> dict[str, object]:
    """Model-based answer to "what if ``cause`` had been ``shift`` higher?".

    Fits effect[t] ~ cause[t-lag] + effect[t-1] + other variables[t-lag] by
    OLS and returns the implied change. Valid only under the linear model and
    the assumptions above; it is not an observed outcome.
    """
    names, mat = _clean(data)
    a, b = names.index(cause), names.index(effect)
    others = [c for c in range(len(names)) if c not in (a, b)]
    y = mat[lag:, b]
    cols = [np.ones(len(y)), mat[:-lag, a], mat[lag - 1 : -1, b]] + [mat[:-lag, c] for c in others]
    design = np.column_stack(cols)
    beta, *_ = np.linalg.lstsq(design, y, rcond=None)
    resid = y - design @ beta
    dof = max(1, len(y) - design.shape[1])
    cov = (resid @ resid / dof) * np.linalg.pinv(design.T @ design)
    se = math.sqrt(max(cov[1, 1], 0.0))
    return {
        "cause": cause,
        "effect": effect,
        "lag": lag,
        "shift": shift,
        "expected_change": float(beta[1] * shift),
        "standard_error": float(se * abs(shift)),
        "coefficient": float(beta[1]),
        "adjusted_for": [names[c] for c in others] + [f"{effect} lag 1"],
        "kind": "model_based_counterfactual",
        "assumptions": ASSUMPTIONS,
    }
