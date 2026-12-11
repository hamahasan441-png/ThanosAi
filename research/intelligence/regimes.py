"""Market regime intelligence with several independent methods.

* rule-based states: trend strength, volatility level and change, momentum
  versus mean reversion (variance ratio), breakout versus reversal
  environment, abnormal bars;
* a Gaussian hidden Markov model fitted on the training span and read with
  the forward filter only, so each posterior uses past bars;
* CUSUM change points on volatility (online, known when the alarm fires);
* rolling two-sample Kolmogorov-Smirnov tests for distribution shift;
* (M23) PELT change points (Killick, Fearnhead and Eckley 2012), a
  retrospective segmentation, and Bayesian online change-point detection
  (Adams and MacKay 2007), which is causal: each change point carries the
  bar at which it was first detected.

Each bar keeps an uncertainty: the HMM's filtered posterior and whether the
methods agree. A bar is ``uncertain`` rather than forced into a label when
the evidence is weak. Retrospective segmentation is labelled as such.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from research.discovery import stats
from research.discovery.bars import Bars
from research.discovery.evidence import forward_atr_returns
from research.discovery.features import atr, efficiency_ratio, ema, log_returns, sma, true_range
from research.intelligence.events import EventRecord, make_event

VERSION = "9.3"  # 9.3: PELT, BOCPD and the regime timeline (M23)
TREND_STATES = ("strong_bull", "weak_bull", "range", "weak_bear", "strong_bear")
ALGORITHMS = {
    "trend_state": {
        "definition": "ER20 >= 0.5 and |EMA20-EMA50| >= 1 ATR -> strong; ER20 >= 0.25 -> weak; "
        "else range; sign from EMA20-EMA50"
    },
    "volatility_state": {
        "definition": "percentile of 20-bar return std within the previous `lookback` bars: "
        "< 1/3 low, > 2/3 high"
    },
    "volatility_change": {
        "definition": "SMA5/SMA50 of true range: > 1.33 expanding, < 0.75 compressing"
    },
    "behavior": {
        "definition": "rolling variance ratio VR(5) over 200 bars with the Lo-MacKinlay z: "
        "z > 1.96 momentum, z < -1.96 mean_reverting"
    },
    "environment": {
        "definition": "last 30 resolved 20-bar breakouts (a run of same-direction breakouts "
        "counts once); held = close 5 bars later beyond the breakout close in its direction; "
        "breakout or reversal only when a one-sided binomial test against 0.5 gives p < 0.05"
    },
    "abnormal": {
        "definition": "|return| > 6 robust sigma of the previous 500 bars or range > 4 ATR"
    },
    "hmm": {
        "definition": "3-state diagonal Gaussian HMM on (return z, log 20-bar volatility), "
        "Baum-Welch on train, forward-filtered posteriors"
    },
    "cusum_volatility": {
        "definition": "two-sided CUSUM on r^2/sigma0^2 - 1 (up k=1, h=15; down k=0.5, h=10); "
        "sigma0 re-estimated from the new segment after each alarm"
    },
    "distribution_shift": {
        "definition": "two-sample KS between consecutive windows of returns every `step` bars, "
        "BH-corrected"
    },
    "pelt_volatility": {
        "definition": "PELT (Killick et al. 2012) on the level of log(r^2 + c), c = 0.1 var(r), "
        "standardised by its median absolute deviation; Gaussian mean cost, penalty 2 log n, "
        "segments of at least 30 bars. Retrospective: it reads the whole series"
    },
    "bocpd": {
        "definition": "Bayesian online change-point detection (Adams and MacKay 2007) on "
        "20-bar means of the same log-squared returns (near Gaussian; single bars are skewed "
        "and raise false alarms), robustly standardised, Normal-Inverse-Gamma prior, hazard "
        "1/50 blocks, run lengths truncated at 500 blocks; a change point is a block start that "
        "stays the start of the posterior median run for 10 blocks, at least 10 blocks after "
        "the previous one, reported with the bar at which it was first detected (the last bar "
        "of the block that showed it). In calibration, BOCPD on single iid Gaussian values "
        "reported about one false change per 3,000; on these block means, one in ten "
        "9,000-bar iid series"
    },
    "pelt_drift": {
        "definition": "PELT on returns divided by a causal EWMA volatility (lambda 0.94), "
        "demeaned; Gaussian mean cost with unit variance, penalty 2 log n, segments of at "
        "least 100 bars. Retrospective"
    },
}


def _rolling_percentile(x: np.ndarray, lookback: int, min_hist: int = 50) -> np.ndarray:
    out = np.full(len(x), np.nan)
    for i in range(len(x)):
        if not np.isfinite(x[i]):
            continue
        hist = x[max(0, i - lookback) : i + 1]
        hist = hist[np.isfinite(hist)]
        if len(hist) >= min_hist:
            out[i] = np.mean(hist <= x[i])
    return out


def variance_ratio(r: np.ndarray, q: int = 5, window: int = 200) -> tuple[np.ndarray, np.ndarray]:
    """Rolling VR(q) and its homoskedastic Lo-MacKinlay z over the trailing window."""
    r = np.nan_to_num(r)
    n = len(r)
    vr = np.full(n, np.nan)
    z = np.full(n, np.nan)
    c1 = np.concatenate(([0.0], np.cumsum(r)))
    c2 = np.concatenate(([0.0], np.cumsum(r * r)))
    qsum = np.zeros(n)
    qsum[q - 1 :] = c1[q:] - c1[:-q]
    d1 = np.concatenate(([0.0], np.cumsum(qsum)))
    d2 = np.concatenate(([0.0], np.cumsum(qsum * qsum)))
    se = np.sqrt(2 * (2 * q - 1) * (q - 1) / (3 * q * window))
    for i in range(window + q, n):
        a, b = i - window + 1, i + 1
        mean1 = (c1[b] - c1[a]) / window
        var1 = (c2[b] - c2[a]) / window - mean1 * mean1
        meanq = (d1[b] - d1[a]) / window
        varq = (d2[b] - d2[a]) / window - meanq * meanq
        if var1 > 0:
            vr[i] = varq / (q * var1)
            z[i] = (vr[i] - 1) / se
    return vr, z


def rule_states(bars: Bars, lookback: int = 500) -> dict[str, np.ndarray]:
    c = bars.close
    a = atr(bars)
    er = efficiency_ratio(c, 20)
    with np.errstate(invalid="ignore", divide="ignore"):
        slope = (ema(c, 20) - ema(c, 50)) / a
        tr = true_range(bars)
        vchg = sma(tr, 5) / sma(tr, 50)
    n = len(bars)
    trend = np.full(n, "range", dtype=object)
    sign = np.sign(np.nan_to_num(slope))
    strong = (er >= 0.5) & (np.abs(slope) >= 1.0)
    weak = (er >= 0.25) & ~strong
    trend[strong & (sign > 0)] = "strong_bull"
    trend[strong & (sign < 0)] = "strong_bear"
    trend[weak & (sign > 0)] = "weak_bull"
    trend[weak & (sign < 0)] = "weak_bear"
    trend[~np.isfinite(er)] = "unknown"
    r = log_returns(c)
    vol = np.full(n, np.nan)
    for i in range(20, n):
        vol[i] = np.std(r[i - 19 : i + 1])
    pct = _rolling_percentile(vol, lookback)
    vstate = np.where(
        ~np.isfinite(pct),
        "unknown",
        np.where(pct < 1 / 3, "low", np.where(pct > 2 / 3, "high", "normal")),
    )
    vch = np.where(
        ~np.isfinite(vchg),
        "unknown",
        np.where(vchg > 1.33, "expanding", np.where(vchg < 0.75, "compressing", "stable")),
    )
    _, vz = variance_ratio(r)
    behavior = np.where(
        ~np.isfinite(vz),
        "unknown",
        np.where(vz > 1.96, "momentum", np.where(vz < -1.96, "mean_reverting", "neutral")),
    )
    env = _environment(bars)
    abnormal = np.zeros(n, dtype=bool)
    mad = 0.0
    for i in range(50, n):
        if i % 50 == 0 or mad == 0.0:
            # Robust sigma from the previous 500 returns, refreshed every 50 bars.
            past = r[max(1, i - 500) : i]
            mad = float(np.median(np.abs(past - np.median(past))) * 1.4826)
        prev_a = a[i - 1]
        abnormal[i] = bool(
            (mad > 0 and abs(r[i]) > 6 * mad)
            or (np.isfinite(prev_a) and prev_a > 0 and bars.high[i] - bars.low[i] > 4 * prev_a)
        )
    return {
        "trend": trend,
        "volatility": vstate.astype(object),
        "volatility_change": vch.astype(object),
        "behavior": behavior.astype(object),
        "environment": env,
        "abnormal": abnormal,
        "variance_ratio_z": vz,
    }


def _binom_tail(k: int, n: int) -> float:
    """P(X >= k) for X ~ Binomial(n, 0.5)."""
    return sum(math.comb(n, x) for x in range(k, n + 1)) / 2.0**n


def _environment(
    bars: Bars, n_break: int = 20, hold: int = 5, memory: int = 30, alpha: float = 0.05
) -> np.ndarray:
    # Measuring "held" against the old extreme labels a random walk "breakout"
    # about half the time, because price that just crossed a level is usually
    # still past it. From the breakout close, continuation and reversal are
    # equally likely under a random walk, so the label is a test against 0.5.
    c, h, lo = bars.close, bars.high, bars.low
    n = len(c)
    resolved: list[tuple[int, bool]] = []  # (known index, held)
    last_dir = 0
    for i in range(n_break, n - hold):
        up = c[i] > h[i - n_break : i].max()
        dn = c[i] < lo[i - n_break : i].min()
        d = 1 if up else (-1 if dn else 0)
        if d and d != last_dir:
            resolved.append((i + hold, bool(d * (c[i + hold] - c[i]) > 0)))
        last_dir = d
    out = np.full(n, "unknown", dtype=object)
    k = 0
    window: list[bool] = []
    for j in range(n):
        while k < len(resolved) and resolved[k][0] <= j:
            window.append(resolved[k][1])
            window = window[-memory:]
            k += 1
        m = len(window)
        if m >= 10:
            held = int(sum(window))
            if _binom_tail(held, m) < alpha:
                out[j] = "breakout"
            elif _binom_tail(m - held, m) < alpha:
                out[j] = "reversal"
            else:
                out[j] = "neutral"
    return out


@dataclass
class GaussianHMM:
    n_states: int = 3
    iters: int = 60
    seed: int = 0
    means: np.ndarray = field(default_factory=lambda: np.zeros(0))
    vars_: np.ndarray = field(default_factory=lambda: np.zeros(0))
    trans: np.ndarray = field(default_factory=lambda: np.zeros(0))
    start: np.ndarray = field(default_factory=lambda: np.zeros(0))
    log_likelihood: float = float("nan")

    def _emis(self, x: np.ndarray) -> np.ndarray:
        d = x[:, None, :] - self.means[None]
        ll = -0.5 * (np.log(2 * np.pi * self.vars_)[None] + d * d / self.vars_[None]).sum(axis=2)
        return np.exp(ll - ll.max(axis=1, keepdims=True)), ll.max(axis=1)

    def fit(self, x: np.ndarray) -> GaussianHMM:
        rng = np.random.default_rng(self.seed)
        k = self.n_states
        order = np.argsort(x[:, -1])
        chunks = np.array_split(order, k)
        self.means = np.array([x[c].mean(axis=0) for c in chunks])
        self.vars_ = np.array([x[c].var(axis=0) + 1e-6 for c in chunks])
        self.trans = np.full((k, k), 0.05 / (k - 1)) + np.eye(k) * (0.95 - 0.05 / (k - 1))
        self.start = np.full(k, 1 / k)
        self.means += rng.normal(0, 1e-3, self.means.shape)
        prev = -np.inf
        for _ in range(self.iters):
            b, shift = self._emis(x)
            alpha, scale = self._forward(b)
            beta = self._backward(b, scale)
            gamma = alpha * beta
            gamma /= gamma.sum(axis=1, keepdims=True)
            xi = self.trans * (alpha[:-1].T @ (b[1:] * beta[1:] / scale[1:, None]))
            self.start = gamma[0]
            self.trans = xi / xi.sum(axis=1, keepdims=True)
            w = gamma.sum(axis=0)
            self.means = (gamma.T @ x) / w[:, None]
            self.vars_ = (
                np.array(
                    [
                        (gamma[:, s, None] * (x - self.means[s]) ** 2).sum(axis=0) / w[s]
                        for s in range(k)
                    ]
                )
                + 1e-6
            )
            ll = float(np.log(scale).sum() + shift.sum())
            if ll - prev < 1e-4:
                break
            prev = ll
        self.log_likelihood = prev
        # Order states from calm to turbulent by their volatility mean.
        idx = np.argsort(self.means[:, -1])
        self.means, self.vars_ = self.means[idx], self.vars_[idx]
        self.trans, self.start = self.trans[np.ix_(idx, idx)], self.start[idx]
        return self

    def _forward(self, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        n, k = b.shape
        alpha = np.zeros((n, k))
        scale = np.zeros(n)
        a = self.start * b[0]
        scale[0] = a.sum()
        alpha[0] = a / scale[0]
        for t in range(1, n):
            a = (alpha[t - 1] @ self.trans) * b[t]
            scale[t] = a.sum() or 1e-300
            alpha[t] = a / scale[t]
        return alpha, scale

    def _backward(self, b: np.ndarray, scale: np.ndarray) -> np.ndarray:
        n, k = b.shape
        beta = np.ones((n, k))
        for t in range(n - 2, -1, -1):
            beta[t] = (self.trans @ (b[t + 1] * beta[t + 1])) / scale[t + 1]
        return beta

    def filter(self, x: np.ndarray) -> np.ndarray:
        """Forward-filtered posteriors; a row with NaN repeats the prediction."""
        n, k = len(x), self.n_states
        post = np.full((n, k), np.nan)
        p = self.start.copy()
        for t in range(n):
            if np.isfinite(x[t]).all():
                d = x[t] - self.means
                ll = -0.5 * (np.log(2 * np.pi * self.vars_) + d * d / self.vars_).sum(axis=1)
                e = np.exp(ll - ll.max())
                p = p * e
                p = p / p.sum() if p.sum() > 0 else np.full(k, 1 / k)
                post[t] = p
            p = p @ self.trans
        return post


def hmm_features(bars: Bars) -> np.ndarray:
    r = log_returns(bars.close)
    vol = np.full(len(r), np.nan)
    for i in range(20, len(r)):
        vol[i] = np.std(r[i - 19 : i + 1])
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.column_stack([r / np.where(vol > 0, vol, np.nan), np.log(vol)])


def hmm_states(
    bars: Bars, train_end: int, n_states: int = 3, seed: int = 0, max_fit: int = 20_000
) -> dict[str, Any]:
    x = hmm_features(bars)
    ok = np.isfinite(x).all(axis=1)
    # The most recent ``max_fit`` training rows, kept contiguous for the HMM.
    fit_rows = np.flatnonzero(ok[max(0, train_end - max_fit) : train_end]) + max(
        0, train_end - max_fit
    )
    if len(fit_rows) < 200:
        return {"available": False, "reason": "fewer than 200 complete training rows"}
    mu = x[fit_rows].mean(axis=0)
    sd = x[fit_rows].std(axis=0) + 1e-12
    z = (x - mu) / sd
    model = GaussianHMM(n_states=n_states, seed=seed).fit(z[fit_rows])
    post = model.filter(z)
    names = ["calm", "normal", "turbulent"] if n_states == 3 else [f"s{i}" for i in range(n_states)]
    state = np.where(
        np.isfinite(post).all(axis=1), np.nanargmax(np.nan_to_num(post, nan=-1), axis=1), -1
    )
    return {
        "available": True,
        "posterior": post,
        "state": state,
        "names": names,
        "confidence": np.where(
            np.isfinite(post).all(axis=1), np.nan_to_num(post).max(axis=1), np.nan
        ),
        "transition": model.trans.round(4).tolist(),
        "means": model.means.round(4).tolist(),
        "log_likelihood": model.log_likelihood,
        "fit_rows": int(len(fit_rows)),
        "fit_end_index": int(train_end),
    }


def cusum_volatility(
    r: np.ndarray,
    k_up: float = 1.0,
    h_up: float = 15.0,
    k_down: float = 0.5,
    h_down: float = 10.0,
    ref: int = 200,
) -> list[dict[str, Any]]:
    """Online two-sided CUSUM on x = r^2/sigma0^2 - 1 (mean 0, variance 2 when
    nothing changes). An alarm is known at its bar; ``estimated_start`` (the
    last bar the statistic was zero) is a retrospective estimate."""
    r = np.nan_to_num(r)
    out: list[dict[str, Any]] = []
    if len(r) <= ref:
        return out
    sigma2 = float(np.var(r[:ref])) or 1e-12
    s_up = s_dn = 0.0
    start_up = start_dn = ref
    for i in range(ref, len(r)):
        x = r[i] ** 2 / sigma2 - 1
        s_up = max(0.0, s_up + x - k_up)
        s_dn = max(0.0, s_dn - x - k_down)
        if s_up == 0:
            start_up = i
        if s_dn == 0:
            start_dn = i
        if s_up > h_up or s_dn > h_down:
            up = s_up > h_up
            start = start_up if up else start_dn
            out.append({"index": i, "direction": "up" if up else "down", "estimated_start": start})
            sigma2 = float(np.var(r[start : i + 1])) or sigma2
            s_up = s_dn = 0.0
            start_up = start_dn = i
    return out


def ks_2samp(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    a, b = np.sort(a[np.isfinite(a)]), np.sort(b[np.isfinite(b)])
    if len(a) < 5 or len(b) < 5:
        return 0.0, 1.0
    allv = np.concatenate((a, b))
    d = float(
        np.max(
            np.abs(
                np.searchsorted(a, allv, "right") / len(a)
                - np.searchsorted(b, allv, "right") / len(b)
            )
        )
    )
    en = np.sqrt(len(a) * len(b) / (len(a) + len(b)))
    lam = (en + 0.12 + 0.11 / en) * d
    if lam < 0.2:
        return d, 1.0
    p = 2 * sum((-1) ** (j - 1) * np.exp(-2 * j * j * lam * lam) for j in range(1, 101))
    return d, float(min(1.0, max(0.0, p)))


def distribution_shifts(
    r: np.ndarray, window: int = 200, step: int = 50, alpha: float = 0.01
) -> list[dict[str, Any]]:
    tests = []
    for end in range(2 * window, len(r) + 1, step):
        d, p = ks_2samp(r[end - 2 * window : end - window], r[end - window : end])
        tests.append({"index": end - 1, "d": d, "p": p})
    qs = stats.benjamini_hochberg([t["p"] for t in tests]) if tests else []
    return [dict(t, q=float(q)) for t, q in zip(tests, qs, strict=True) if q < alpha]


def performance_drift(
    hits: np.ndarray, baseline: float, k: float = 0.05, h: float = 4.0
) -> int | None:
    """First index where a CUSUM on (baseline - hit) alarms: the hit rate fell."""
    s = 0.0
    for i, x in enumerate(hits):
        s = max(0.0, s + (baseline - float(x)) - k)
        if s > h:
            return i
    return None


@dataclass
class RegimeResult:
    rules: dict[str, np.ndarray]
    hmm: dict[str, Any]
    changes: list[dict[str, Any]]
    shifts: list[dict[str, Any]]
    uncertain: np.ndarray
    confidence: np.ndarray

    def label(self, i: int) -> dict[str, Any]:
        out = {
            k: (v[i].item() if isinstance(v[i], np.generic) else v[i])
            for k, v in self.rules.items()
            if k != "variance_ratio_z"
        }
        if self.hmm.get("available"):
            s = int(self.hmm["state"][i])
            out["hmm_state"] = self.hmm["names"][s] if s >= 0 else "unknown"
        out["confidence"] = (
            None if not np.isfinite(self.confidence[i]) else float(self.confidence[i])
        )
        out["uncertain"] = bool(self.uncertain[i])
        return out


def classify(
    bars: Bars, *, train_end: int | None = None, seed: int = 0, min_confidence: float = 0.6
) -> RegimeResult:
    train_end = train_end or int(len(bars) * 0.6)
    rules = rule_states(bars)
    hmm = hmm_states(bars, train_end, seed=seed)
    r = log_returns(bars.close)
    changes = cusum_volatility(r)
    shifts = distribution_shifts(r)
    n = len(bars)
    conf = hmm["confidence"] if hmm.get("available") else np.full(n, np.nan)
    uncertain = ~np.isfinite(conf) | (np.nan_to_num(conf) < min_confidence)
    if hmm.get("available"):
        # Disagreement between independent methods is also uncertainty.
        names = np.array(hmm["names"] + ["unknown"], dtype=object)[hmm["state"]]
        clash = ((names == "calm") & (rules["volatility"] == "high")) | (
            (names == "turbulent") & (rules["volatility"] == "low")
        )
        uncertain |= clash
    uncertain |= rules["trend"] == "unknown"
    return RegimeResult(rules, hmm, changes, shifts, uncertain, conf)


def _persisted_changes(labels: list[str], persist: int) -> list[tuple[str, str, int, int]]:
    """(previous, new, first bar of new, bar where it had lasted ``persist`` bars)."""
    out: list[tuple[str, str, int, int]] = []
    if not labels:
        return out
    cur, start = labels[0], 0
    for i in range(1, len(labels)):
        if labels[i] != labels[i - 1]:
            start = i
        if i - start + 1 == persist and labels[i] != cur and labels[i] != "unknown":
            out.append((cur, labels[i], start, i))
            cur = labels[i]
    return out


def _trend_class(s: str) -> str:
    return (
        "bull"
        if s.endswith("bull")
        else ("bear" if s.endswith("bear") else ("range" if s == "range" else "unknown"))
    )


def transitions(bars: Bars, res: RegimeResult, persist: int = 5) -> list[EventRecord]:
    """Regime changes that persisted ``persist`` bars; known at the last of them."""
    out: list[EventRecord] = []

    def ev(name: str, i: int, c: int, **ctx: Any) -> None:
        out.append(
            make_event(
                bars,
                name,
                "regime",
                i,
                c,
                0,
                float(bars.close[i]),
                algorithm=f"regimes.{name}",
                version=VERSION,
                invalidation="invalid if the previous regime returns within `persist` bars",
                context=ctx,
            )
        )

    for a, b, st, c in _persisted_changes([_trend_class(x) for x in res.rules["trend"]], persist):
        if a == "unknown":
            continue
        name = (
            "trend_to_range"
            if b == "range"
            else ("range_to_trend" if a == "range" else "trend_reversal")
        )
        ev(name, st, c, before=a, after=b)
    for a, b, st, c in _persisted_changes(list(res.rules["volatility_change"]), persist):
        if b in ("expanding", "compressing") and a != "unknown":
            kind = "expansion" if b == "expanding" else "compression"
            ev(f"volatility_{kind}", st, c, before=a, after=b)
    for a, b, st, c in _persisted_changes(list(res.rules["behavior"]), persist):
        if a == "momentum":
            ev("momentum_deterioration", st, c, before=a, after=b)
    for i in np.flatnonzero(res.rules["abnormal"]):
        ev("volatility_shock", int(i), int(i), range_atr=None)
    for ch in res.changes:
        ev(
            "structural_volatility_change",
            ch["estimated_start"],
            ch["index"],
            direction=ch["direction"],
            estimated_start_is_retrospective=True,
        )
    for sh in res.shifts:
        ev("distribution_shift", sh["index"], sh["index"], ks_d=sh["d"], q=sh["q"])
    return sorted(out, key=lambda e: (e.confirm, e.name))


def summary(res: RegimeResult) -> dict[str, Any]:
    n = len(res.uncertain)
    out: dict[str, Any] = {}
    for key in ("trend", "volatility", "volatility_change", "behavior", "environment"):
        vals, counts = np.unique(res.rules[key].astype(str), return_counts=True)
        out[key] = {str(v): round(float(c) / n, 4) for v, c in zip(vals, counts, strict=True)}
    out["abnormal_bars"] = int(res.rules["abnormal"].sum())
    out["uncertain_share"] = round(float(res.uncertain.mean()), 4) if n else None
    if res.hmm.get("available"):
        st = res.hmm["state"]
        out["hmm"] = {
            "states": {
                res.hmm["names"][s]: round(float(np.mean(st == s)), 4)
                for s in range(len(res.hmm["names"]))
            },
            "transition": res.hmm["transition"],
            "fit_end_index": res.hmm["fit_end_index"],
        }
    else:
        out["hmm"] = {"available": False, "reason": res.hmm.get("reason")}
    out["volatility_change_points"] = len(res.changes)
    out["distribution_shifts"] = len(res.shifts)
    return out


def transition_effects(
    bars: Bars,
    confirm_idx: np.ndarray,
    directions: np.ndarray,
    transition_events: list[EventRecord],
    *,
    horizon: int = 10,
    window: int = 50,
) -> dict[str, Any]:
    """Direction-adjusted forward move of events before, during and after
    the nearest known regime transition, versus events far from one."""
    fwd = forward_atr_returns(bars, horizon)
    known = np.array(sorted(e.confirm for e in transition_events))
    starts = {e.confirm: e.index for e in transition_events}
    groups: dict[str, list[float]] = {"before": [], "during": [], "after": [], "away": []}
    for i, d in zip(np.asarray(confirm_idx, int), np.asarray(directions, float), strict=True):
        v = d * fwd[i]
        if not np.isfinite(v):
            continue
        if not len(known):
            groups["away"].append(v)
            continue
        k = int(np.searchsorted(known, i))
        nxt = known[k] if k < len(known) else None
        prv = known[k - 1] if k > 0 else None
        if prv is not None and starts[prv] <= i <= prv:
            groups["during"].append(v)
        elif prv is not None and i - prv <= window:
            groups["after"].append(v)
        elif nxt is not None and nxt - i <= window:
            groups["before"].append(v)
        else:
            groups["away"].append(v)
    out = {
        k: {"n": len(v), "mean_forward_atr": float(np.mean(v)) if v else None}
        for k, v in groups.items()
    }
    for k in ("before", "during", "after"):
        a, b = np.array(groups[k]), np.array(groups["away"])
        if len(a) >= 10 and len(b) >= 10:
            se = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
            out[k]["p_vs_away"] = (
                stats.normal_sf_two_sided((a.mean() - b.mean()) / se) if se > 0 else 1.0
            )
    return out


# ------------------------------------------------------------ change points (M23)
def _seg_cost_mean(c1: np.ndarray, c2: np.ndarray, a: np.ndarray, b: int) -> np.ndarray:
    """Sum of squared deviations of y[a:b] from its mean, for each a."""
    n = b - a
    s1 = c1[b] - c1[a]
    return (c2[b] - c2[a]) - s1 * s1 / n


def _seg_cost_meanvar(c1: np.ndarray, c2: np.ndarray, a: np.ndarray, b: int) -> np.ndarray:
    """Twice the negative Gaussian log-likelihood (constants dropped) of
    y[a:b] at its own mean and variance."""
    n = b - a
    var = _seg_cost_mean(c1, c2, a, b) / n
    return n * np.log(np.maximum(var, 1e-12))


def pelt(
    y: np.ndarray, *, cost: str = "mean", penalty: float | None = None, min_size: int = 2
) -> dict[str, Any]:
    """Optimal segmentation by PELT (Killick, Fearnhead and Eckley 2012):
    minimise the sum of segment costs plus ``penalty`` per change point,
    pruning candidates that can never be optimal again (exact for these
    costs, K = 0). ``cost="mean"`` assumes unit variance (standardise ``y``
    first); ``"meanvar"`` fits each segment's mean and variance. Returns the
    change points (first index of each new segment) and the penalised gain
    over no change. Reference implementations: ruptures (BSD-2), changepy (MIT)."""
    y = np.asarray(y, dtype=float)
    if not np.isfinite(y).all():
        raise ValueError("pelt needs finite values")
    n = y.size
    m = max(1, int(min_size))
    if n < 2 * m:
        return {"change_points": [], "penalty": penalty, "gain": 0.0, "cost": cost, "n": n}
    if penalty is None:
        penalty = (2.0 if cost == "mean" else 3.0) * math.log(n)
    seg = {"mean": _seg_cost_mean, "meanvar": _seg_cost_meanvar}[cost]
    c1 = np.concatenate(([0.0], np.cumsum(y)))
    c2 = np.concatenate(([0.0], np.cumsum(y * y)))
    F = np.full(n + 1, np.inf)
    F[0] = -penalty
    last = np.zeros(n + 1, dtype=np.int64)
    R = np.array([0], dtype=np.int64)
    for t in range(m, n + 1):
        if t - m >= m:
            R = np.append(R, t - m)
        vals = F[R] + seg(c1, c2, R, t)
        tot = vals + penalty
        j = int(np.argmin(tot))
        F[t] = tot[j]
        last[t] = R[j]
        R = R[vals <= F[t]]
    cps = []
    t = n
    while t > 0:
        t = int(last[t])
        if t > 0:
            cps.append(t)
    cps.reverse()
    whole = float(seg(c1, c2, np.array([0]), n)[0])
    return {"change_points": cps, "penalty": float(penalty), "cost": cost, "n": n,
            "min_size": m, "gain": whole - float(F[n])}


def segment_gain(y: np.ndarray, penalty: float, min_size: int) -> float:
    """PELT's penalised cost reduction over no change (0 when no change pays)."""
    return float(pelt(y, cost="mean", penalty=penalty, min_size=min_size)["gain"])


def bocpd(
    x: np.ndarray,
    *,
    hazard: float = 1 / 250,
    max_run: int = 500,
    confirm: int = 10,
    mu0: float = 0.0,
    kappa0: float = 1.0,
    alpha0: float = 1.0,
    beta0: float = 1.0,
) -> dict[str, Any]:
    """Bayesian online change-point detection (Adams and MacKay 2007) with a
    Normal-Inverse-Gamma prior and Student-t predictive. Every quantity at
    bar t uses bars up to t only. Run lengths of ``max_run`` and more share
    one absorbing bin, which keeps the parameters of whichever of its two
    feeders (the run of ``max_run - 1`` growing, or itself) holds more
    mass; dropping that mass instead would reset every long run at
    ``max_run`` and report a change that never happened."""
    x = np.asarray(x, dtype=float)
    n = x.size
    R = max_run + 1
    p = np.zeros(R)
    p[0] = 1.0
    mu = np.full(R, mu0)
    kappa = kappa0 + np.arange(R, dtype=float)
    alpha = alpha0 + 0.5 * np.arange(R, dtype=float)
    beta = np.full(R, beta0)
    lg = np.array([math.lgamma(a + 0.5) - math.lgamma(a) for a in alpha])
    map_run = np.zeros(n, dtype=np.int64)
    cp_mass = np.zeros(n)
    for t in range(n):
        xt = x[t]
        if not np.isfinite(xt):
            map_run[t] = map_run[t - 1] + 1 if t else 0
            continue
        scale2 = beta * (kappa + 1.0) / (alpha * kappa)
        nu = 2.0 * alpha
        z = (xt - mu) ** 2 / (nu * scale2)
        logpred = lg - 0.5 * np.log(nu * math.pi * scale2) - (alpha + 0.5) * np.log1p(z)
        pred = np.exp(logpred - logpred.max())
        grow = p * pred * (1.0 - hazard)
        change = float((p * pred).sum() * hazard)
        newp = np.empty(R)
        newp[0] = change
        newp[1:] = grow[:-1]
        newp[-1] += grow[-1]
        keep_last = grow[-1] > grow[-2]
        s = newp.sum()
        p = newp / s if s > 0 else np.eye(1, R)[0]
        # Posterior parameters for each run length after seeing xt.
        mu_new = (kappa * mu + xt) / (kappa + 1.0)
        beta_new = beta + kappa * (xt - mu) ** 2 / (2.0 * (kappa + 1.0))
        last = (mu_new[-1], beta_new[-1]) if keep_last else (mu_new[-2], beta_new[-2])
        mu[1:] = mu_new[:-1]
        beta[1:] = beta_new[:-1]
        mu[-1], beta[-1] = last
        mu[0], beta[0] = mu0, beta0
        # The posterior median run length: the most probable single bin would
        # favour a new run (one concentrated bin) over an old run whose mass
        # is spread over many lengths.
        map_run[t] = int(np.searchsorted(np.cumsum(p), 0.5))
        cp_mass[t] = float(p[: min(confirm, R)].sum())
    # Run length 0 at bar t means a change after x_t: the new run starts at t + 1.
    starts = np.arange(n) - map_run + 1
    found: list[dict[str, Any]] = []
    i = 0
    while i < n:
        s0 = int(starts[i])
        j = i
        while j + 1 < n and int(starts[j + 1]) == s0:
            j += 1
        # A start that stays the median run's start for ``confirm`` bars and
        # lies at least ``confirm`` bars after the last change found (the
        # estimate wobbles by a bar or two just after a change). A run in the
        # absorbing bin has no exact start and is never one.
        if (0 < s0 and j - i + 1 >= confirm and map_run[i] < R - 1
                and (not found or s0 >= found[-1]["index"] + confirm)):
            found.append({"index": s0, "detected_at": i, "confirmed_at": i + confirm - 1})
        i = j + 1
    return {"change_points": found, "map_run_length": map_run, "short_run_mass": cp_mass,
            "hazard": hazard, "max_run": max_run, "confirm": confirm}


def log_vol_series(r: np.ndarray) -> np.ndarray:
    """log(r^2 + c), c = 0.1 var(r), centred on its median and scaled by its
    MAD: a robust volatility level whose shifts PELT and BOCPD read."""
    r = np.nan_to_num(np.asarray(r, dtype=float))
    c = 0.1 * float(np.var(r)) or 1e-18
    lv = np.log(r * r + c)
    med = float(np.median(lv))
    mad = float(np.median(np.abs(lv - med))) * 1.4826 or 1.0
    return (lv - med) / mad


def ewma_standardised(r: np.ndarray, lam: float = 0.94, warmup: int = 50) -> np.ndarray:
    """r_t divided by an EWMA volatility of r_{t-1}, r_{t-2}, ... (causal).
    Flipping the sign of any r leaves every scale unchanged. NaN for the
    first ``warmup`` bars."""
    r = np.nan_to_num(np.asarray(r, dtype=float))
    out = np.full(r.shape, np.nan)
    if r.size <= warmup:
        return out
    v = float(np.mean(r[:warmup] ** 2))
    for i in range(warmup, r.size):
        if v > 0:
            out[i] = r[i] / math.sqrt(v)
        v = lam * v + (1.0 - lam) * r[i] * r[i]
    return out


def _runs(labels: np.ndarray, min_len: int) -> list[tuple[int, int, str]]:
    """Runs of equal labels; a run shorter than ``min_len`` joins the run before it."""
    out: list[list[Any]] = []
    for i, lab in enumerate(labels.astype(str)):
        if out and out[-1][2] == lab:
            out[-1][1] = i + 1
        else:
            out.append([i, i + 1, lab])
    merged: list[list[Any]] = []
    for a, b, lab in out:
        if merged and (b - a < min_len or merged[-1][2] == lab):
            merged[-1][1] = b
        else:
            merged.append([a, b, lab])
    return [(int(a), int(b), str(lab)) for a, b, lab in merged]


def _segments(t: np.ndarray, runs: list[tuple[int, int, str]], offset: int) -> list[dict[str, Any]]:
    return [{"start": int(t[a]), "end": int(t[b - 1]), "start_index": a + offset,
             "end_index": b - 1 + offset, "bars": b - a, "state": lab} for a, b, lab in runs]


def _level_terciles(levels: list[float]) -> list[str]:
    if not levels:
        return []
    q1, q2 = np.quantile(levels, [1 / 3, 2 / 3])
    return ["low" if v <= q1 else "high" if v > q2 else "mid" for v in levels]


TIMELINE_MAX_BARS = 20_000
BOCPD_BLOCK = 20
BOCPD_HAZARD = 1 / 50


def timeline(
    bars: Bars, *, start: int = 0, end: int | None = None, train_end: int | None = None,
    seed: int = 0, max_segments: int = 400,
) -> dict[str, Any]:
    """Timestamped regime lanes for one window of bars. Causal lanes (rules,
    filtered HMM, BOCPD) say which bar each state or change was known at;
    PELT lanes read the whole window and are marked retrospective."""
    end = len(bars) if end is None else min(end, len(bars))
    if end - start > TIMELINE_MAX_BARS:
        raise ValueError(f"a timeline window holds at most {TIMELINE_MAX_BARS} bars")
    if end - start < 300:
        raise ValueError("a timeline needs at least 300 bars")
    b = bars.slice(start, end)
    n = len(b)
    min_len = max(1, n // max_segments)
    res = classify(b, train_end=train_end, seed=seed)
    lanes: dict[str, Any] = {}
    for key in ("trend", "volatility"):
        lanes[key] = {"causal": True, "kind": "states",
                      "segments": _segments(b.t, _runs(res.rules[key], min_len), start)}
    if res.hmm.get("available"):
        names = np.array(res.hmm["names"] + ["unknown"], dtype=object)[res.hmm["state"]]
        lanes["hmm"] = {"causal": True, "kind": "states", "fit_end_index":
                        res.hmm["fit_end_index"] + start,
                        "segments": _segments(b.t, _runs(names, min_len), start)}
    else:
        lanes["hmm"] = {"available": False, "reason": res.hmm.get("reason")}
    r = log_returns(b.close)
    lv = log_vol_series(r)
    pv = pelt(lv, cost="mean", min_size=30)
    bounds = [0, *pv["change_points"], n]
    rr = np.nan_to_num(r)
    vols = [float(np.std(rr[a:c])) for a, c in zip(bounds[:-1], bounds[1:], strict=True)]
    labels = _level_terciles(vols)
    lanes["pelt_volatility"] = {
        "causal": False, "kind": "segments", "penalty": pv["penalty"],
        "change_points": [{"index": c + start, "t": int(b.t[c])} for c in pv["change_points"]],
        "segments": [{"start": int(b.t[a]), "end": int(b.t[c - 1]), "start_index": a + start,
                      "end_index": c - 1 + start, "bars": c - a, "state": lab, "return_std": v}
                     for a, c, v, lab in zip(bounds[:-1], bounds[1:], vols, labels, strict=True)],
    }
    k = BOCPD_BLOCK
    nb = n // k
    xb = lv[: nb * k].reshape(nb, k).mean(axis=1)
    med = float(np.median(xb))
    xb = (xb - med) / ((float(np.median(np.abs(xb - med))) * 1.4826) or 1.0)
    bo = bocpd(xb, hazard=BOCPD_HAZARD)
    lanes["bocpd"] = {
        "causal": True, "kind": "points", "block_bars": k, "hazard_per_block": bo["hazard"],
        "confirm_blocks": bo["confirm"],
        "change_points": [{"index": c["index"] * k + start, "t": int(b.t[c["index"] * k]),
                           "detected_at_index": (c["detected_at"] + 1) * k - 1 + start,
                           "detected_at": int(b.t[(c["detected_at"] + 1) * k - 1]),
                           "delay_bars": (c["detected_at"] + 1) * k - 1 - c["index"] * k}
                          for c in bo["change_points"]],
    }
    z = ewma_standardised(r)
    ok = np.isfinite(z)
    first = int(np.argmax(ok)) if ok.any() else n
    zz = z[first:] - np.nanmean(z[first:]) if first < n else np.array([])
    pd_ = pelt(zz, cost="mean", min_size=100) if zz.size >= 200 else {"change_points": [],
                                                                      "penalty": None}
    db = [0, *pd_["change_points"], zz.size]
    lanes["pelt_drift"] = {
        "causal": False, "kind": "segments", "penalty": pd_["penalty"],
        "segments": [{"start": int(b.t[a + first]), "end": int(b.t[c - 1 + first]),
                      "start_index": a + first + start, "end_index": c - 1 + first + start,
                      "bars": c - a, "mean_z": float(np.mean(zz[a:c])),
                      "state": "up" if np.mean(zz[a:c]) > 0 else "down"}
                     for a, c in zip(db[:-1], db[1:], strict=True) if c > a],
    }
    return {
        "version": VERSION, "instrument": b.instrument, "timeframe": b.timeframe,
        "range": [start, end], "start": int(b.t[0]), "end": int(b.t[-1]), "rows": n,
        "data_hash": b.content_hash(), "lanes": lanes, "summary": summary(res),
        "algorithms": {k: ALGORITHMS[k] for k in (
            "trend_state", "volatility_state", "hmm", "pelt_volatility", "bocpd", "pelt_drift")},
        "notes": ["states and change points describe these bars; none is a forecast",
                  "PELT lanes read the whole window (retrospective); trend, volatility, HMM "
                  "and BOCPD use past bars only"],
    }
