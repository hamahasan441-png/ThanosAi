"""Market physics: nonlinear time-series measurements (Infinity M21).

Numpy-only estimators from nonlinear dynamics and statistical physics, each
meant to be read against a surrogate null rather than on its own:

* surrogates: random shuffle, phase randomisation and IAAFT (iterative
  amplitude-adjusted Fourier transform; Schreiber and Schmitz 1996). IAAFT
  keeps the amplitude distribution and, approximately, the power spectrum,
  so it is the null of "a linear Gaussian process seen through a monotone
  function". Anything it removes is nonlinear structure.
* DFA (Peng et al. 1994) and MF-DFA (Kantelhardt et al. 2002): the scaling
  exponent alpha and the generalised Hurst exponents h(q).
* the largest Lyapunov exponent (Rosenstein, Collins and De Luca 1993).
* the correlation dimension D2 (Grassberger and Procaccia 1983) with a
  Theiler window (Theiler 1986) and the Eckmann-Ruelle data limit (1992).
* permutation entropy (Bandt and Pompe 2002) and sample entropy (Richman and
  Moorman 2000).
* the BDS statistic (Brock, Dechert, Scheinkman and LeBaron 1996).
* time-reversal asymmetry.

The algorithms follow the papers. The nolds package (MIT licence) served as
a reference for the Lyapunov, correlation-dimension, DFA and sample-entropy
steps, and statsmodels' ``bds`` (BSD-3) for the BDS variance. No code was
copied and neither is a dependency: the phone build has numpy and no scipy.

Distances are in the maximum norm, so one matrix of absolute differences
serves the embedding, the Lyapunov search, D2, BDS and sample entropy. The
pairwise methods are O(n^2) in time and memory; callers pass a bounded
segment (``PAIR_ROWS``).

Nothing here reads a store, a holdout or a provider.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

VERSION = "infinity-physics-1"
PAIR_ROWS = 1000  # rows for the O(n^2) measurements
SCALE_ROWS = 2048  # rows for DFA and permutation entropy
MF_ROWS = 16384  # rows for MF-DFA, whose width is noisy on short series
BDS_ROWS = 1500  # rows for BDS
RUNS = 39  # surrogates per null: enough for the Gaussian-tail p refinement (30+)
MFDFA_Q = (-3.0, -2.0, -1.0, 1.0, 2.0, 3.0)
CHAOS_DIMS = (2, 3, 4, 5, 6)
LYAP_DIM = 3
THEILER = 10
# Above this share of exactly-zero returns (flat filler bars for a closed
# market, or a price grid coarse against the bar length), ties dominate the
# ordinal, small-distance and negative-moment measures, and the surrogates,
# which scatter the zeros, are no longer a fair null.
ZERO_LIMIT = 0.01


# ------------------------------------------------------------ surrogates
def shuffle(x: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Same values, random order: removes every temporal structure."""
    return rng.permutation(np.asarray(x, dtype=np.float64))


def phase_randomised(x: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Same power spectrum, random Fourier phases (a Gaussian linear process)."""
    x = np.asarray(x, dtype=np.float64)
    n = x.size
    f = np.fft.rfft(x - x.mean())
    ph = rng.uniform(0.0, 2.0 * np.pi, size=f.size)
    ph[0] = 0.0
    if n % 2 == 0:
        ph[-1] = 0.0
    return np.fft.irfft(np.abs(f) * np.exp(1j * ph), n=n) + x.mean()


def iaaft(x: np.ndarray, rng: np.random.Generator, iterations: int = 100) -> np.ndarray:
    """IAAFT surrogate (Schreiber and Schmitz 1996).

    Alternates between imposing the original Fourier amplitudes and the
    original value distribution, from a random shuffle, until the rank order
    stops changing. The result has exactly the original values; its
    spectrum matches approximately."""
    x = np.asarray(x, dtype=np.float64)
    n = x.size
    values = np.sort(x)
    amp = np.abs(np.fft.rfft(x))
    s = rng.permutation(x)
    last = None
    for _ in range(iterations):
        f = np.fft.rfft(s)
        s = np.fft.irfft(amp * np.exp(1j * np.angle(f)), n=n)
        order = np.argsort(s, kind="stable")
        s = np.empty(n)
        s[order] = values
        if last is not None and np.array_equal(order, last):
            break
        last = order
    return s


SURROGATES = {"shuffle": shuffle, "phase": phase_randomised, "iaaft": iaaft}


# ------------------------------------------------------------ scaling
def _scales(n: int, smin: int = 16, count: int = 12) -> np.ndarray:
    smax = max(smin + 2, n // 4)
    s = np.unique(np.floor(np.logspace(math.log10(smin), math.log10(smax), count)).astype(int))
    return s[s >= smin]


def _segment_variances(profile: np.ndarray, s: int, order: int) -> np.ndarray:
    """Residual variance of a degree-``order`` polynomial fitted to each
    non-overlapping window of length ``s``, counted from both ends."""
    n = profile.size
    m = n // s
    segs = np.concatenate([profile[: m * s].reshape(m, s), profile[n - m * s:].reshape(m, s)])
    t = np.linspace(-1.0, 1.0, s)
    v = np.vander(t, order + 1)
    coef, *_ = np.linalg.lstsq(v, segs.T, rcond=None)
    resid = segs.T - v @ coef
    return (resid**2).mean(axis=0)


def dfa(x: np.ndarray, order: int = 1) -> dict[str, Any]:
    """Detrended fluctuation analysis. ``alpha`` is 0.5 for uncorrelated
    increments, above 0.5 for persistent and below for anti-persistent
    ones; 1.5 for a random walk given as levels."""
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size < 64:
        return {"alpha": float("nan"), "scales": [], "F": []}
    y = np.cumsum(x - x.mean())
    sc = _scales(x.size)
    f = np.array([math.sqrt(float(_segment_variances(y, int(s), order).mean())) for s in sc])
    good = f > 0
    if good.sum() < 3:
        return {"alpha": float("nan"), "scales": sc.tolist(), "F": f.tolist()}
    a = float(np.polyfit(np.log(sc[good]), np.log(f[good]), 1)[0])
    return {"alpha": a, "scales": sc.tolist(), "F": f.tolist()}


def mfdfa(x: np.ndarray, qs: tuple[float, ...] = MFDFA_Q, order: int = 1) -> dict[str, Any]:
    """Multifractal DFA. ``h`` maps q to the generalised Hurst exponent;
    ``width`` is h(min q) - h(max q). A monofractal gives width near 0, but
    heavy tails alone widen it on a finite sample, which is why the width
    is read against shuffled surrogates."""
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    nan = {"h": {}, "width": float("nan"), "q": list(qs)}
    if x.size < 128:
        return nan
    y = np.cumsum(x - x.mean())
    sc = _scales(x.size)
    logf = {q: [] for q in qs}
    used = []
    for s in sc:
        f2 = _segment_variances(y, int(s), order)
        f2 = f2[f2 > 0]
        if f2.size < 4:
            continue
        used.append(math.log(s))
        for q in qs:
            logf[q].append(math.log(float(np.mean(f2 ** (q / 2.0)))) / q)
    if len(used) < 3:
        return nan
    h = {q: float(np.polyfit(used, logf[q], 1)[0]) for q in qs}
    return {"h": {str(q): v for q, v in h.items()}, "width": h[min(qs)] - h[max(qs)],
            "q": list(qs)}


# ------------------------------------------------------------ entropy
def permutation_entropy(x: np.ndarray, order: int = 4, delay: int = 1) -> float:
    """Bandt-Pompe permutation entropy, normalised to [0, 1] by log(order!).
    Ties keep their time order (stable sort), as in the original paper."""
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    n = x.size - (order - 1) * delay
    if n < 10 * math.factorial(order):
        return float("nan")
    idx = np.arange(order) * delay + np.arange(n)[:, None]
    ranks = np.argsort(x[idx], axis=1, kind="stable")
    code = (ranks * (order ** np.arange(order))).sum(axis=1)
    _, counts = np.unique(code, return_counts=True)
    p = counts / counts.sum()
    return float(-(p * np.log(p)).sum() / math.log(math.factorial(order)))


def _absdiff(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    return np.abs(x[:, None] - x[None, :]).astype(np.float32)


def _embedded(a: np.ndarray, m: int) -> np.ndarray:
    """Max-norm distances between delay vectors of dimension ``m`` (lag 1)
    from the matrix of absolute differences of the scalar series."""
    d = a
    for k in range(1, m):
        nm = a.shape[0] - k
        d = np.maximum(d[:nm, :nm], a[k:k + nm, k:k + nm])
    return d


def sample_entropy(x: np.ndarray, m: int = 2, r: float = 0.2) -> float:
    """Richman-Moorman sample entropy with tolerance ``r`` times the
    standard deviation; the same N - m templates for length m and m + 1."""
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size < 50 or not x.std() > 0:
        return float("nan")
    tol = r * float(x.std())
    a = _absdiff(x)
    n_t = x.size - m
    dm = _embedded(a, m)[:n_t, :n_t]
    dm1 = _embedded(a, m + 1)[:n_t, :n_t]
    iu = np.triu_indices(n_t, 1)
    b = int((dm[iu] <= tol).sum())
    c = int((dm1[iu] <= tol).sum())
    if b == 0 or c == 0:
        return float("nan")
    return float(-math.log(c / b))


# ------------------------------------------------------------ BDS
def bds(x: np.ndarray, max_dim: int = 3, eps_sd: float = 1.0) -> dict[str, Any]:
    """BDS statistics W_m for m = 2..max_dim. Under i.i.d. data each W_m
    is asymptotically standard normal; dependence of any kind, linear or
    not, makes |W_m| large. Read against IAAFT surrogates, only the
    nonlinear part is tested."""
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    n = x.size
    if n < 100 or not x.std() > 0:
        return {"W": {}, "eps": float("nan")}
    eps = eps_sd * float(x.std(ddof=1))
    ind = _absdiff(x) < eps
    tot = int(ind.sum())
    c1 = (tot - n) / (n * (n - 1))
    rows = ind.sum(axis=1).astype(np.float64)
    k = (float((rows**2).sum()) - 3.0 * tot + 2.0 * n) / (n * (n - 1.0) * (n - 2.0))
    w = {}
    b = ind
    for m in range(2, max_dim + 1):
        nm = n - m + 1
        b = b[:nm, :nm] & ind[m - 1:m - 1 + nm, m - 1:m - 1 + nm]
        cm = (int(b.sum()) - nm) / (nm * (nm - 1))
        tail = ind[m - 1:, m - 1:]
        c1m = (int(tail.sum()) - nm) / (nm * (nm - 1))
        var = k**m + 2.0 * sum(k ** (m - j) * c1 ** (2 * j) for j in range(1, m)) \
            + (m - 1) ** 2 * c1 ** (2 * m) - m**2 * k * c1 ** (2 * m - 2)
        var *= 4.0
        w[str(m)] = float(math.sqrt(nm) * (cm - c1m**m) / math.sqrt(var)) if var > 0 \
            else float("nan")
    return {"W": w, "eps": eps}


# ------------------------------------------------------------ chaos
def lyapunov(x: np.ndarray, dim: int = LYAP_DIM, theiler: int = THEILER,
             steps: int = 10, fit: int = 4, _a: np.ndarray | None = None) -> dict[str, Any]:
    """Largest Lyapunov exponent per step (Rosenstein et al. 1993): the
    slope of the mean log distance between each delay vector and its
    nearest neighbour (outside the Theiler window) as both move on.
    Noise also gives a positive slope, so the value means nothing without
    a surrogate comparison."""
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    a = _absdiff(x) if _a is None else _a
    d = _embedded(a, dim)
    n = d.shape[0] - steps
    if n < 50:
        return {"lambda": float("nan"), "divergence": []}
    sub = d[:n, :n].astype(np.float64)
    i = np.arange(n)
    near = np.abs(i[:, None] - i[None, :]) <= theiler
    sub[near] = np.inf
    sub[sub <= 0] = np.inf  # an exact repeat has no defined log distance
    j = np.argmin(sub, axis=1)
    ok = np.isfinite(sub[i, j])
    i, j = i[ok], j[ok]
    curve = []
    for k in range(steps):
        dist = d[i + k, j + k].astype(np.float64)
        dist = dist[dist > 0]
        curve.append(float(np.log(dist).mean()) if dist.size else float("nan"))
    c = np.array(curve)
    ks = np.arange(steps)[: fit + 1]
    lam = float(np.polyfit(ks, c[: fit + 1], 1)[0]) if np.isfinite(c[: fit + 1]).all() \
        else float("nan")
    return {"lambda": lam, "divergence": curve, "pairs": int(i.size)}


def correlation_dimension(x: np.ndarray, dims: tuple[int, ...] = CHAOS_DIMS,
                          theiler: int = THEILER, c_lo: float = 1e-3, c_hi: float = 2e-2,
                          levels: int = 8, _a: np.ndarray | None = None) -> dict[str, Any]:
    """Grassberger-Procaccia D2 for each embedding dimension: the slope of
    log C(r) against log r, read at correlation sums between ``c_lo`` and
    ``c_hi`` (the small-r end), pairs closer than ``theiler`` steps
    excluded. ``limit`` is the Eckmann-Ruelle bound 2 log10(N): estimates
    near it say nothing."""
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    a = _absdiff(x) if _a is None else _a
    cs = np.logspace(math.log10(c_lo), math.log10(c_hi), levels)
    out = {}
    d = a
    m_done = 1
    for m in sorted(dims):
        while m_done < m:
            nm = a.shape[0] - m_done
            d = np.maximum(d[:nm, :nm], a[m_done:m_done + nm, m_done:m_done + nm])
            m_done += 1
        iu = np.triu_indices(d.shape[0], theiler + 1)
        pairs = d[iu]
        r = np.quantile(pairs, cs)
        good = r > 0
        out[str(m)] = float(np.polyfit(np.log(r[good]), np.log(cs[good]), 1)[0]) \
            if good.sum() >= 3 else float("nan")
    return {"D2": out, "limit": 2.0 * math.log10(max(x.size, 2))}


def saturation(d2: dict[str, float], limit: float) -> dict[str, Any]:
    """Whether D2 stops growing with the embedding dimension at a value
    clearly below both the largest dimension and the data limit."""
    ms = sorted(int(k) for k in d2)
    v = [d2[str(m)] for m in ms]
    last = np.array(v[-3:], dtype=np.float64)
    if last.size < 3 or not np.isfinite(last).all():
        return {"saturated": False, "plateau": float("nan"), "reason": "too few dimensions"}
    plateau = float(last.mean())
    spread = float(last.max() - last.min())
    reasons = []
    if spread > 0.2 + 0.1 * plateau:
        reasons.append(f"D2 still changes by {spread:.2f} over m = {ms[-3]}..{ms[-1]}")
    if plateau > ms[-1] - 2:
        reasons.append(f"D2 = {plateau:.2f} is close to the embedding dimension")
    if plateau > limit - 1:
        reasons.append(f"D2 = {plateau:.2f} is near the data limit {limit:.2f}")
    return {"saturated": not reasons, "plateau": plateau, "spread": spread,
            "reason": "; ".join(reasons) or None}


# ------------------------------------------------------------ time reversal
def time_reversal(x: np.ndarray, lag: int = 1) -> float:
    """Normalised third moment of lagged differences. A linear Gaussian
    process is time-reversible, so its value is near 0."""
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    d = x[lag:] - x[:-lag]
    m2 = float((d**2).mean())
    return float((d**3).mean() / m2**1.5) if m2 > 0 else float("nan")


# ------------------------------------------------------------ helpers
def log_returns(close: np.ndarray) -> np.ndarray:
    c = np.asarray(close, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.log(c[1:] / c[:-1])
    return r[np.isfinite(r)]


def zero_returns(r: np.ndarray) -> dict[str, Any]:
    """Share of exactly-zero returns and the longest run of them."""
    x = np.asarray(r, dtype=np.float64)
    x = x[np.isfinite(x)]
    z = (x == 0).astype(np.int8)
    if not z.size:
        return {"share": 0.0, "longest_run": 0}
    edges = np.diff(np.concatenate(([0], z, [0])))
    runs = np.flatnonzero(edges == -1) - np.flatnonzero(edges == 1)
    return {"share": float(z.mean()), "longest_run": int(runs.max()) if runs.size else 0}


def check_ties(r: np.ndarray) -> tuple[bool, str]:
    """Whether the physics measures can be read on these returns, and why not."""
    zr = zero_returns(r)
    if zr["share"] > ZERO_LIMIT:
        return False, (f"{zr['share']:.1%} of log returns are exactly zero (longest run "
                       f"{zr['longest_run']} bars): flat filler bars or a coarse price grid "
                       f"make ordinal, small-distance and negative-moment measures unreliable; "
                       f"the limit is {ZERO_LIMIT:.0%}")
    return True, ""


def tail(x: np.ndarray, rows: int) -> np.ndarray:
    """The most recent ``rows`` finite values."""
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    return x[-rows:]


def surrogate_p(observed: float, null: list[float], *, lower: bool = False) -> float:
    """Rank p-value of ``observed`` among surrogate values (larger is more
    extreme unless ``lower``)."""
    from research.infinity.mathlab import null_p

    if not np.isfinite(observed):
        return 1.0
    if lower:
        return null_p(-observed, [-v for v in null])
    return null_p(observed, null)


def z_score(observed: float, null: list[float]) -> float | None:
    v = np.array([u for u in null if np.isfinite(u)], dtype=np.float64)
    if v.size < 3 or not v.std() > 0 or not np.isfinite(observed):
        return None
    return float((observed - v.mean()) / v.std())


# ------------------------------------------------------------ template tests
# Each M14 physics template tests one claim on the training and the test
# split separately, each against its own surrogates. ``wrong_side`` says the
# value lies on the side of the surrogate median opposite to the claim.
CLAIMS = ("multifractality", "nonlinear_dependence", "entropy_deficit", "low_dim_chaos")


def _median(v: list[float]) -> float:
    a = np.array([u for u in v if np.isfinite(u)], dtype=np.float64)
    return float(np.median(a)) if a.size else float("nan")


def _bds_stat(x: np.ndarray) -> float:
    w = bds(x, max_dim=3)["W"]
    vals = [abs(w[k]) for k in ("2", "3") if k in w and np.isfinite(w[k])]
    return float(np.mean(vals)) if len(vals) == 2 else float("nan")


def split_test(claim: str, x: np.ndarray, rng: np.random.Generator, runs: int) -> dict[str, Any]:
    """One claim on one split of log returns ``x``."""
    if claim == "multifractality":
        # Kantelhardt et al. (2002): shuffling keeps the value distribution
        # and removes correlations; phase randomisation keeps the linear
        # correlations and removes the broad distribution. Multifractality
        # from correlations exceeds both.
        seg = tail(x, MF_ROWS)
        w = mfdfa(seg)["width"]
        sh = [mfdfa(shuffle(seg, rng))["width"] for _ in range(runs)]
        ph_ = [mfdfa(phase_randomised(seg, rng))["width"] for _ in range(runs)]
        p_sh, p_ph = surrogate_p(w, sh), surrogate_p(w, ph_)
        med = max(_median(sh), _median(ph_))
        return {"value": w, "p": max(p_sh, p_ph), "p_shuffle": p_sh, "p_phase": p_ph,
                "shuffle_median": _median(sh), "phase_median": _median(ph_),
                "z_shuffle": z_score(w, sh), "rows": int(seg.size),
                "wrong_side": bool(not w > med)}
    if claim == "nonlinear_dependence":
        seg = tail(x, BDS_ROWS)
        v = _bds_stat(seg)
        ia = [_bds_stat(iaaft(seg, rng)) for _ in range(runs)]
        med = _median(ia)
        return {"value": v, "p": surrogate_p(v, ia), "iaaft_median": med,
                "z_iaaft": z_score(v, ia), "W": bds(seg, max_dim=3)["W"], "rows": int(seg.size),
                "wrong_side": bool(not v > med)}
    if claim == "entropy_deficit":
        seg = tail(x, SCALE_ROWS)
        v = permutation_entropy(seg)
        ia = [permutation_entropy(iaaft(seg, rng)) for _ in range(runs)]
        med = _median(ia)
        return {"value": v, "p": surrogate_p(v, ia, lower=True), "iaaft_median": med,
                "z_iaaft": z_score(v, ia), "rows": int(seg.size),
                "wrong_side": bool(not v < med)}
    if claim == "low_dim_chaos":
        seg = tail(x, PAIR_ROWS)
        a = _absdiff(seg)
        lam = lyapunov(seg, _a=a)["lambda"]
        cd = correlation_dimension(seg, _a=a)
        sat = saturation(cd["D2"], cd["limit"])
        top = max(CHAOS_DIMS)
        d2 = cd["D2"][str(top)]
        out: dict[str, Any] = {"value": d2, "lambda1": lam, "D2": cd["D2"], "limit": cd["limit"],
                               "saturation": sat, "rows": int(seg.size)}
        if not (sat["saturated"] and np.isfinite(lam) and lam > 0):
            # The structural conditions already fail: the surrogates could
            # not change the verdict, so they are not run.
            return {**out, "p": 1.0, "iaaft_median": None, "z_iaaft": None,
                    "surrogates_run": 0, "wrong_side": True}
        ia = [correlation_dimension(iaaft(seg, rng), dims=(top,))["D2"][str(top)]
              for _ in range(runs)]
        med = _median(ia)
        return {**out, "p": surrogate_p(d2, ia, lower=True), "iaaft_median": med,
                "z_iaaft": z_score(d2, ia), "surrogates_run": runs,
                "wrong_side": bool(not d2 < med)}
    raise ValueError(f"unknown physics claim {claim!r}")


# ------------------------------------------------------------ profile
PROFILE_RUNS = (9, 39)


def profile(r: np.ndarray, *, surrogates: int = 19, seed: int = 0) -> dict[str, Any]:
    """Every measurement on one series of log returns, each next to its own
    surrogate null. Descriptive: it records nothing and claims nothing; the
    physics templates are the pre-specified tests. ``reading`` states only
    where the value lies relative to its surrogates."""
    lo, hi = PROFILE_RUNS
    if not lo <= surrogates <= hi:
        raise ValueError(f"surrogates must be between {lo} and {hi}")
    x = np.asarray(r, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size < 1500:
        raise ValueError("a physics profile needs at least 1500 finite returns")
    rng = np.random.default_rng(seed + 7_368_787)
    seg = tail(x, SCALE_ROWS)
    mseg = tail(x, MF_ROWS)
    pseg = tail(x, PAIR_ROWS)
    shuf = [shuffle(seg, rng) for _ in range(surrogates)]
    ia = [iaaft(seg, rng) for _ in range(surrogates)]
    pia = [iaaft(pseg, rng) for _ in range(surrogates)]
    pa = [_absdiff(s) for s in pia]
    a = _absdiff(pseg)
    top = max(CHAOS_DIMS)
    cd = correlation_dimension(pseg, _a=a)
    sat = saturation(cd["D2"], cd["limit"])
    bw = bds(pseg, max_dim=3)["W"]

    def row(name: str, value: float, null: list[float], surrogate: str, rows: int, *,
            side: str, meaning: str) -> dict[str, Any]:
        if side == "two":
            p = surrogate_p(abs(value), [abs(v) for v in null])
        else:
            p = surrogate_p(value, null, lower=side == "lower")
        med = _median(null)
        if not np.isfinite(value):
            reading = "not measurable on this series"
        elif p <= 0.05:
            reading = f"{'below' if value < med else 'above'} the {surrogate} surrogates " \
                      f"(p={p:.3g})"
        else:
            reading = f"within the {surrogate} surrogates (p={p:.3g})"
        return {"name": name, "value": value, "surrogate": surrogate, "null_median": med,
                "z": z_score(value, null), "p": p, "rows": rows, "reading": reading,
                "meaning": meaning}

    m = [
        row("dfa_alpha", dfa(seg)["alpha"], [dfa(s)["alpha"] for s in shuf], "shuffled",
            seg.size, side="two",
            meaning="DFA exponent: 0.5 uncorrelated, above persistent, below anti-persistent"),
        row("mfdfa_width", mfdfa(mseg)["width"], [mfdfa(shuffle(mseg, rng))["width"]
                                                  for _ in range(surrogates)], "shuffled",
            mseg.size, side="upper",
            meaning="multifractal width h(-3) - h(3); 0 for a monofractal"),
        row("permutation_entropy", permutation_entropy(seg),
            [permutation_entropy(s) for s in ia], "IAAFT", seg.size, side="lower",
            meaning="ordinal-pattern entropy of 4 returns, 1 = every order equally likely"),
        row("sample_entropy", sample_entropy(pseg), [sample_entropy(s) for s in pia], "IAAFT",
            pseg.size, side="lower",
            meaning="Richman-Moorman SampEn(2, 0.2 sd): lower is more regular"),
        row("bds_w2", bw.get("2", float("nan")),
            [bds(s, max_dim=2)["W"].get("2", float("nan")) for s in pia], "IAAFT", pseg.size,
            side="two", meaning="BDS statistic at m = 2: about 0 for i.i.d. data"),
        row("time_reversal", time_reversal(pseg), [time_reversal(s) for s in pia], "IAAFT",
            pseg.size, side="two",
            meaning="skewness of one-bar changes: 0 for a time-reversible process"),
        row("lyapunov_lambda1", lyapunov(pseg, _a=a)["lambda"],
            [lyapunov(s, _a=b)["lambda"] for s, b in zip(pia, pa, strict=True)], "IAAFT",
            pseg.size, side="upper",
            meaning="largest Lyapunov exponent per bar (Rosenstein); noise is positive too"),
        row(f"correlation_dimension_m{top}", cd["D2"][str(top)],
            [correlation_dimension(s, dims=(top,), _a=b)["D2"][str(top)]
             for s, b in zip(pia, pa, strict=True)], "IAAFT", pseg.size, side="lower",
            meaning=f"D2 at embedding dimension {top}; deterministic chaos is low and flat in m"),
    ]
    reliable, why = check_ties(x)
    if not reliable:
        for row_ in m:
            row_["reading"] = "not reliable on this series (see data_check)"
    for row_ in m:
        row_["reliable"] = reliable
    return {"version": VERSION, "rows_available": int(x.size), "surrogates": surrogates,
            "seed": seed, "measurements": m,
            "data_check": {**zero_returns(x), "limit": ZERO_LIMIT, "reliable": reliable,
                           "reason": why or None},
            "correlation_dimension": {"by_dimension": cd["D2"], "limit": cd["limit"],
                                      "saturation": sat},
            "note": "Descriptive measurements on the most recent returns, each read against "
                    "its own surrogates. They are not tested claims: the physics templates "
                    "in Infinity cycles are the pre-specified tests."}
