"""Portfolio research over strategy return streams.

Inputs are per-bar return series on a shared clock plus position series
(1 long, -1 short, 0 flat). Weights from every method are long-only and sum
to one. ``dynamic_weights`` re-estimates from past data only.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from research.discovery import stats


def _cov(r: np.ndarray, shrink: float = 0.1) -> np.ndarray:
    c = np.cov(r, rowvar=False)
    c = np.atleast_2d(c)
    return (1 - shrink) * c + shrink * np.diag(np.diag(c))


def equal_weight(r: np.ndarray) -> np.ndarray:
    return np.full(r.shape[1], 1 / r.shape[1])


def inverse_vol(r: np.ndarray) -> np.ndarray:
    sd = r.std(axis=0, ddof=1)
    sd[sd == 0] = np.inf
    w = 1 / sd
    return w / w.sum() if w.sum() > 0 else equal_weight(r)


def risk_parity(r: np.ndarray, iters: int = 500) -> np.ndarray:
    """Equal risk contribution by multiplicative updates."""
    c = _cov(r)
    w = inverse_vol(r)
    for _ in range(iters):
        rc = w * (c @ w)
        target = rc.sum() / len(w)
        w = w * np.sqrt(np.clip(target / np.where(rc > 0, rc, target), 0.5, 2.0))
        w /= w.sum()
    return w


def _project_simplex(v: np.ndarray) -> np.ndarray:
    u = np.sort(v)[::-1]
    css = np.cumsum(u)
    rho = np.nonzero(u * np.arange(1, len(v) + 1) > (css - 1))[0][-1]
    theta = (css[rho] - 1) / (rho + 1)
    return np.maximum(v - theta, 0)


def min_variance(r: np.ndarray, iters: int = 2000) -> np.ndarray:
    c = _cov(r)
    w = equal_weight(r)
    step = 1 / (np.linalg.norm(c, 2) * 2 + 1e-12)
    for _ in range(iters):
        w = _project_simplex(w - step * 2 * c @ w)
    return w


def max_sharpe(r: np.ndarray, iters: int = 3000, mean_shrink: float = 0.5) -> np.ndarray:
    """Long-only tangency weights with shrunk means (means are noisy)."""
    c = _cov(r)
    mu = (1 - mean_shrink) * r.mean(axis=0) + mean_shrink * r.mean()
    w = equal_weight(r)
    lr = 0.1 / (np.abs(mu).max() + 1e-12)
    for _ in range(iters):
        var = w @ c @ w
        ret = w @ mu
        grad = mu / np.sqrt(var) - ret * (c @ w) / var**1.5
        w = _project_simplex(w + lr * grad * np.sqrt(var))
    return w


METHODS = {
    "equal": equal_weight,
    "inverse_vol": inverse_vol,
    "risk_parity": risk_parity,
    "min_variance": min_variance,
    "max_sharpe": max_sharpe,
}


def risk_contribution(w: np.ndarray, r: np.ndarray) -> np.ndarray:
    c = _cov(r, 0.0)
    total = float(w @ c @ w)
    if total <= 0:
        return np.zeros_like(w)
    return w * (c @ w) / total


def dynamic_weights(
    r: np.ndarray, method: str = "inverse_vol", lookback: int = 500, rebalance: int = 100
) -> np.ndarray:
    """Weights per bar estimated from the previous ``lookback`` bars only."""
    n, k = r.shape
    w = np.full((n, k), 1 / k)
    current = np.full(k, 1 / k)
    for i in range(n):
        if i >= lookback and (i - lookback) % rebalance == 0:
            current = METHODS[method](r[i - lookback : i])
        w[i] = current
    return w


def _metrics(p: np.ndarray, per_year: float) -> dict[str, float]:
    eq = np.cumprod(1 + p)
    var, cvar = stats.var_cvar(p, 0.95)
    return {
        "total_return": float(eq[-1] - 1) if len(eq) else 0.0,
        "sharpe": stats.sharpe(p, per_year),
        "sortino": stats.sortino(p, per_year),
        "max_drawdown": stats.max_drawdown(np.concatenate(([1.0], eq))),
        "var95": var,
        "cvar95": cvar,
    }


def analyze(
    returns: dict[str, np.ndarray],
    positions: dict[str, np.ndarray] | None = None,
    *,
    instruments: dict[str, str] | None = None,
    per_year: float = 6240.0,
    stress_quantile: float = 0.1,
) -> dict[str, Any]:
    names = sorted(returns)
    if len(names) < 2:
        return {"error": "need at least two strategies"}
    r = np.column_stack([np.asarray(returns[n], dtype=float) for n in names])
    r = r[np.isfinite(r).all(axis=1)]
    if len(r) < 50:
        return {"error": "need at least 50 aligned bars"}
    corr = np.corrcoef(r, rowvar=False)
    ew = r.mean(axis=1)
    stress = ew <= np.quantile(ew, stress_quantile)
    stress_corr = (
        np.corrcoef(r[stress], rowvar=False) if stress.sum() > 5 else np.full_like(corr, np.nan)
    )
    allocations = {}
    for m, fn in METHODS.items():
        w = fn(r)
        allocations[m] = {
            "weights": dict(zip(names, np.round(w, 6).tolist(), strict=True)),
            "risk_contribution": dict(
                zip(names, np.round(risk_contribution(w, r), 6).tolist(), strict=True)
            ),
            "in_sample": _metrics(r @ w, per_year),
        }
    dyn = dynamic_weights(r)
    dyn_ret = (dyn * r).sum(axis=1)
    out: dict[str, Any] = {
        "strategies": names,
        "bars": int(len(r)),
        "correlation": np.round(corr, 4).tolist(),
        "stress_correlation": np.round(np.nan_to_num(stress_corr), 4).tolist(),
        "stress_definition": "bars where the equal-weight return is in its lowest "
        f"{stress_quantile:.0%}",
        "individual": {n: _metrics(r[:, i], per_year) for i, n in enumerate(names)},
        "allocations": allocations,
        "dynamic_inverse_vol": {
            "out_of_sample_style": _metrics(dyn_ret, per_year),
            "note": "weights at bar i use bars before i only",
        },
        "notes": ["static allocations are fit on the full window and are in-sample"],
    }
    if positions:
        pos = {n: np.asarray(positions[n]) for n in names if n in positions}
        overlap = {}
        for a, b in [
            (a, b) for i, a in enumerate(names) for b in names[i + 1 :] if a in pos and b in pos
        ]:
            both = (pos[a] != 0) & (pos[b] != 0)
            either = (pos[a] != 0) | (pos[b] != 0)
            overlap[f"{a}|{b}"] = float(both.sum() / either.sum()) if either.any() else 0.0
        out["position_overlap"] = overlap
        exposure: dict[str, dict[str, float]] = {}
        for n, p in pos.items():
            inst = (instruments or {}).get(n, "unknown")
            e = exposure.setdefault(
                inst, {"long_fraction": 0.0, "short_fraction": 0.0, "net_mean": 0.0}
            )
            e["long_fraction"] += float(np.mean(p > 0))
            e["short_fraction"] += float(np.mean(p < 0))
            e["net_mean"] += float(np.mean(p))
        out["exposure_by_instrument"] = exposure
    return out


def returns_and_positions(result: Any, length: int) -> tuple[np.ndarray, np.ndarray]:
    """Per-bar returns and position series from a BacktestResult."""
    eq = np.asarray(result.equity, dtype=float)
    eq = np.where(np.isfinite(eq), eq, np.nan)
    rets = np.zeros(length)
    if len(eq) > 1:
        rr = np.diff(eq) / eq[:-1]
        rets[result.start_index + 1 : result.start_index + len(eq)] = np.nan_to_num(rr)
    pos = np.zeros(length)
    for t in result.trades:
        pos[t.entry_index : t.exit_index + 1] = t.direction
    return rets, pos
