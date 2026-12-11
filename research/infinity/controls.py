"""Adversarial controls: the verification pipeline must find what is planted
and reject what is not.

**Battery.** Synthetic bar series with known truth, each run over several
seeds through the same code that verifies real findings (``state``, the
sign verification and the magnitude relation test):

=======================  ============  ==========  ===========================
scenario                 direction     magnitude   kind
=======================  ============  ==========  ===========================
random_walk              none          none        negative control
white_noise (t, 3 dof)   none          none        negative control
colored_noise_pos        positive      (not set)   positive control (AR +0.15)
colored_noise_neg        negative      (not set)   positive control (AR -0.15)
garch                    none          present     volatility clustering only
regime_switch            none          present     Markov volatility regimes
structural_break         none          (not set)   AR +0.25 then -0.25
planted_feature          positive      (not set)   volume_rel -> next return
planted_te               positive      (not set)   volume_rel two bars earlier
shuffled_labels          none          (not set)   planted, returns permuted
time_shifted             none          (not set)   planted, feature 50 bars late
duplicate_observations   none          (not set)   5% bars duplicated
missing_intervals        positive      (not set)   planted, 5% bars removed
nonstationary            none          (not set)   variance x5 over the sample
=======================  ============  ==========  ===========================

Pass rules, fixed before running:

* where the truth is "none", the number of detections must not be
  significantly above alpha (binomial upper tail p > 0.01);
* where a direction is planted, detection with the right sign must reach
  ``POWER_FLOOR`` and the wrong sign must never be reported;
* where magnitude dependence is planted, its detection must reach
  ``POWER_FLOOR``;
* corrupted data (duplicates, gaps) must be flagged by the integrity check.

Results are rates with Wilson intervals. Nothing in a synthetic run is
market evidence; the records are graded ``experimental`` at most.

**M10 scenarios** (pairs of instruments, regimes and anomalies; run through
``features`` and the same relation test):

=======================  =================================  =================
scenario                 planted truth                      required outcome
=======================  =================================  =================
xa_independent           two independent random walks       no cross-asset
                                                            finding
xa_common_shock          B is a noisy copy of A (shared     nothing beyond
                         volatility, no lead)               A's own state
xa_planted_lead          B's return leads A's by one bar    detected, positive
xa_timestamp_leak        B's labels one bar early           clock flagged
regime_planted           AR +0.3 only in the high-          regime-specific
                         volatility regime                  relation detected
regime_null              Gaussian random walk (regime       no regime-specific
                         labels carry no information)       relation
anomaly_planted          jumps followed by 10 bars of       magnitude found,
                         higher volatility                  no direction
anomaly_null             Gaussian random walk               no anomaly
                                                            finding
=======================  =================================  =================

**Candidate checks** apply the same idea to one real finding on its own data:
a placebo source (circular shift by a third), shuffled targets, and a
50-bar time shift whose dependence must be weaker than the aligned one.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from research.discovery.bars import Bars, timeframe_seconds
from research.infinity import features as fx
from research.infinity.engine import state
from research.infinity.finding import Finding, chronological, retest
from research.infinity.sign import verify_sign, wilson

POWER_FLOOR = 0.8
FPR_TAIL = 0.01
DIRECTIONAL = Finding(
    kind="relation", subject="control:logret->next_ret", target="next_ret",
    source="logret", measure="mi", lag=0,
)
PLANTED = Finding(
    kind="relation", subject="control:volume_rel->next_ret", target="next_ret",
    source="volume_rel", measure="mi", lag=0,
)
PLANTED_TE = Finding(
    kind="relation", subject="control:volume_rel->next_ret:te1", target="next_ret",
    source="volume_rel", measure="te", lag=1,
)
MAGNITUDE = Finding(
    kind="relation", subject="control:absret->next_absret", target="next_absret",
    source="absret", measure="mi", lag=0,
)


# ------------------------------------------------------------ generators
def bars_from(r: np.ndarray, volume: np.ndarray | None, seed: int, name: str) -> Bars:
    rng = np.random.default_rng(seed + 17)
    n = r.size
    c = 100.0 * np.exp(np.cumsum(r))
    o = np.concatenate(([100.0], c[:-1]))
    wig = np.abs(rng.normal(0, 0.25, n)) * (np.abs(r) + 1e-4)
    hi = np.maximum(o, c) * (1 + wig)
    lo = np.minimum(o, c) * (1 - wig)
    v = volume if volume is not None else rng.lognormal(4.6, 0.3, n)
    return Bars(
        instrument=f"SYN_{name.upper()}"[:20],
        timeframe="H1",
        # Hour-aligned (2020-09-13 00:00 UTC), as stored datasets must be.
        t=1_599_955_200 + np.arange(n, dtype=np.int64) * 3600,
        open=o,
        high=hi,
        low=lo,
        close=c,
        volume=v,
        source="synthetic",
        series="synthetic",
        meta={"scenario": name, "seed": seed},
    )


def _ar(n: int, phi: np.ndarray | float, rng: np.random.Generator, sd: float = 0.01) -> np.ndarray:
    e = rng.normal(0, sd, n)
    ph = np.broadcast_to(np.asarray(phi, dtype=float), (n,))
    r = np.zeros(n)
    for i in range(1, n):
        r[i] = ph[i] * r[i - 1] + e[i]
    return r


def _garch(n: int, rng: np.random.Generator) -> np.ndarray:
    r = np.zeros(n)
    s2 = 1e-4
    z = rng.normal(size=n)
    for i in range(1, n):
        s2 = 2e-6 + 0.1 * r[i - 1] ** 2 + 0.88 * s2
        r[i] = math.sqrt(s2) * z[i]
    return r


def _planted(n: int, rng: np.random.Generator, delay: int = 0) -> tuple[np.ndarray, np.ndarray]:
    z = rng.normal(size=n)
    volume = 100.0 * np.exp(0.4 * z)
    r = rng.normal(0, 0.01, n)
    # r[t+1+delay] gets 0.2 sd times z[t]; volume_rel at t is monotone in z[t].
    k = 1 + delay
    r[k:] += 0.002 * z[:-k]
    return r, volume


def _rebuild(b: Bars, idx: np.ndarray, name: str) -> Bars:
    return Bars(
        instrument=b.instrument, timeframe=b.timeframe, t=b.t[idx], open=b.open[idx],
        high=b.high[idx], low=b.low[idx], close=b.close[idx], volume=b.volume[idx],
        source=b.source, series=b.series, meta={**b.meta, "corruption": name},
    )


def generate(name: str, n: int, seed: int) -> Bars:
    rng = np.random.default_rng(seed)
    if name == "random_walk":
        return bars_from(rng.normal(0, 0.01, n), None, seed, name)
    if name == "white_noise":
        return bars_from(0.006 * rng.standard_t(3, n), None, seed, name)
    if name == "colored_noise_pos":
        return bars_from(_ar(n, 0.15, rng), None, seed, name)
    if name == "colored_noise_neg":
        return bars_from(_ar(n, -0.15, rng), None, seed, name)
    if name == "garch":
        return bars_from(_garch(n, rng), None, seed, name)
    if name == "regime_switch":
        state_, sd = 0, np.empty(n)
        for i in range(n):
            if rng.random() < 0.01:
                state_ = 1 - state_
            sd[i] = 0.005 if state_ == 0 else 0.02
        return bars_from(rng.normal(0, 1, n) * sd, None, seed, name)
    if name == "structural_break":
        phi = np.where(np.arange(n) < n // 2, 0.25, -0.25)
        return bars_from(_ar(n, phi, rng), None, seed, name)
    if name == "planted_feature":
        r, v = _planted(n, rng)
        return bars_from(r, v, seed, name)
    if name == "planted_te":
        r, v = _planted(n, rng, delay=1)
        return bars_from(r, v, seed, name)
    if name == "shuffled_labels":
        r, v = _planted(n, rng)
        return bars_from(rng.permutation(r), v, seed, name)
    if name == "time_shifted":
        r, v = _planted(n, rng)
        return bars_from(r, np.roll(v, 50), seed, name)
    if name == "duplicate_observations":
        b = bars_from(rng.normal(0, 0.01, n), None, seed, name)
        dup = np.sort(rng.choice(n, size=n // 20, replace=False))
        idx = np.sort(np.concatenate((np.arange(n), dup)), kind="mergesort")
        return _rebuild(b, idx, name)
    if name == "missing_intervals":
        r, v = _planted(n, rng)
        b = bars_from(r, v, seed, name)
        keep = np.ones(n, dtype=bool)
        while (~keep).sum() < n * 0.05:
            a = int(rng.integers(0, n - 24))
            keep[a : a + 24] = False
        return _rebuild(b, np.flatnonzero(keep), name)
    if name == "nonstationary":
        sd = 0.004 * (1 + 4 * np.arange(n) / n)
        return bars_from(rng.normal(0, 1, n) * sd, None, seed, name)
    raise ValueError(f"unknown scenario {name!r}")


# truth: direction ("positive"/"negative"/None), magnitude (True/False/None
# = not scored), integrity flag expected, finding used for direction
def _sc(direction: str | None, magnitude: bool | None, integrity: bool,
        finding: Finding) -> dict[str, Any]:
    return {"direction": direction, "magnitude": magnitude, "integrity": integrity,
            "finding": finding}


SCENARIOS: dict[str, dict[str, Any]] = {
    "random_walk": _sc(None, False, False, DIRECTIONAL),
    "white_noise": _sc(None, False, False, DIRECTIONAL),
    "colored_noise_pos": _sc("positive", None, False, DIRECTIONAL),
    "colored_noise_neg": _sc("negative", None, False, DIRECTIONAL),
    "garch": _sc(None, True, False, DIRECTIONAL),
    "regime_switch": _sc(None, True, False, DIRECTIONAL),
    "structural_break": _sc(None, None, False, DIRECTIONAL),
    "planted_feature": _sc("positive", None, False, PLANTED),
    "planted_te": _sc("positive", None, False, PLANTED_TE),
    "shuffled_labels": _sc(None, None, False, PLANTED),
    "time_shifted": _sc(None, None, False, PLANTED),
    "duplicate_observations": _sc(None, None, True, DIRECTIONAL),
    "missing_intervals": _sc("positive", None, True, PLANTED),
    "nonstationary": _sc(None, None, False, DIRECTIONAL),
}


# ---------------------------------------------------------- M10 scenarios
def _pair(r_a: np.ndarray, r_b: np.ndarray, seed: int, name: str) -> tuple[Bars, Bars]:
    a = bars_from(r_a, None, seed, name)
    b = bars_from(r_b, None, seed + 1, name)
    a.instrument, b.instrument = "SYN_A", "SYN_B"
    return a, b


def _switching(n: int, rng: np.random.Generator) -> np.ndarray:
    """Persistent two-state volatility regime (1 = high), switching w.p. 1%."""
    st_, out = 0, np.empty(n, dtype=np.int64)
    for i in range(n):
        if rng.random() < 0.01:
            st_ = 1 - st_
        out[i] = st_
    return out


def generate_m10(name: str, n: int, seed: int) -> tuple[Bars, Bars | None]:
    rng = np.random.default_rng(seed)
    if name == "xa_independent":
        return _pair(rng.normal(0, 0.01, n), rng.normal(0, 0.01, n), seed, name)
    if name == "xa_common_shock":
        common = _garch(n, rng)
        sd = float(np.std(common))
        return _pair(common + rng.normal(0, 0.2 * sd, n), common + rng.normal(0, 0.2 * sd, n),
                     seed, name)
    if name == "xa_planted_lead":
        rb = rng.normal(0, 0.01, n)
        ra = 0.6 * rb + rng.normal(0, 0.008, n)
        ra[1:] += 0.3 * rb[:-1]
        return _pair(ra, rb, seed, name)
    if name == "xa_timestamp_leak":
        ra = rng.normal(0, 0.01, n)
        rb = 0.8 * ra + rng.normal(0, 0.006, n)
        # B's bar labelled t carries the move of bar t+1.
        return _pair(ra, np.concatenate((rb[1:], [0.0])), seed, name)
    if name == "regime_planted":
        regime = _switching(n, rng)
        sd = np.where(regime == 1, 0.02, 0.005)
        e = rng.normal(0, 1, n) * sd
        r = np.zeros(n)
        for i in range(1, n):
            r[i] = (0.3 * r[i - 1] if regime[i - 1] == 1 else 0.0) + e[i]
        return bars_from(r, None, seed, name), None
    if name == "regime_null":
        return bars_from(rng.normal(0, 0.01, n), None, seed, name), None
    if name == "anomaly_planted":
        r = rng.normal(0, 0.006, n)
        boost = np.zeros(n)
        for j in np.flatnonzero(rng.random(n) < 0.01):
            r[j] += rng.choice([-1, 1]) * 0.05
            boost[j + 1 : j + 11] = 1.0
        r *= 1 + 2.0 * boost
        return bars_from(r, None, seed, name), None
    if name == "anomaly_null":
        return bars_from(rng.normal(0, 0.01, n), None, seed, name), None
    raise ValueError(f"unknown scenario {name!r}")


M10_SCENARIOS: dict[str, dict[str, Any]] = {
    "xa_independent": {"kind": "cross_asset", "truth": "none"},
    "xa_common_shock": {"kind": "cross_asset", "truth": "nothing beyond own"},
    "xa_planted_lead": {"kind": "cross_asset", "truth": "positive lead"},
    "xa_timestamp_leak": {"kind": "cross_asset", "truth": "clock offset"},
    "regime_planted": {"kind": "regime", "truth": "regime-specific relation"},
    "regime_null": {"kind": "regime", "truth": "none"},
    "anomaly_planted": {"kind": "anomaly", "truth": "magnitude only"},
    "anomaly_null": {"kind": "anomaly", "truth": "none"},
}


# ------------------------------------------------------------ M14 templates
def _fgn(n: int, hurst: float, rng: np.random.Generator) -> np.ndarray:
    """Fractional Gaussian noise (Davies-Harte), unit variance."""
    k = np.arange(n + 1, dtype=float)
    g = 0.5 * ((k + 1) ** (2 * hurst) - 2 * k ** (2 * hurst) + np.abs(k - 1) ** (2 * hurst))
    row = np.concatenate([g, g[-2:0:-1]])
    lam = np.clip(np.fft.fft(row).real, 0.0, None)
    m = row.size
    w = rng.normal(size=m) + 1j * rng.normal(size=m)
    return np.fft.fft(np.sqrt(lam / (2 * m)) * w)[:n].real


def _snap_levels(b: Bars, rng: np.random.Generator, share: float = 0.5) -> Bars:
    from research.infinity.templates import step_for

    step = step_for(float(np.median(b.close[: int(b.close.size * 0.6)])))
    hi, lo = b.high.copy(), b.low.copy()
    up = np.ceil(hi / step) * step
    down = np.floor(lo / step) * step
    snap_hi = ((up - hi) < 0.15 * step) & (rng.random(hi.size) < share)
    snap_lo = ((lo - down) < 0.15 * step) & (rng.random(lo.size) < share)
    hi[snap_hi] = up[snap_hi]
    lo[snap_lo] = down[snap_lo]
    return Bars(instrument=b.instrument, timeframe=b.timeframe, t=b.t, open=b.open, high=hi,
                low=lo, close=b.close, volume=b.volume, source=b.source, series=b.series,
                meta=b.meta)


def generate_m14(name: str, n: int, seed: int) -> Bars:
    rng = np.random.default_rng(seed)
    if name in ("tpl_random_walk", "tpl_gaussian_iid"):
        return bars_from(rng.normal(0, 0.01, n), None, seed, name)
    if name == "tpl_ou_volatility":
        # Stochastic volatility: log variance follows a discrete OU process.
        h = np.zeros(n)
        eta = rng.normal(0, 0.25, n)
        for i in range(1, n):
            h[i] = 0.95 * h[i - 1] + eta[i]
        return bars_from(0.008 * np.exp(h / 2) * rng.normal(size=n), None, seed, name)
    if name == "tpl_fgn_persistent":
        return bars_from(0.01 * _fgn(n, 0.7, rng), None, seed, name)
    if name == "tpl_hawkes":
        r = rng.normal(0, 0.006, n)
        mult = np.ones(n)
        for j in np.flatnonzero(rng.random(n) < 0.005):
            r[j] += rng.choice([-1, 1]) * 0.05
            tail = np.arange(1, min(100, n - j - 1) + 1)
            mult[j + tail] += 3.0 / (tail + 1.0)
        return bars_from(r * mult, None, seed, name)
    if name in ("tpl_feedback", "tpl_pi_feedback"):
        kp, ki = (0.08, 0.0) if name == "tpl_feedback" else (0.03, 0.006)
        e = rng.normal(0, 0.01, n)
        x = np.zeros(n)
        r = np.zeros(n)
        devs = np.zeros(n)
        for i in range(1, n):
            # The error at bar i - 1, as the template measures it (close vs SMA20).
            if i >= 20:
                devs[i - 1] = x[i - 1] - np.log(np.mean(np.exp(x[i - 20:i])))
            integ = devs[max(0, i - 20):i].sum() if i >= 39 else 0.0
            r[i] = -kp * devs[i - 1] - ki * integ + e[i]
            x[i] = x[i - 1] + r[i]
        return bars_from(r, None, seed, name)
    if name == "tpl_round_levels":
        return _snap_levels(bars_from(rng.normal(0, 0.01, n), None, seed, name), rng)
    if name == "tpl_student_t":
        return bars_from(0.006 * rng.standard_t(3, n), None, seed, name)
    if name == "tpl_spread":
        r = rng.normal(0, 0.01, n)
        b = bars_from(r, None, seed, name)
        a = np.abs(np.concatenate(([0.0], r[:-1])))
        sp = b.close * (2e-4 + 0.02 * a) * np.exp(rng.normal(0, 0.1, n))
        return Bars(instrument=b.instrument, timeframe=b.timeframe, t=b.t, open=b.open,
                    high=b.high, low=b.low, close=b.close, volume=b.volume, spread=sp,
                    source=b.source, series=b.series, meta=b.meta)
    if name in PHYSICS_GENERATORS:
        return bars_from(PHYSICS_GENERATORS[name](n, rng), None, seed, name)
    if name in ("tpl_kyle", "tpl_flow_independent"):
        return _flow_bars(n, rng, seed, name, impact=0.004 if name == "tpl_kyle" else 0.0)
    if name == "tpl_drift_regimes":
        return bars_from(_drift_regimes(n, rng), None, seed, name)
    if name == "tpl_garch_drift":
        return bars_from(_garch_t5(n, rng), None, seed, name)
    if name == "tpl_ar1_drift":
        return bars_from(_ar1(n, rng), None, seed, name)
    raise ValueError(f"unknown scenario {name!r}")


# M23 scenarios: order flow with and without price impact; drift regimes.
def _flow_bars(n: int, rng: np.random.Generator, seed: int, name: str, impact: float) -> Bars:
    """Bars with taker-buy volume. The buy fraction is persistent (AR(1)
    around 0.5); with ``impact`` > 0 the bar's return is impact times the
    net buying in median-volume units plus noise (Kyle 1985); with 0 the
    flow is independent of returns."""
    v = rng.lognormal(4.6, 0.4, n)
    dev = np.zeros(n)
    e = rng.normal(0, 0.08, n)
    for i in range(1, n):
        dev[i] = 0.3 * dev[i - 1] + e[i]
    buy = np.clip(0.5 + dev, 0.02, 0.98) * v
    q = (2.0 * buy - v) / float(np.median(v))
    r = impact * q + rng.normal(0, 0.006, n)
    b = bars_from(r, v, seed, name)
    return Bars(instrument=b.instrument, timeframe=b.timeframe, t=b.t, open=b.open,
                high=b.high, low=b.low, close=b.close, volume=b.volume, source=b.source,
                series=b.series, meta=b.meta, buy_volume=buy)


def _drift_regimes(n: int, rng: np.random.Generator) -> np.ndarray:
    """Gaussian returns whose mean switches between +-0.25 sd in segments of
    400-1500 bars (a two-state drift regime)."""
    mu = np.empty(n)
    i, sign = 0, 1.0
    while i < n:
        k = int(rng.integers(400, 1500))
        mu[i:i + k] = sign * 0.25 * 0.008
        sign = -sign
        i += k
    return mu + rng.normal(0, 0.008, n)


# M21 physics scenarios: known systems with and without the claimed structure.
def _cascade(n: int, rng: np.random.Generator, p: float = 0.3) -> np.ndarray:
    """Returns whose variance is a binomial multiplicative cascade
    (Meneveau and Sreenivasan 1987): multifractal volatility."""
    mu = np.ones(1)
    while mu.size < n:
        left = rng.random(mu.size) < 0.5
        w = np.where(left, 2 * p, 2 * (1 - p))
        mu = np.column_stack([mu * w, mu * (2 - w)]).ravel()
    return 0.01 * np.sqrt(mu[:n]) * rng.normal(size=n)


def _garch_t5(n: int, rng: np.random.Generator) -> np.ndarray:
    """GARCH(1, 1) with Student t(5) innovations: volatility clustering.
    (Not ``_garch``: that name is the M9 scenario generator above.)"""
    x = np.zeros(n)
    s2 = 1e-5 / (1 - 0.1 - 0.85)
    z = rng.standard_t(5, n) / np.sqrt(5 / 3)
    for i in range(n):
        x[i] = np.sqrt(s2) * z[i]
        s2 = 1e-5 + 0.1 * x[i] ** 2 + 0.85 * s2
    return x


def _logistic(n: int, rng: np.random.Generator) -> np.ndarray:
    """The logistic map at r = 4 (fully chaotic), demeaned and scaled."""
    x = np.empty(n)
    x[0] = rng.uniform(0.1, 0.9)
    for i in range(1, n):
        x[i] = 4.0 * x[i - 1] * (1.0 - x[i - 1])
    return 0.01 * (x - 0.5)


def _henon(n: int, rng: np.random.Generator) -> np.ndarray:
    """The x coordinate of the Henon map (a = 1.4, b = 0.3; D2 about 1.21)."""
    x, y = rng.uniform(-0.1, 0.1), 0.0
    out = np.empty(n + 500)
    for i in range(out.size):
        x, y = 1.0 - 1.4 * x * x + y, 0.3 * x
        out[i] = x
    v = out[500:]
    return 0.01 * (v - v.mean())


def _ar1(n: int, rng: np.random.Generator) -> np.ndarray:
    """A linear Gaussian AR(1), phi = 0.5: the IAAFT null is true."""
    e = rng.normal(0, 0.01, n)
    x = np.zeros(n)
    for i in range(1, n):
        x[i] = 0.5 * x[i - 1] + e[i]
    return x


PHYSICS_GENERATORS = {"tpl_cascade": _cascade, "tpl_garch": _garch_t5,
                      "tpl_logistic": _logistic, "tpl_henon": _henon, "tpl_ar1_gauss": _ar1}


# Which template each scenario plants ("power") or must stay quiet for.
M14_SCENARIOS: dict[str, dict[str, Any]] = {
    "tpl_random_walk": {"kind": "template", "truth": "none", "quiet": "all"},
    "tpl_ou_volatility": {"kind": "template", "truth": "persistent volatility",
                          "power": "physics.ou_volatility"},
    "tpl_fgn_persistent": {"kind": "template", "truth": "H = 0.7",
                           "power": "physics.anomalous_diffusion"},
    "tpl_hawkes": {"kind": "template", "truth": "aftershock decay",
                   "power": "physics.omori_aftershocks"},
    "tpl_feedback": {"kind": "template", "truth": "proportional feedback, Kp = 0.08",
                     "power": "control.p_feedback"},
    "tpl_pi_feedback": {"kind": "template", "truth": "PI feedback, Kp = 0.03, Ki = 0.006",
                        "power": "control.pi_feedback"},
    "tpl_round_levels": {"kind": "template", "truth": "highs and lows snapped to round levels",
                         "power": "game_theory.focal_points"},
    "tpl_gaussian_iid": {"kind": "template", "truth": "Gaussian tails",
                         "quiet": "physics.power_law_tail"},
    "tpl_student_t": {"kind": "template", "truth": "Student t(3) tails",
                      "power": "physics.power_law_tail"},
    "tpl_spread": {"kind": "template", "truth": "spread widens after large moves",
                   "power": "game_theory.glosten_milgrom"},
    "tpl_cascade": {"kind": "template", "truth": "binomial cascade volatility (multifractal)",
                    "power": "physics.multifractality", "min_rows": 20000},
    "tpl_garch": {"kind": "template", "truth": "GARCH(1, 1) volatility clustering",
                  "power": "physics.nonlinear_dependence"},
    "tpl_logistic": {"kind": "template", "truth": "logistic map, r = 4 (forbidden patterns)",
                     "power": "physics.entropy_deficit"},
    "tpl_henon": {"kind": "template", "truth": "Henon map (D2 about 1.21, lambda1 about 0.42)",
                  "power": "physics.low_dim_chaos"},
    "tpl_ar1_gauss": {"kind": "template", "truth": "linear Gaussian AR(1), phi = 0.5",
                      "quiet": "physics", "min_rows": 20000},
    "tpl_kyle": {"kind": "template", "truth": "return = 0.004 x net taker buying + noise",
                 "power": "game_theory.kyle_lambda"},
    "tpl_flow_independent": {"kind": "template", "truth": "taker flow independent of returns",
                             "quiet": "game_theory.kyle_lambda"},
    "tpl_drift_regimes": {"kind": "structural_break",
                          "truth": "mean switches between +-0.25 sd every 400-1500 bars",
                          "power": "statistics.drift_regimes"},
    "tpl_garch_drift": {"kind": "structural_break",
                        "truth": "GARCH(1, 1) volatility clustering, no drift",
                        "quiet": "statistics.drift_regimes"},
    "tpl_ar1_drift": {"kind": "structural_break", "truth": "Gaussian AR(1), phi = 0.5, no drift",
                      "quiet": "statistics.drift_regimes"},
}
ALL_SCENARIOS = (*SCENARIOS, *M10_SCENARIOS, *M14_SCENARIOS)


def _m14_run(name: str, n: int, seed: int, alpha: float, null_runs: int) -> dict[str, Any]:
    from research.infinity import templates as tp

    b = generate_m14(name, n, seed)
    st = state(b)
    truth = M14_SCENARIOS[name]
    ids = [truth["power"]] if "power" in truth else (
        [i for i in tp.ORDER if tp.get(i).testable(b)[0]] if truth["quiet"] == "all"
        else [i for i in tp.ORDER if tp.get(i).family == "physics" and tp.get(i).testable(b)[0]]
        if truth["quiet"] == "physics" else [truth["quiet"]])
    out: dict[str, Any] = {"seed": seed}
    for i in ids:
        res = tp.run(i, st, b, alpha=alpha, null_runs=null_runs, seed=seed)
        out[i] = res["status"] == "statistically_interesting"
        if i == "physics.anomalous_diffusion":
            out[f"{i}:persistent"] = bool((res.get("parameters") or {}).get("H_train", 0) > 0.5)
    return out


def run_m14_scenario(name: str, *, seeds: int = 10, n: int = 6000, alpha: float = 0.05,
                     permutations: int = 99, base_seed: int = 0) -> dict[str, Any]:
    started = time.monotonic()
    truth = M14_SCENARIOS[name]
    # A template that needs long series is calibrated at the length it needs.
    n = max(n, int(truth.get("min_rows", 0)))
    rows = [_m14_run(name, n, base_seed + 1000 * s + 11, alpha, permutations)
            for s in range(seeds)]
    k = len(rows)
    checks: dict[str, Any] = {}
    if "power" in truth:
        tid = truth["power"]
        hits = sum(bool(r.get(tid)) and r.get(f"{tid}:persistent", True) for r in rows)
        checks[f"{tid}_power"] = _rate_check(hits, k, power=True, alpha=alpha)
    else:
        ids = sorted({key for r in rows for key in r if key != "seed" and ":" not in key})
        for tid in ids:
            checks[f"{tid}_false_positive"] = _rate_check(
                sum(bool(r.get(tid)) for r in rows), k, power=False, alpha=alpha)
    return {
        "scenario": name,
        "truth": truth,
        "seeds": k,
        "rows_per_series": n,
        "checks": checks,
        "passed": all(c["passed"] for c in checks.values()),
        "runs": rows,
        "seconds": round(time.monotonic() - started, 2),
    }


def _rel(x: np.ndarray, y: np.ndarray, fit: np.ndarray, test: slice, *, permutations: int,
         alpha: float, seed: int) -> dict[str, Any]:
    from research.infinity.finding import relation_test

    return relation_test(x, y, measure="mi", lag=0, bins=6, fit=fit, test=test,
                         permutations=permutations, alpha=alpha, seed=seed)


def _m10_run(name: str, n: int, seed: int, alpha: float, permutations: int) -> dict[str, Any]:
    a, b = generate_m10(name, n, seed)
    kind = M10_SCENARIOS[name]["kind"]
    common = {"permutations": permutations, "alpha": alpha, "seed": seed}
    if kind == "cross_asset":
        assert b is not None
        bl = fx.Builder([fx.cross_spec("b@1", b.instrument, v) for v in ("logret", "absret")],
                        {"b@1": b})
        st = bl(a)
        fit, test = chronological(st["rows"])
        clock = fx.clock_check(a, b)
        out: dict[str, Any] = {"seed": seed, "clock_flagged": clock["flagged"]}
        for tag, src, tgt in (("direction", "logret", "next_ret"),
                              ("magnitude", "absret", "next_absret")):
            x = st["info_features"][f"xa.{b.instrument}.{src}"]
            y = st["targets"][tgt].values
            r = _rel(x, y, fit, test, **common)
            bo = fx.beyond_own(x, st["info_features"][src], y, measure="mi", lag=0, bins=6,
                               fit=fit, test=test, **common)
            from research.infinity.sign import spearman

            rho = spearman(x[test], y[test])
            out[tag] = bool(r["status"] == "supported" and bo["passed"] and not clock["flagged"])
            out[f"{tag}_sign"] = int(np.sign(rho)) if np.isfinite(rho) else 0
        return out
    if kind == "regime":
        bl = fx.Builder([fx.regime_spec("vol")])
        st = bl(a)
        fit, test = chronological(st["rows"])
        codes = st["info_features"]["regime.vol"]
        hi = fx.RULE_LEVELS["vol"][1].index("high")
        x, y = st["info_features"]["logret"], st["targets"]["next_ret"].values
        r = _rel(x, np.where(codes == hi, y, np.nan), fit, test, **common)
        het = fx.heterogeneity(x, y, codes, hi, bins=6, fit=fit, test=test,
                               permutations=permutations, seed=seed,
                               scale=st["info_features"]["rv20"])
        hp = het.get("p")
        ok = bool(r["status"] == "supported" and hp is not None and np.isfinite(hp)
                  and hp <= alpha and (het.get("difference_nats") or 0) > 0)
        return {"seed": seed, "regime_specific": ok}
    bl = fx.Builder([fx.anomaly_spec("abs_ret_z")])
    st = bl(a)
    fit, test = chronological(st["rows"])
    x = st["info_features"]["anomaly.abs_ret_z"]
    mag = _rel(x, st["targets"]["next_absret"].values, fit, test, **common)
    sg = verify_sign(
        Finding(kind="relation", subject="control:anomaly", target="next_ret",
                source="anomaly.abs_ret_z", measure="mi", lag=0),
        st, a, fit=fit, test=test, alpha=alpha, permutations=permutations, seed=seed,
    )
    return {"seed": seed, "magnitude": mag["status"] == "supported",
            "direction": sg.get("direction") in ("positive", "negative")}


def _rate_check(hits: int, k: int, *, power: bool, alpha: float) -> dict[str, Any]:
    if power:
        return {"count": hits, "rate": hits / k, "ci": wilson(hits, k),
                "passed": hits / k >= POWER_FLOOR}
    p = _binom_upper(hits, k, alpha)
    return {"count": hits, "rate": hits / k, "ci": wilson(hits, k), "binomial_tail_p": p,
            "passed": p > FPR_TAIL}


def run_m10_scenario(name: str, *, seeds: int = 10, n: int = 6000, alpha: float = 0.05,
                     permutations: int = 99, base_seed: int = 0) -> dict[str, Any]:
    started = time.monotonic()
    rows = [_m10_run(name, n, base_seed + 1000 * s + 7, alpha, permutations)
            for s in range(seeds)]
    k = len(rows)

    def count(key: str, cond: Callable[[dict[str, Any]], bool] | None = None) -> int:
        return sum(bool(r.get(key)) and (cond is None or cond(r)) for r in rows)

    checks: dict[str, Any] = {}
    if name == "xa_independent":
        checks["cross_direction_false_positive"] = _rate_check(count("direction"), k,
                                                               power=False, alpha=alpha)
        checks["cross_magnitude_false_positive"] = _rate_check(count("magnitude"), k,
                                                               power=False, alpha=alpha)
    elif name == "xa_common_shock":
        checks["beyond_own_false_positive"] = _rate_check(count("magnitude"), k, power=False,
                                                          alpha=alpha)
        checks["cross_direction_false_positive"] = _rate_check(count("direction"), k,
                                                               power=False, alpha=alpha)
    elif name == "xa_planted_lead":
        right = count("direction", lambda r: r["direction_sign"] > 0)
        wrong = count("direction", lambda r: r["direction_sign"] < 0)
        checks["cross_direction_power"] = {**_rate_check(right, k, power=True, alpha=alpha),
                                           "wrong_sign": wrong}
        checks["cross_direction_power"]["passed"] &= wrong == 0
    elif name == "xa_timestamp_leak":
        checks["clock_flagged"] = _rate_check(count("clock_flagged"), k, power=True,
                                              alpha=alpha)
        checks["cross_direction_false_positive"] = _rate_check(count("direction"), k,
                                                               power=False, alpha=alpha)
    elif name == "regime_planted":
        checks["regime_specific_power"] = _rate_check(count("regime_specific"), k, power=True,
                                                      alpha=alpha)
    elif name == "regime_null":
        checks["regime_specific_false_positive"] = _rate_check(count("regime_specific"), k,
                                                               power=False, alpha=alpha)
    elif name == "anomaly_planted":
        checks["magnitude_power"] = _rate_check(count("magnitude"), k, power=True, alpha=alpha)
        checks["direction_false_positive"] = _rate_check(count("direction"), k, power=False,
                                                         alpha=alpha)
    else:
        checks["magnitude_false_positive"] = _rate_check(count("magnitude"), k, power=False,
                                                         alpha=alpha)
    return {
        "scenario": name,
        "truth": M10_SCENARIOS[name],
        "seeds": k,
        "rows_per_series": n,
        "checks": checks,
        "passed": all(c["passed"] for c in checks.values()),
        "runs": rows,
        "seconds": round(time.monotonic() - started, 2),
    }


# ------------------------------------------------------------- integrity
def integrity(bars: Bars) -> dict[str, Any]:
    """Structural checks on a bar series before any test is trusted."""
    t = bars.t
    n = len(bars)
    d = np.diff(t) if n > 1 else np.array([], dtype=np.int64)
    step = timeframe_seconds(bars.timeframe)
    prices = np.vstack([bars.open, bars.high, bars.low, bars.close])
    ohlc_bad = int(
        (
            (bars.high < np.maximum(bars.open, bars.close) - 1e-12)
            | (bars.low > np.minimum(bars.open, bars.close) + 1e-12)
        ).sum()
    )
    out = {
        "rows": n,
        "duplicate_or_unordered_timestamps": int((d <= 0).sum()),
        "gaps": int((d > step).sum()),
        "gap_share": float((d > step).mean()) if d.size else 0.0,
        "non_finite_prices": int((~np.isfinite(prices)).sum()),
        "non_positive_prices": int((prices <= 0).sum()),
        "ohlc_inconsistent": ohlc_bad,
    }
    flags = [k for k in ("duplicate_or_unordered_timestamps", "non_finite_prices",
                         "non_positive_prices", "ohlc_inconsistent") if out[k]]
    out["flags"] = flags + (["gaps"] if out["gaps"] else [])
    out["passed"] = not flags
    return out


# -------------------------------------------------------------- battery
def _binom_upper(k: int, n: int, p: float) -> float:
    return float(sum(math.comb(n, j) * p**j * (1 - p) ** (n - j) for j in range(k, n + 1)))


def run_scenario(
    name: str,
    *,
    seeds: int = 10,
    n: int = 6000,
    alpha: float = 0.05,
    permutations: int = 99,
    base_seed: int = 0,
) -> dict[str, Any]:
    if name in M10_SCENARIOS:
        return run_m10_scenario(name, seeds=seeds, n=n, alpha=alpha,
                                permutations=permutations, base_seed=base_seed)
    if name in M14_SCENARIOS:
        return run_m14_scenario(name, seeds=seeds, n=n, alpha=alpha,
                                permutations=permutations, base_seed=base_seed)
    truth = SCENARIOS[name]
    started = time.monotonic()
    rows = []
    for s in range(seeds):
        seed = base_seed + 1000 * s + 7
        b = generate(name, n, seed)
        integ = integrity(b)
        st = state(b)
        fit, test = chronological(st["rows"])
        sg = verify_sign(
            truth["finding"], st, b, fit=fit, test=test, alpha=alpha,
            permutations=permutations, seed=seed,
        )
        mag = retest(MAGNITUDE, st, fit=fit, test=test, permutations=permutations,
                     alpha=alpha, seed=seed)
        rows.append(
            {
                "seed": seed,
                "direction": sg.get("direction"),
                "magnitude": mag["status"] == "supported",
                "integrity_flags": integ["flags"],
            }
        )
    k = len(rows)
    found_dir = [r for r in rows if r["direction"] in ("positive", "negative")]
    correct = [r for r in found_dir if r["direction"] == truth["direction"]]
    wrong = [r for r in found_dir if truth["direction"] and r["direction"] != truth["direction"]]
    mag_hits = sum(r["magnitude"] for r in rows)
    integ_hits = sum(bool(r["integrity_flags"]) for r in rows)
    checks: dict[str, Any] = {}
    if truth["direction"] is None:
        p = _binom_upper(len(found_dir), k, alpha)
        checks["direction_false_positive"] = {
            "count": len(found_dir), "rate": len(found_dir) / k, "ci": wilson(len(found_dir), k),
            "binomial_tail_p": p, "passed": p > FPR_TAIL,
        }
    else:
        checks["direction_power"] = {
            "count": len(correct), "rate": len(correct) / k, "ci": wilson(len(correct), k),
            "wrong_sign": len(wrong),
            "passed": len(correct) / k >= POWER_FLOOR and not wrong,
        }
    if truth["magnitude"] is True:
        checks["magnitude_power"] = {
            "count": mag_hits, "rate": mag_hits / k, "ci": wilson(mag_hits, k),
            "passed": mag_hits / k >= POWER_FLOOR,
        }
    elif truth["magnitude"] is False:
        p = _binom_upper(mag_hits, k, alpha)
        checks["magnitude_false_positive"] = {
            "count": mag_hits, "rate": mag_hits / k, "ci": wilson(mag_hits, k),
            "binomial_tail_p": p, "passed": p > FPR_TAIL,
        }
    if truth["integrity"]:
        checks["integrity_flagged"] = {"count": integ_hits, "rate": integ_hits / k,
                                       "passed": integ_hits == k}
    return {
        "scenario": name,
        "truth": {k2: v for k2, v in truth.items() if k2 != "finding"},
        "finding": truth["finding"].subject,
        "seeds": k,
        "rows_per_series": n,
        "checks": checks,
        "passed": all(c["passed"] for c in checks.values()),
        "runs": rows,
        "seconds": round(time.monotonic() - started, 2),
    }


def battery(
    *,
    scenarios: list[str] | None = None,
    seeds: int = 10,
    n: int = 6000,
    alpha: float = 0.05,
    permutations: int = 99,
    base_seed: int = 0,
    deadline: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    names = scenarios or list(SCENARIOS)
    out = []
    for name in names:
        if deadline is not None and deadline():
            out.append({"scenario": name, "passed": None, "not_run": "time budget"})
            continue
        out.append(run_scenario(name, seeds=seeds, n=n, alpha=alpha,
                                permutations=permutations, base_seed=base_seed))
    done = [r for r in out if r.get("passed") is not None]
    return {
        "scenarios": out,
        "passed": bool(done) and all(r["passed"] for r in done) and len(done) == len(out),
        "completed": len(done),
        "rules": {"power_floor": POWER_FLOOR, "false_positive_tail": FPR_TAIL, "alpha": alpha},
        "note": "synthetic calibration material, not market evidence",
    }


# ------------------------------------------------------- candidate checks
def candidate_checks(
    f: Finding,
    st: dict[str, Any],
    *,
    alpha: float = 0.05,
    permutations: int = 99,
    seed: int = 0,
    shift: int = 50,
) -> dict[str, Any]:
    """Placebo, shuffled-target and time-shift checks on the finding's data."""
    n = int(st["rows"])
    fit, test = chronological(n)
    rng = np.random.default_rng(seed + 31)
    base = retest(f, st, fit=fit, test=test, permutations=permutations, alpha=alpha, seed=seed)
    y = st["targets"][f.target].values
    checks = []
    if f.kind == "relation":
        x = st["info_features"][f.source]
        placebo = retest(f, st, fit=fit, test=test, permutations=permutations, alpha=alpha,
                         seed=seed + 1, x_override=np.roll(x, n // 3))
        late = np.full_like(x, np.nan, dtype=np.float64)
        late[shift:] = x[:-shift]
        shifted_ = retest(f, st, fit=fit, test=test, permutations=permutations, alpha=alpha,
                          seed=seed + 3, x_override=late)
        aligned = base.get("excess_nats", float("nan"))
        weaker = shifted_.get("excess_nats", float("nan"))
    else:
        placebo = retest(f, st, fit=fit, test=test, permutations=permutations, alpha=alpha,
                         seed=seed + 1, y_override=np.roll(y, n // 3))
        late = np.full_like(y, np.nan, dtype=np.float64)
        late[:-shift] = y[shift:]
        shifted_ = retest(f, st, fit=fit, test=test, permutations=permutations, alpha=alpha,
                          seed=seed + 3, y_override=late)
        aligned = base.get("test_r2", float("nan"))
        weaker = shifted_.get("test_r2", float("nan"))
    shuffled = retest(f, st, fit=fit, test=test, permutations=permutations, alpha=alpha,
                      seed=seed + 2, y_override=rng.permutation(y))
    # Three control tests on one finding: Bonferroni keeps the chance that a
    # true finding fails a control by luck at alpha or less (each control at
    # alpha alone would reject about 14% of true findings).
    level = alpha / 3

    def fired(res: dict[str, Any]) -> bool:
        return res["status"] == "supported" and (res.get("p") or 1.0) <= level

    checks.append({"name": "placebo_circular_shift", "status": placebo["status"],
                   "p": placebo.get("p"), "level": level, "passed": not fired(placebo)})
    checks.append({"name": "shuffled_target", "status": shuffled["status"],
                   "p": shuffled.get("p"), "level": level, "passed": not fired(shuffled)})
    shift_ok = not fired(shifted_) or (
        np.isfinite(aligned) and np.isfinite(weaker) and weaker < 0.5 * aligned
    )
    checks.append(
        {
            "name": f"time_shift_{shift}",
            "aligned": aligned,
            "shifted": weaker,
            "status": shifted_["status"],
            "p": shifted_.get("p"),
            "level": level,
            "passed": bool(shift_ok),
            "rule": "the misaligned relation must fail or keep less than half of the aligned "
            "effect (persistent processes keep some dependence at long lags)",
        }
    )
    return {"base": base, "checks": checks, "passed": all(c["passed"] for c in checks)}


# --------------------------------------------------------------- M15
# Strategy invention controls. Each runs the whole path the real data takes:
# an Infinity cycle on the research region, M9 on the candidate equation,
# then ``strategy_dna.invent``. Required outcomes, fixed before running:
M15_SCENARIOS: dict[str, dict[str, Any]] = {
    "dna_planted_edge": {"data": "tpl_feedback", "template": "control.p_feedback",
                         "cost_bps": 5.0, "require": "survivor",
                         "truth": "proportional feedback, edge larger than costs"},
    "dna_costly_edge": {"data": "tpl_feedback", "template": "control.p_feedback",
                        "cost_bps": 50.0, "require": "no_survivor",
                        "truth": "the same edge, smaller than 50 bp per side"},
    "dna_random_walk": {"data": "tpl_random_walk", "template": "control.p_feedback",
                        "cost_bps": 5.0, "require": "refused",
                        "truth": "no edge: M9 must not pass, so invention refuses"},
    "dna_magnitude": {"data": "tpl_ou_volatility", "template": "physics.ou_volatility",
                      "cost_bps": 5.0, "require": "refused",
                      "truth": "a volatility law: no direction to trade"},
}


def run_m15_scenario(name: str, *, seed: int = 3, n: int = 8000) -> dict[str, Any]:
    """One M15 control on synthetic data (graded experimental at most; a
    synthetic package is never paper-eligible in Phase 13)."""
    from research.amqi_x.knowledge import KnowledgeStore
    from research.discovery.store import ResearchStore
    from research.infinity import strategy_dna as sd
    from research.infinity.engine import CycleConfig, Dataset, run_cycle
    from research.infinity.holdout import HoldoutRegistry
    from research.infinity.verification import Verifier, VerifyConfig

    sc = M15_SCENARIOS[name]
    a = generate_m14(sc["data"], n, seed)
    b = generate_m14(sc["data"], n, seed + 1)
    store = KnowledgeStore("sqlite://")
    reg = HoldoutRegistry(store)
    cut = int(0.8 * n)
    for ds, bars in (("syn_a", a), ("syn_b", b)):
        reg.register(dataset_id=ds, version="v1", bars=bars, holdout_start=int(bars.t[cut]))
    run_cycle(store, [Dataset("syn_a", "v1", a.slice(0, cut)),
                      Dataset("syn_b", "v1", b.slice(0, cut))],
              CycleConfig(max_questions=12, kinds=("template",), seed=1,
                          templates=(sc["template"],), template_null_runs=49,
                          replication_null_runs=49))
    data = {"syn_a@v1": a, "syn_b@v1": b}

    def load(d: str, v: str) -> Bars:
        return data[f"{d}@{v}"]

    recs = [r for r in store.records(kind="equation", limit=50)
            if r["dataset"] == "syn_a@v1"
            and (r["payload"].get("template") or {}).get("template") == sc["template"]]
    if not recs:
        return {"scenario": name, "outcome": "no_equation", "required": sc["require"],
                "passed": sc["require"] == "refused", "verdict": None}
    rec = recs[0]
    rep = Verifier(store, load).run(
        rec["record_id"], VerifyConfig(permutations=49, cv_permutations=49, max_rows=None))
    out = sd.invent(store, ResearchStore("sqlite://"), load, rec["record_id"],
                    sd.InventConfig(cost_bps=sc["cost_bps"], seed=seed))
    p = out["payload"]
    return {"scenario": name, "outcome": p["outcome"], "required": sc["require"],
            "passed": p["outcome"] == sc["require"], "verdict": rep["payload"]["verdict"],
            "reasons": p["reasons"], "survivors": p.get("survivors", [])}
