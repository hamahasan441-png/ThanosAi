"""Statistical reliability diagnostics for Infinity findings.

Market series are autocorrelated, so the iid bootstrap in
``research.amqi_x.rigor.bootstrap`` understates uncertainty. Effect-size
intervals here come from the stationary bootstrap (Politis and Romano 1994),
which resamples blocks of geometric length and keeps short-range dependence.

Power and the minimum detectable effect (MDE) of a permutation test are
derived from that test's own null distribution: with null mean ``m`` and
standard deviation ``s``, an excess ``d`` over ``m`` is detected at level
alpha with power ``Phi(d / s - z_{1-alpha})`` (normal approximation of the
null's upper tail), and ``MDE = (z_{1-alpha} + z_{power}) * s``.

For the directional hit rate, power and the required sample use the
existing ``rigor.feasibility`` (a mean shift of a +/-1 outcome, sd 1).

Nothing here ranks by profit. :func:`evidence_score` combines only
statistical evidence.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from statistics import NormalDist
from typing import Any

import numpy as np

from research.amqi_x import rigor

_N = NormalDist()


def stationary_indices(n: int, mean_block: float, rng: np.random.Generator) -> np.ndarray:
    """One stationary-bootstrap resample of 0..n-1 (circular blocks with
    geometric lengths of mean ``mean_block``)."""
    p = 1.0 / max(1.0, float(mean_block))
    restart = rng.random(n) < p
    restart[0] = True
    starts = np.flatnonzero(restart)
    seg = np.cumsum(restart) - 1
    begin = rng.integers(0, n, size=starts.size)
    offset = np.arange(n) - starts[seg]
    return (begin[seg] + offset) % n


def default_block(n: int) -> float:
    return max(1.0, round(n ** (1.0 / 3.0)))


def block_bootstrap_ci(
    stat: Callable[..., float],
    arrays: tuple[np.ndarray, ...],
    *,
    mean_block: float | None = None,
    n_boot: int = 300,
    alpha: float = 0.05,
    seed: int = 0,
) -> dict[str, Any]:
    """Percentile CI of ``stat(*arrays)`` under the stationary bootstrap. Rows
    are resampled jointly across ``arrays`` so pairs stay aligned."""
    n = arrays[0].shape[0]
    est = float(stat(*arrays))
    if n < 30:
        return {"estimate": est, "lo": None, "hi": None, "se": None, "reason": "fewer than 30 rows"}
    block = mean_block or default_block(n)
    rng = np.random.default_rng(seed)
    draws = []
    for _ in range(n_boot):
        idx = stationary_indices(n, block, rng)
        v = stat(*(a[idx] for a in arrays))
        if np.isfinite(v):
            draws.append(float(v))
    if len(draws) < n_boot // 2:
        return {"estimate": est, "lo": None, "hi": None, "se": None, "reason": "unstable statistic"}
    d = np.array(draws)
    return {
        "estimate": est,
        "lo": float(np.quantile(d, alpha / 2)),
        "hi": float(np.quantile(d, 1 - alpha / 2)),
        "se": float(d.std(ddof=1)),
        "mean_block": float(block),
        "n_boot": len(draws),
        "method": "stationary bootstrap (Politis-Romano), percentile interval",
    }


def lag1(x: np.ndarray) -> float:
    v = x[np.isfinite(x)]
    if v.size < 10 or v.std() == 0:
        return float("nan")
    return float(np.corrcoef(v[:-1], v[1:])[0, 1])


def effective_n(x: np.ndarray) -> float:
    """AR(1) effective sample size n (1 - r) / (1 + r), clipped to [2, n]."""
    n = int(np.isfinite(x).sum())
    r = lag1(x)
    if not np.isfinite(r):
        return float(n)
    r = min(max(r, -0.99), 0.99)
    return float(min(n, max(2.0, n * (1 - r) / (1 + r))))


def blockwise(
    stat: Callable[..., float], arrays: tuple[np.ndarray, ...], blocks: int = 4
) -> list[float]:
    n = arrays[0].shape[0]
    out = []
    for part in np.array_split(np.arange(n), blocks):
        v = stat(*(a[part] for a in arrays))
        out.append(float(v) if np.isfinite(v) else float("nan"))
    return out


def effect_stability(values: list[float], reference: float) -> dict[str, Any]:
    v = np.array([x for x in values if np.isfinite(x)])
    if v.size < 2 or not np.isfinite(reference):
        return {"blocks": int(v.size), "same_sign_share": None, "cv": None, "stable": False}
    same = float(np.mean(np.sign(v) == np.sign(reference))) if reference != 0 else 0.0
    cv = float(v.std() / (abs(v.mean()) + 1e-12))
    return {
        "blocks": int(v.size),
        "values": [round(float(x), 6) for x in v],
        "same_sign_share": same,
        "cv": cv,
        "stable": bool(same >= 0.75),
    }


def power_mde(
    excess: float, null_sd: float, *, alpha: float = 0.05, target_power: float = 0.8
) -> dict[str, Any]:
    if not np.isfinite(null_sd) or null_sd <= 0 or not np.isfinite(excess):
        return {"power": None, "mde": None, "reason": "no usable null spread"}
    za = _N.inv_cdf(1 - alpha)
    return {
        "power_at_observed": float(_N.cdf(excess / null_sd - za)),
        "mde": float((za + _N.inv_cdf(target_power)) * null_sd),
        "observed_excess": float(excess),
        "null_sd": float(null_sd),
        "target_power": target_power,
        "method": "normal approximation of the permutation null's upper tail",
    }


def hit_rate_feasibility(n: int, hit_rate: float, alpha: float = 0.05) -> dict[str, Any]:
    """Reuses rigor.feasibility for a +/-1 outcome (sd 1, effect 2(h - 1/2))."""
    effect = 2.0 * (hit_rate - 0.5) if np.isfinite(hit_rate) else 0.0
    out = rigor.feasibility(int(n), 1.0, alpha, target_effect=max(abs(effect), 1e-6))
    out["hit_rate"] = hit_rate
    return out


def sample_adequacy(n: int, n_eff: float, required: int | None) -> dict[str, Any]:
    return {
        "rows": int(n),
        "effective_rows": round(float(n_eff), 1),
        "required_rows": required,
        "adequate": bool(required is not None and n_eff >= required and n_eff >= 200),
    }


def replication_uncertainty(
    home: float, home_se: float | None, other: float, other_se: float | None
) -> dict[str, Any]:
    """Difference between two independent effect estimates with a normal CI."""
    if home_se is None or other_se is None or not np.isfinite(home) or not np.isfinite(other):
        return {"difference": None, "ci": None, "reason": "missing standard error"}
    diff = other - home
    se = math.sqrt(home_se**2 + other_se**2)
    return {
        "difference": float(diff),
        "se": float(se),
        "ci": [float(diff - 1.96 * se), float(diff + 1.96 * se)],
        "consistent": bool(abs(diff) <= 1.96 * se),
    }


def fdr_summary(pvalues: list[float], alpha: float = 0.05) -> dict[str, Any]:
    q = rigor.bh_with_m([p if np.isfinite(p) else 1.0 for p in pvalues])
    disc = int(sum(v <= alpha for v in q))
    return {
        "tests": len(pvalues),
        "q_values": [round(float(v), 6) for v in q],
        "discoveries": disc,
        "expected_false_discoveries_at_most": round(alpha * disc, 3),
        "method": "Benjamini-Hochberg over the verification family",
    }


def evidence_score(parts: dict[str, bool | None]) -> dict[str, Any]:
    """Share of the applicable evidence checks that passed. Profitability is
    not an input and cannot be one."""
    if any(k in parts for k in ("profit", "pnl", "sharpe", "return")):
        raise ValueError("profitability is not evidence of a finding")
    applicable = {k: v for k, v in parts.items() if v is not None}
    passed = sum(bool(v) for v in applicable.values())
    return {
        "score": round(passed / len(applicable), 4) if applicable else 0.0,
        "passed": passed,
        "applicable": len(applicable),
        "checks": parts,
    }
