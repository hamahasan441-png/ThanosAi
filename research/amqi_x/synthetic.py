"""Synthetic Market Universe: labelled scenarios and the null calibration.

Every series built here has ``series="synthetic"`` and ``source`` starting
with ``amqi_synthetic``; the generator name, seed, parameters and the known
truth go into ``meta``. The dataset store, the knowledge store and every
evaluator carry that label, and a synthetic result can never rise above a
calibration grade. Synthetic and real bars are never concatenated.

``calibrate`` runs the discovery engines on series that contain no
directional structure (random walks, fat tails, volatility clustering) and
counts what they "find". Anything at ``out_of_sample_validated`` or higher
on those series is a false discovery, and the calibration fails. A planted
positive control (autocorrelated returns) measures power.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from research.amqi_x import grammar, hypothesis_lab, motifs
from research.amqi_x import study as st
from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars, timeframe_seconds
from research.intelligence import validation

VERSION = "12.0"
START = 1_704_067_200
MAX_BARS = 50_000

SCENARIOS: dict[str, str] = {
    "random_walk": "i.i.d. Gaussian returns; no structure of any kind",
    "fat_tails": "i.i.d. Student-t (3 df) returns; heavy tails, no direction",
    "volatility_clustering": "GARCH(1,1) returns; volatility persists, direction does not",
    "trend": "constant positive drift on Gaussian noise",
    "sideways": "Ornstein-Uhlenbeck price around a fixed level",
    "mean_reversion": "AR(1) returns with negative coefficient",
    "planted_momentum": "AR(1) returns with positive coefficient (positive control)",
    "shocks": "Gaussian returns with rare large jumps",
    "liquidity_stress": "a window where spread widens 8x and volume falls 80%",
    "spread_expansion": "spread trends from 1x to 5x over the series",
    "gaps": "weekend gaps: an open that jumps away from the prior close",
    "regime_transitions": "Markov switching between calm-trend and volatile-range states",
    "structural_break": "drift and volatility change at the midpoint",
    "correlated_shocks": "two instruments sharing a common jump process",
}
NULL_SCENARIOS = ("random_walk", "fat_tails", "volatility_clustering")
POSITIVE_PHI = 0.3


def _bars(
    name: str,
    rets: np.ndarray,
    *,
    seed: int,
    params: dict[str, Any],
    truth: str,
    timeframe: str = "H1",
    instrument: str | None = None,
    spread_mult: np.ndarray | None = None,
    volume_mult: np.ndarray | None = None,
    gaps: np.ndarray | None = None,
    price: float = 100.0,
) -> Bars:
    rng = np.random.default_rng(seed + 7919)
    n = len(rets)
    step = timeframe_seconds(timeframe)
    close = price * np.exp(np.cumsum(rets))
    open_ = np.concatenate(([price], close[:-1]))
    if gaps is not None:
        open_ = open_ * np.exp(gaps)
    sd = float(np.std(rets)) or 1e-4
    wig_h = np.abs(rng.normal(0, sd / 2, n)) * close
    wig_l = np.abs(rng.normal(0, sd / 2, n)) * close
    high = np.maximum(open_, close) + wig_h
    low = np.minimum(open_, close) - wig_l
    vol = rng.gamma(2.0, 500.0, n) * (1 if volume_mult is None else volume_mult)
    spread = np.full(n, price * 0.0001) * (1 if spread_mult is None else spread_mult)
    return Bars(
        instrument=instrument or f"SYN_{name.upper()}",
        timeframe=timeframe,
        t=START + step * np.arange(n),
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=vol,
        spread=spread,
        source=f"amqi_synthetic:{name}",
        series="synthetic",
        meta={
            "generator": name,
            "seed": seed,
            "params": params,
            "known_truth": truth,
            "label": "SYNTHETIC - not market data",
        },
    )


def _ar(rng: np.random.Generator, n: int, phi: float, sd: float) -> np.ndarray:
    e = rng.normal(0, sd, n)
    r = np.empty(n)
    r[0] = e[0]
    for i in range(1, n):
        r[i] = phi * r[i - 1] + e[i]
    return r


def _garch(rng: np.random.Generator, n: int, omega: float, a: float, b: float) -> np.ndarray:
    r = np.empty(n)
    var = omega / (1 - a - b)
    for i in range(n):
        r[i] = rng.normal(0, np.sqrt(var))
        var = omega + a * r[i] ** 2 + b * var
    return r


def scenario(name: str, n: int = 4000, *, seed: int = 0, timeframe: str = "H1") -> list[Bars]:
    """One labelled scenario. Returns a list (two series for correlated shocks)."""
    if name not in SCENARIOS:
        raise ValueError(f"unknown scenario {name}; known: {sorted(SCENARIOS)}")
    n = int(max(300, min(n, MAX_BARS)))
    rng = np.random.default_rng(seed)
    sd = 0.002
    truth = SCENARIOS[name]
    kw: dict[str, Any] = {"seed": seed, "timeframe": timeframe, "truth": truth}
    if name == "random_walk":
        return [_bars(name, rng.normal(0, sd, n), params={"sd": sd}, **kw)]
    if name == "fat_tails":
        r = rng.standard_t(3, n) * sd / np.sqrt(3)
        return [_bars(name, r, params={"df": 3, "sd": sd}, **kw)]
    if name == "volatility_clustering":
        p = {"omega": sd**2 * 0.05, "alpha": 0.1, "beta": 0.85}
        return [_bars(name, _garch(rng, n, p["omega"], p["alpha"], p["beta"]), params=p, **kw)]
    if name == "trend":
        return [_bars(name, rng.normal(sd * 0.05, sd, n), params={"drift_sd": 0.05}, **kw)]
    if name == "sideways":
        x = np.zeros(n)
        for i in range(1, n):
            x[i] = x[i - 1] * 0.98 + rng.normal(0, sd)
        r = np.diff(np.concatenate(([0.0], x)))
        return [_bars(name, r, params={"theta": 0.02}, **kw)]
    if name == "mean_reversion":
        return [_bars(name, _ar(rng, n, -0.15, sd), params={"phi": -0.15}, **kw)]
    if name == "planted_momentum":
        return [_bars(name, _ar(rng, n, 0.15, sd), params={"phi": 0.15}, **kw)]
    if name == "shocks":
        jumps = (rng.random(n) < 0.004) * rng.normal(0, sd * 12, n)
        return [_bars(name, rng.normal(0, sd, n) + jumps, params={"rate": 0.004}, **kw)]
    if name == "liquidity_stress":
        s = np.ones(n)
        v = np.ones(n)
        a = n // 2
        s[a : a + n // 10] = 8.0
        v[a : a + n // 10] = 0.2
        r = rng.normal(0, sd, n)
        r[a : a + n // 10] *= 2.0
        return [
            _bars(name, r, params={"window": [a, a + n // 10]}, spread_mult=s, volume_mult=v, **kw)
        ]
    if name == "spread_expansion":
        return [
            _bars(
                name,
                rng.normal(0, sd, n),
                params={"from": 1, "to": 5},
                spread_mult=np.linspace(1, 5, n),
                **kw,
            )
        ]
    if name == "gaps":
        per_week = max(1, 7 * 86400 // timeframe_seconds(timeframe))
        g = np.zeros(n)
        g[per_week::per_week] = rng.normal(0, sd * 5, len(g[per_week::per_week]))
        return [_bars(name, rng.normal(0, sd, n), params={"every": per_week}, gaps=g, **kw)]
    if name == "regime_transitions":
        state = np.zeros(n, dtype=int)
        for i in range(1, n):
            stay = 0.995
            state[i] = state[i - 1] if rng.random() < stay else 1 - state[i - 1]
        r = np.where(state == 0, rng.normal(sd * 0.1, sd * 0.7, n), rng.normal(0, sd * 2, n))
        return [
            _bars(
                name, r, params={"stay": 0.995, "states": state[:: max(1, n // 200)].tolist()}, **kw
            )
        ]
    if name == "structural_break":
        r = rng.normal(0, sd, n)
        r[n // 2 :] = rng.normal(-sd * 0.05, sd * 2, n - n // 2)
        return [_bars(name, r, params={"break_at": n // 2}, **kw)]
    # correlated_shocks
    common = (rng.random(n) < 0.005) * rng.normal(0, sd * 10, n)
    a = rng.normal(0, sd, n) + common
    b = rng.normal(0, sd, n) + 0.8 * common
    return [
        _bars(name, a, params={"rate": 0.005, "beta_b": 0.8}, instrument="SYN_CS_A", **kw),
        _bars(name, b, params={"rate": 0.005, "beta_b": 0.8}, instrument="SYN_CS_B", **kw),
    ]


def describe(bars: Bars) -> dict[str, Any]:
    r = np.diff(np.log(bars.close))
    return {
        "instrument": bars.instrument,
        "timeframe": bars.timeframe,
        "bars": len(bars),
        "series": bars.series,
        "source": bars.source,
        "meta": bars.meta,
        "return_sd": float(np.std(r)),
        "acf1": float(np.corrcoef(r[:-1], r[1:])[0, 1]) if len(r) > 3 else None,
        "abs_acf1": float(np.corrcoef(np.abs(r[:-1]), np.abs(r[1:]))[0, 1]) if len(r) > 3 else None,
    }


def calibrate(*, runs: int = 3, n: int = 3000, seed: int = 0) -> dict[str, Any]:
    """False-discovery calibration on null scenarios plus a power check."""
    started = time.time()
    per = []
    false_oos = 0
    supported = 0
    tested = 0
    for name in NULL_SCENARIOS:
        for k in range(runs):
            bars = scenario(name, n, seed=seed + 1000 * k + NULL_SCENARIOS.index(name))[0]
            store = KnowledgeStore("sqlite://")
            ctx = st.context(bars, store=store, seed=seed + k)
            results = []
            results += [
                {"grade": r["grade"], "direction": r["direction"]}
                for r in hypothesis_lab.run(ctx, store)
            ]
            for s in grammar.discover(ctx):
                for o in s["outcomes"].values():
                    results.append({"grade": o["grade"], "direction": o.get("direction")})
            for m in motifs.discover(ctx):
                results.append({"grade": m["forward"]["grade"], "direction": "signed"})
                results.append({"grade": m["forward_magnitude"]["grade"], "direction": "magnitude"})
            n_oos = sum(validation.at_least(r["grade"], "out_of_sample_validated") for r in results)
            n_sup = sum(validation.at_least(r["grade"], "statistically_supported") for r in results)
            false_oos += n_oos
            supported += n_sup
            tested += len(results)
            per.append(
                {
                    "scenario": name,
                    "run": k,
                    "tests": len(results),
                    "statistically_supported_or_better": n_sup,
                    "out_of_sample_validated_or_better": n_oos,
                    "family_size": store.trial_summary(dataset=ctx.label)["effective"],
                }
            )
    # Positive control: planted autocorrelation should be found.
    # The control is deliberately strong (phi 0.3, one-bar horizon) so that a
    # miss means lost power, not a weak plant.
    prng = np.random.default_rng(seed + 4242)
    pos = _bars(
        "planted_momentum",
        _ar(prng, n, POSITIVE_PHI, 0.002),
        seed=seed + 4242,
        params={"phi": POSITIVE_PHI},
        truth="AR(1) returns, phi 0.3: next-bar direction follows the last bar",
    )
    pstore = KnowledgeStore("sqlite://")
    pctx = st.context(pos, store=pstore, seed=seed, horizon=1)
    pres = hypothesis_lab.run(pctx, pstore)
    detected = [r for r in pres if validation.at_least(r["grade"], "statistically_supported")]
    sup_rate = supported / tested if tested else 0.0
    passed = false_oos == 0 and sup_rate <= st.ALPHA
    return {
        "version": VERSION,
        "series": "synthetic",
        "null_scenarios": list(NULL_SCENARIOS),
        "runs_per_scenario": runs,
        "bars": n,
        "tests": tested,
        "false_out_of_sample_validated": false_oos,
        "statistically_supported_share": sup_rate,
        "per_run": per,
        "positive_control": {
            "scenario": "planted_momentum",
            "phi": POSITIVE_PHI,
            "horizon": 1,
            "hypotheses": len(pres),
            "statistically_supported_or_better": len(detected),
            "detected": bool(detected),
        },
        "passed": passed,
        "criteria": [
            "no result on a null scenario may reach out_of_sample_validated",
            f"at most {st.ALPHA:.0%} of null results may reach statistically_supported",
        ],
        "seconds": round(time.time() - started, 2),
    }
