"""Directional sign verification: magnitude dependence is not direction.

MI and TE are unsigned. A feature can carry information about the *size* of
the next return (volatility clustering) and none about its *sign*. This
module separates the two before any record may say "direction":

* **signed association**: Spearman correlation of the feature with the next
  log return on the later test region, a stationary-bootstrap interval, and a
  circular-shift p-value of |rho|; the sign must match the fitting region;
* **hit rate**: the direction implied by the fitting region (sign of rho and
  the fitting-row median of the feature) against the sign of the next
  return, with a two-sided binomial test;
* **direction beyond magnitude**: conditional MI between the feature and
  sign(next return) given deciles of |next return|. If a feature informs only
  magnitude, this is ~0;
* **magnitude**: MI between the feature and |next return|;
* **short-horizon structure**: a heteroskedasticity-robust lag-1
  autocorrelation test of returns and the Roll (1984) bid-ask bounce test
  (negative first-order autocovariance of price changes). A negative
  logret -> next_ret sign is flagged as possible bounce, not as a
  predictable move.

Outcome per test: ``positive``, ``negative``, ``zero`` (the interval lies
inside +/- ``zero_band``), or ``undetermined``; ``magnitude_only`` is set
when magnitude dependence is significant and no direction is established.
A magnitude-only finding never yields a direction, and never becomes a
trading signal: this module returns evidence only.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from research.discovery.bars import Bars
from research.discovery.stats import binom_two_sided_normal
from research.infinity.finding import Finding, fit_edges_by, relation_test
from research.infinity.information import conditional_mi, discretize, normal_sf, shift_null
from research.infinity.mathlab import _design
from research.infinity.reliability import block_bootstrap_ci

MAGNITUDE_TARGETS = ("next_absret", "next_range", "dlog_range")
DIRECTIONS = ("positive", "negative", "zero", "undetermined", "not_applicable")


def _rank(v: np.ndarray) -> np.ndarray:
    order = np.argsort(v, kind="mergesort")
    r = np.empty(v.size, dtype=np.float64)
    r[order] = np.arange(v.size, dtype=np.float64)
    return r


def _pearson(a: np.ndarray, b: np.ndarray) -> float:
    if a.size < 10 or a.std() == 0 or b.std() == 0:
        return float("nan")
    return float(np.corrcoef(a, b)[0, 1])


def spearman(x: np.ndarray, y: np.ndarray) -> float:
    m = np.isfinite(x) & np.isfinite(y)
    if m.sum() < 10:
        return float("nan")
    return _pearson(_rank(x[m]), _rank(y[m]))


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    if n <= 0:
        return None
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [max(0.0, mid - half), min(1.0, mid + half)]


def robust_lag1(x: np.ndarray, alpha: float = 0.05) -> dict[str, Any]:
    """Lag-1 autocorrelation with a heteroskedasticity-robust t statistic
    sum(x_t x_{t-1}) / sqrt(sum (x_t x_{t-1})^2) on the demeaned series."""
    v = x[np.isfinite(x)]
    if v.size < 50:
        return {"rho": None, "t": None, "p": None, "significant": False}
    v = v - v.mean()
    prod = v[1:] * v[:-1]
    den = math.sqrt(float((prod**2).sum()))
    t = float(prod.sum() / den) if den > 0 else 0.0
    p = 2 * normal_sf(abs(t))
    rho = float(prod.sum() / (v**2).sum()) if (v**2).sum() > 0 else 0.0
    return {"rho": rho, "t": t, "p": p, "significant": bool(p <= alpha)}


def bounce(bars: Bars, alpha: float = 0.05) -> dict[str, Any]:
    """Roll's measure: negative autocovariance of price changes implies an
    effective spread 2*sqrt(-cov) and short-horizon reversal."""
    dp = np.diff(bars.close.astype(float))
    test = robust_lag1(dp, alpha)
    cov = float(np.mean((dp[1:] - dp.mean()) * (dp[:-1] - dp.mean()))) if dp.size > 2 else 0.0
    # Bounce also shows as sign reversal concentrated in small moves, which
    # the (variance-weighted) autocovariance can miss: test the signs too.
    sg = np.sign(dp)
    sg = sg[sg != 0]
    signs = robust_lag1(sg, alpha)
    by_cov = bool(test["significant"] and (test["t"] or 0) < 0)
    by_sign = bool(signs["significant"] and (signs["t"] or 0) < 0)
    return {
        "price_change_lag1": test,
        "sign_lag1": signs,
        "autocovariance": cov,
        "roll_spread": 2 * math.sqrt(-cov) if cov < 0 else 0.0,
        "flagged": by_cov or by_sign,
        "by_autocovariance": by_cov,
        "by_sign_reversal": by_sign,
        "meaning": "negative autocovariance or sign reversal of price changes: bid-ask bounce "
        "or short-horizon reversal",
    }


def shifted(x: np.ndarray, k: int) -> np.ndarray:
    """x[t - k] at t (NaN where unavailable); k >= 0 keeps causality."""
    if k <= 0:
        return x
    out = np.full_like(x, np.nan, dtype=np.float64)
    out[k:] = x[:-k]
    return out


def direction(
    x: np.ndarray,
    s: np.ndarray,
    *,
    fit: np.ndarray,
    test: slice,
    bins: int = 6,
    alpha: float = 0.05,
    permutations: int = 99,
    seed: int = 0,
    zero_band: float = 0.02,
    n_boot: int = 200,
) -> dict[str, Any]:
    """Directional evidence of feature ``x`` about the signed outcome ``s``."""
    rho_fit = spearman(x[fit], s[fit])
    xt, st_ = x[test], s[test]
    m = np.isfinite(xt) & np.isfinite(st_)
    xt, st_ = xt[m], st_[m]
    n = int(xt.size)
    out: dict[str, Any] = {"rows": n, "rho_fit": rho_fit}
    if n < 100 or not np.isfinite(rho_fit):
        out.update(direction="undetermined", reasons=["too few rows for a sign test"])
        return out
    rx, rs = _rank(xt), _rank(st_)
    rho = _pearson(rx, rs)
    p_rho, _ = shift_null(
        lambda a, b: abs(_pearson(a, b)),
        rx,
        rs,
        permutations=permutations,
        rng=np.random.default_rng(seed),
    )
    ci = block_bootstrap_ci(_pearson, (rx, rs), n_boot=n_boot, seed=seed)
    # hit rate of the direction implied by the fitting rows
    med = float(np.nanmedian(x[fit]))
    pred = np.sign(rho_fit) * np.sign(xt - med)
    real = np.sign(st_)
    use = (pred != 0) & (real != 0)
    hits = int((pred[use] == real[use]).sum())
    trials = int(use.sum())
    hit_rate = hits / trials if trials else float("nan")
    p_hit = binom_two_sided_normal(hits, trials, 0.5) if trials else 1.0
    # direction beyond magnitude: I(x; sign | |s| decile)
    cmi: dict[str, Any]
    try:
        ex = fit_edges_by(np.where(fit, x, np.nan), bins)
        ez = fit_edges_by(np.where(fit, np.abs(s), np.nan), 10)
        dx = discretize(x, ex)[test][m]
        dz = discretize(np.abs(s), ez)[test][m]
        dsg = (st_ > 0).astype(np.int64)
        p_cmi, null = shift_null(
            lambda a, b: conditional_mi(a, b, dz),
            dx,
            dsg,
            permutations=permutations,
            rng=np.random.default_rng(seed + 1),
        )
        v = float(conditional_mi(dx, dsg, dz))
        cmi = {
            "value_nats": v,
            "null_mean_nats": float(null.mean()) if null.size else None,
            "p": p_cmi,
            "significant": bool(np.isfinite(p_cmi) and p_cmi <= alpha),
        }
    except ValueError as exc:
        cmi = {"value_nats": None, "p": None, "significant": False, "reason": str(exc)}
    magnitude = relation_test(
        x,
        np.abs(s),
        measure="mi",
        lag=0,
        bins=bins,
        fit=fit,
        test=test,
        permutations=permutations,
        alpha=alpha,
        seed=seed + 2,
    )
    lo, hi = ci.get("lo"), ci.get("hi")
    excludes_zero = lo is not None and hi is not None and (lo > 0 or hi < 0)
    same_sign = bool(np.sign(rho) == np.sign(rho_fit) and rho != 0)
    signed_ok = bool(np.isfinite(p_rho) and p_rho <= alpha and excludes_zero and same_sign)
    beyond = bool(p_hit <= alpha or cmi["significant"])
    reasons: list[str] = []
    if signed_ok and beyond:
        d = "positive" if rho > 0 else "negative"
    elif lo is not None and hi is not None and -zero_band <= lo and hi <= zero_band:
        d = "zero"
        reasons.append(f"rank correlation interval [{lo:.4f}, {hi:.4f}] inside ±{zero_band}")
    else:
        d = "undetermined"
        if not signed_ok:
            reasons.append(
                f"signed association not established (rho={rho:.4f}, p={p_rho:.3g}, "
                f"fit rho={rho_fit:.4f})"
            )
        elif not beyond:
            reasons.append("sign not confirmed beyond magnitude (hit rate and conditional MI)")
    mag = magnitude.get("status") == "supported"
    out.update(
        {
            "direction": d,
            "rho": rho,
            "rho_ci": [lo, hi],
            "p_abs_rho": p_rho,
            "hit_rate": hit_rate,
            "hit_rate_ci": wilson(hits, trials),
            "hit_trials": trials,
            "p_hit_rate": p_hit,
            "direction_given_magnitude": cmi,
            "magnitude": magnitude,
            "magnitude_dependent": mag,
            "magnitude_only": bool(mag and d not in ("positive", "negative")),
            "uncertainty": {
                "rho_interval": [lo, hi],
                "hit_rate_interval": wilson(hits, trials),
                "zero_band": zero_band,
            },
            "reasons": reasons,
        }
    )
    return out


def feature_series(f: Finding, st: dict[str, Any], fit: np.ndarray) -> np.ndarray | None:
    """The input whose sign is tested: the relation's source (lagged as its
    TE lag says) or an equation's prediction fitted on ``fit`` rows."""
    if f.kind == "relation":
        x = st["info_features"].get(f.source)
        if x is None:
            return None
        return shifted(x, f.lag if f.measure == "te" else 0)
    tv = st["targets"].get(f.target)
    if f.spec is None or tv is None:
        return None
    x = _design(f.spec, st["variables"], tv.dimension)
    if x is None:
        return None
    y = tv.values
    ok = fit & np.isfinite(y) & np.isfinite(x).all(axis=1)
    if ok.sum() < 50:
        return None
    c = np.linalg.lstsq(np.column_stack([np.ones(ok.sum()), x[ok]]), y[ok], rcond=None)[0]
    return c[0] + x @ c[1:]


def verify_sign(
    f: Finding,
    st: dict[str, Any],
    bars: Bars | None,
    *,
    fit: np.ndarray,
    test: slice,
    alpha: float = 0.05,
    permutations: int = 99,
    seed: int = 0,
) -> dict[str, Any]:
    """Sign verification for one finding on one dataset."""
    short = {
        "returns_lag1": robust_lag1(st["targets"]["next_ret"].values, alpha),
        "bounce": bounce(bars, alpha) if bars is not None else None,
    }
    if not f.directional_target:
        return {
            "applicable": False,
            "direction": "not_applicable",
            "magnitude_only": True,
            "short_horizon": short,
            "reasons": [
                f"{f.target} measures magnitude; no direction can be claimed from it"
            ],
        }
    x = feature_series(f, st, fit)
    if x is None:
        return {
            "applicable": True,
            "direction": "undetermined",
            "magnitude_only": False,
            "short_horizon": short,
            "reasons": ["feature not available on this dataset"],
        }
    s = st["targets"]["next_ret"].values
    res = direction(
        x, s, fit=fit, test=test, bins=f.bins, alpha=alpha, permutations=permutations, seed=seed
    )
    flags = []
    if f.kind == "relation" and f.source == "logret" and res["direction"] == "negative":
        if (short["bounce"] or {}).get("flagged") or (
            short["returns_lag1"]["significant"] and (short["returns_lag1"]["t"] or 0) < 0
        ):
            flags.append(
                "negative lag-1 dependence with bounce or negative autocorrelation: possible "
                "bid-ask bounce, not a predictable move"
            )
    return {"applicable": True, **res, "short_horizon": short, "flags": flags}


def consistency(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Sign agreement across datasets/timeframes. Each entry needs
    ``scope`` and ``direction``. Disagreement is reported, never averaged."""
    determined = [r for r in results if r.get("direction") in ("positive", "negative")]
    signs = {r["direction"] for r in determined}
    if len(determined) < 2:
        status = "insufficient"
    elif len(signs) > 1:
        status = "contradictory"
    else:
        status = "consistent"
    major = max(signs, key=lambda d: sum(r["direction"] == d for r in determined), default=None)
    return {
        "status": status,
        "determined": len(determined),
        "tested": len(results),
        "agreement_share": (
            sum(r["direction"] == major for r in determined) / len(determined)
            if determined
            else None
        ),
        "by_scope": [{"scope": r.get("scope"), "direction": r.get("direction")} for r in results],
    }


def replication_verdict(home: dict[str, Any], other: dict[str, Any]) -> str:
    """Whether a replication reproduces the *direction* or only dependence.
    ``rejected_directional`` marks a replication that reproduces magnitude
    dependence but not the home direction."""
    hd, od = home.get("direction"), other.get("direction")
    if hd not in ("positive", "negative"):
        return "no_home_direction"
    if od == hd:
        return "direction_reproduced"
    if od in ("positive", "negative"):
        return "direction_reversed"
    return "rejected_directional"
