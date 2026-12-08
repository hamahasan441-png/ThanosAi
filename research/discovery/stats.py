"""Statistics with no SciPy dependency: distributions, resampling tests and
multiple-testing control. Every random routine takes an explicit seed."""

from __future__ import annotations

import math

import numpy as np


def normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def normal_sf_two_sided(z: float) -> float:
    return 2.0 * (1.0 - normal_cdf(abs(z)))


def _betacf(a: float, b: float, x: float) -> float:
    # Lentz continued fraction for the incomplete beta (Numerical Recipes 6.4).
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def f_sf(f: float, d1: float, d2: float) -> float:
    """Survival function of the F distribution."""
    if f <= 0:
        return 1.0
    return betainc(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


def t_sf_two_sided(t: float, df: float) -> float:
    if df <= 0:
        return float("nan")
    return betainc(df / 2.0, 0.5, df / (df + t * t))


def binom_two_sided_normal(k: int, n: int, p: float) -> float:
    """Normal approximation with continuity correction; n*p*(1-p) should be >= 5."""
    if n == 0 or p <= 0 or p >= 1:
        return 1.0
    sd = math.sqrt(n * p * (1 - p))
    z = (abs(k - n * p) - 0.5) / sd
    return normal_sf_two_sided(max(z, 0.0))


def one_sample_t(x: np.ndarray) -> tuple[float, float]:
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 3:
        return 0.0, 1.0
    sd = x.std(ddof=1)
    if sd == 0:
        return 0.0, 1.0
    t = x.mean() / (sd / math.sqrt(n))
    return float(t), t_sf_two_sided(t, n - 1)


def permutation_mean_test(
    sample: np.ndarray,
    population: np.ndarray,
    *,
    n_perm: int = 2000,
    seed: int = 0,
) -> float:
    """Two-sided p-value that ``sample``'s mean differs from random draws of
    the same size from ``population`` (sampling without replacement)."""
    sample = np.asarray(sample, dtype=float)
    population = np.asarray(population, dtype=float)
    k = len(sample)
    if k == 0 or len(population) <= k:
        return 1.0
    rng = np.random.default_rng(seed)
    centre = population.mean()
    observed = abs(sample.mean() - centre)
    hits = 0
    for _ in range(n_perm):
        draw = rng.choice(population, size=k, replace=False)
        if abs(draw.mean() - centre) >= observed:
            hits += 1
    return (hits + 1) / (n_perm + 1)


def bootstrap_ci(
    x: np.ndarray,
    *,
    stat=np.mean,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 0,
) -> tuple[float, float]:
    x = np.asarray(x, dtype=float)
    if len(x) < 2:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(x), size=(n_boot, len(x)))
    stats = np.array([stat(x[row]) for row in idx])
    return float(np.quantile(stats, alpha / 2)), float(np.quantile(stats, 1 - alpha / 2))


def benjamini_hochberg(pvalues: list[float]) -> list[float]:
    """BH-adjusted q-values, in the input order."""
    p = np.asarray(pvalues, dtype=float)
    m = len(p)
    if m == 0:
        return []
    order = np.argsort(p)
    ranked = p[order] * m / np.arange(1, m + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(m)
    out[order] = np.clip(q, 0, 1)
    return out.tolist()


def holm(pvalues: list[float]) -> list[float]:
    p = np.asarray(pvalues, dtype=float)
    m = len(p)
    if m == 0:
        return []
    order = np.argsort(p)
    adj = np.maximum.accumulate(p[order] * (m - np.arange(m)))
    out = np.empty(m)
    out[order] = np.clip(adj, 0, 1)
    return out.tolist()


def sharpe(returns: np.ndarray, periods_per_year: float = 1.0) -> float:
    r = np.asarray(returns, dtype=float)
    if len(r) < 2 or r.std(ddof=1) == 0:
        return 0.0
    return float(r.mean() / r.std(ddof=1) * math.sqrt(periods_per_year))


def sortino(returns: np.ndarray, periods_per_year: float = 1.0) -> float:
    r = np.asarray(returns, dtype=float)
    if len(r) < 2:
        return 0.0
    downside = np.minimum(r, 0.0)
    dd = math.sqrt(float(np.mean(downside**2)))
    if dd == 0:
        return 0.0
    return float(r.mean() / dd * math.sqrt(periods_per_year))


def max_drawdown(equity: np.ndarray) -> float:
    """Largest peak-to-trough fall as a positive fraction of the peak."""
    e = np.asarray(equity, dtype=float)
    if len(e) == 0:
        return 0.0
    peak = np.maximum.accumulate(e)
    return float(np.max((peak - e) / np.where(peak == 0, 1, peak)))


def var_cvar(returns: np.ndarray, level: float = 0.95) -> tuple[float, float]:
    r = np.asarray(returns, dtype=float)
    if len(r) == 0:
        return 0.0, 0.0
    cutoff = np.quantile(r, 1 - level)
    tail = r[r <= cutoff]
    return float(-cutoff), float(-tail.mean()) if len(tail) else 0.0


def probabilistic_sharpe(
    sr: float, n: int, skew: float, kurt: float, benchmark: float = 0.0
) -> float:
    """Bailey & Lopez de Prado PSR; ``sr`` is per-period, ``kurt`` is non-excess."""
    if n < 3:
        return 0.0
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr * sr
    if denom <= 0:
        return 0.0
    return normal_cdf((sr - benchmark) * math.sqrt(n - 1) / math.sqrt(denom))


def _norm_ppf(p: float) -> float:
    # Acklam's rational approximation; accurate to ~1e-9 on (0, 1).
    if p <= 0 or p >= 1:
        raise ValueError("p must be in (0, 1)")
    a = [
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    ]
    b = [
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    ]
    c = [
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    ]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00]
    lo = 0.02425
    if p < lo:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    if p > 1 - lo:
        return -_norm_ppf(1 - p)
    q = p - 0.5
    r = q * q
    return (
        (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
        * q
        / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    )


def deflated_sharpe(
    sr: float, n: int, skew: float, kurt: float, trials: int, sr_var: float
) -> float:
    """PSR against the expected maximum Sharpe of ``trials`` independent tries.

    ``sr_var`` is the variance of the per-period Sharpe ratios across trials.
    """
    if trials <= 1 or sr_var <= 0:
        return probabilistic_sharpe(sr, n, skew, kurt)
    gamma = 0.5772156649
    e_max = math.sqrt(sr_var) * (
        (1 - gamma) * _norm_ppf(1 - 1 / trials) + gamma * _norm_ppf(1 - 1 / (trials * math.e))
    )
    return probabilistic_sharpe(sr, n, skew, kurt, benchmark=e_max)


def skew_kurt(x: np.ndarray) -> tuple[float, float]:
    x = np.asarray(x, dtype=float)
    if len(x) < 3 or x.std() == 0:
        return 0.0, 3.0
    z = (x - x.mean()) / x.std()
    return float(np.mean(z**3)), float(np.mean(z**4))


def random_subset_p(sample: np.ndarray, signs: np.ndarray, population: np.ndarray) -> float:
    """Two-sided p-value for mean(signs * sample) against random subsets.

    The null draws ``len(sample)`` values from ``population`` without
    replacement and applies the same signs. By the CLT with the
    finite-population correction its mean is mean(signs) * mu and its variance
    sigma^2 / k * (N - k) / (N - 1). Exact enough for k >= 20; unlike a
    permutation count it resolves small p-values, which multiple-testing
    correction needs.
    """
    sample = np.asarray(sample, dtype=float)
    signs = np.asarray(signs, dtype=float)
    population = np.asarray(population, dtype=float)
    k, big_n = len(sample), len(population)
    if k < 2 or big_n <= k:
        return 1.0
    sigma2 = float(population.var())
    if sigma2 == 0:
        return 1.0
    var = sigma2 / k * (big_n - k) / (big_n - 1)
    z = (
        float(np.mean(signs * sample)) - float(signs.mean()) * float(population.mean())
    ) / math.sqrt(var)
    return normal_sf_two_sided(z)
