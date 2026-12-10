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
