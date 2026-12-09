"""Adversarial research: try to break a finding before anyone relies on it.

A finding here is an event set (confirmation bars and directions) with an
edge measured as the direction-adjusted forward move in ATR units against
the baseline. ``challenge`` attacks it from every side it can reach and
reports each attack with its numbers. A test that cannot run (no detector
to re-run, no second instrument) is listed as ``not_applicable`` with the
reason, never as passed. The verdict is ``robust`` only if every applicable
attack passed and at least ``min_applicable`` ran; that is the only path to
the evidence level ``robust_under_adversarial_testing``.

Strategy-level attacks (costs, Monte Carlo, deflated Sharpe) stay in
``research.discovery.adversarial``; this module is for findings.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Callable
from typing import Any

import numpy as np

from research.discovery import stats
from research.discovery.bars import Bars, resample
from research.discovery.discovery import _edge
from research.discovery.evidence import forward_atr_returns
from research.discovery.features import atr, compute
from research.intelligence import liquidity, regimes, structure, validation

VERSION = "9.1"
Detector = Callable[[Bars], tuple[np.ndarray, np.ndarray]]


def _scaled(params: Any, scale: float) -> Any:
    out = {}
    for f in dataclasses.fields(params):
        v = getattr(params, f.name)
        if isinstance(v, bool) or not isinstance(v, int | float):
            continue
        out[f.name] = max(1, round(v * scale)) if isinstance(v, int) else v * scale
    return dataclasses.replace(params, **out)


def event_detector(names: list[str], family: str = "structure", scale: float = 1.0) -> Detector:
    """Re-runnable detector for named structure or liquidity events."""

    def run(bars: Bars) -> tuple[np.ndarray, np.ndarray]:
        if family == "structure":
            ev = structure.detect(bars, _scaled(structure.StructureParams(), scale))
        elif family == "liquidity":
            ev = liquidity.interactions(bars, _scaled(liquidity.SweepRules(), scale))
        else:
            raise ValueError(f"no re-runnable detector for family {family!r}")
        ev = [e for e in ev if e.name in names]
        return (
            np.array([e.confirm for e in ev], dtype=int),
            np.array([e.direction or 1 for e in ev], dtype=float),
        )

    run.spec = {"names": names, "family": family, "scale": scale}  # type: ignore[attr-defined]
    return run


def _edge_all(fwd: np.ndarray, idx: np.ndarray, d: np.ndarray) -> tuple[float, int]:
    return _edge(fwd, idx, d, slice(0, len(fwd)))


def _same(sign: float, e: float) -> bool:
    return bool(np.isfinite(e) and np.sign(e) == sign)


def _perturb(bars: Bars, sd_frac: float, seed: int) -> Bars:
    """Feed noise: every price moves by N(0, sd_frac * ATR); bars stay valid."""
    rng = np.random.default_rng(seed)
    a = np.nan_to_num(atr(bars), nan=float(np.nanmedian(atr(bars))))
    noise = rng.normal(0, 1, (4, len(bars))) * a * sd_frac
    o, h, lo, c = (
        bars.open + noise[0],
        bars.high + noise[1],
        bars.low + noise[2],
        bars.close + noise[3],
    )
    h = np.maximum.reduce([h, o, c])
    lo = np.minimum.reduce([lo, o, c])
    return dataclasses.replace(bars, open=o, high=h, low=lo, close=c, source=bars.source + "+noise")


def _drop(bars: Bars, frac: float, seed: int) -> Bars:
    rng = np.random.default_rng(seed)
    keep = np.sort(rng.choice(len(bars), int(len(bars) * (1 - frac)), replace=False))
    keep[0] = 0
    return dataclasses.replace(
        bars,
        t=bars.t[keep],
        open=bars.open[keep],
        high=bars.high[keep],
        low=bars.low[keep],
        close=bars.close[keep],
        volume=bars.volume[keep],
        spread=None if bars.spread is None else bars.spread[keep],
    )


def challenge(
    bars: Bars,
    idx: np.ndarray,
    dirs: np.ndarray,
    *,
    horizon: int = 10,
    detector: Detector | None = None,
    detector_family: Callable[[float], Detector] | None = None,
    other_instruments: dict[str, Bars] | None = None,
    other_timeframes: tuple[str, ...] = ("H4",),
    cost_atr: float | None = None,
    seed: int = 0,
    min_applicable: int = 8,
) -> dict[str, Any]:
    idx = np.asarray(idx, dtype=int)
    d = np.asarray(dirs, dtype=float)
    fwd = forward_atr_returns(bars, horizon)
    edge, n = _edge_all(fwd, idx, d)
    sign = float(np.sign(edge)) if np.isfinite(edge) else 0.0
    tests: list[dict[str, Any]] = []

    def add(name: str, passed: bool | None, reason: str = "", **numbers: Any) -> None:
        tests.append(
            {
                "test": name,
                "status": "not_applicable"
                if passed is None
                else ("passed" if passed else "failed"),
                "reason": reason,
                **numbers,
            }
        )

    if not sign or n < 30:
        add("baseline", False, f"edge {edge} on {n} events; nothing to defend")
        return _verdict(bars, idx, d, edge, n, tests, horizon, min_applicable)

    # 1. Periods: every calendar year with >= 20 events.
    years = (bars.t[idx] // 31_557_600).astype(int) + 1970
    per_year = {}
    for y in sorted(set(years.tolist())):
        m = years == y
        e, k = _edge_all(fwd, idx[m], d[m])
        if k >= 20:
            per_year[str(y)] = {"edge_atr": e, "n": k}
    if len(per_year) >= 2:
        share = float(np.mean([_same(sign, v["edge_atr"]) for v in per_year.values()]))
        add("periods_by_year", share >= 0.6, by_year=per_year, same_sign_share=share)
    else:
        add("periods_by_year", None, "fewer than two years with 20 events")
    # Leave-one-year-out.
    if len(per_year) >= 2:
        loo = {}
        for y in per_year:
            m = years != int(y)
            loo[y] = _edge_all(fwd, idx[m], d[m])[0]
        add("leave_one_year_out", all(_same(sign, v) for v in loo.values()), edges=loo)
    else:
        add("leave_one_year_out", None, "fewer than two years")

    # 2. Regimes.
    env = np.asarray(regimes.rule_states(bars)["environment"]).astype(str)
    per_reg = {}
    for r in sorted(set(env[idx].tolist())):
        m = env[idx] == r
        e, k = _edge_all(fwd, idx[m], d[m])
        if k >= 20:
            per_reg[r] = {"edge_atr": e, "n": k}
    if len(per_reg) >= 2:
        flips = [r for r, v in per_reg.items() if not _same(sign, v["edge_atr"])]
        add("regimes", len(flips) <= len(per_reg) // 3, by_regime=per_reg, against_sign=flips)
    else:
        add("regimes", None, "fewer than two regimes with 20 events")

    # 3. Entry delay.
    delays = {}
    for k in (1, 2):
        j = idx + k
        ok = j < len(bars)
        delays[str(k)] = _edge_all(fwd, j[ok], d[ok])[0]
    add("entry_delay_1_2", all(_same(sign, v) for v in delays.values()), edges=delays)

    # 4. Costs: the edge must exceed the round trip in ATR units.
    if cost_atr is None and bars.spread is not None:
        cost_atr = float(np.nanmedian(bars.spread / atr(bars)))
    if cost_atr is not None:
        add(
            "economic_after_costs",
            abs(edge) > cost_atr,
            edge_atr=edge,
            round_trip_cost_atr=cost_atr,
            note="statistical validity and tradability are separate; this is the second",
        )
    else:
        add("economic_after_costs", None, "no spread column and no cost given")

    # 5. Outliers: drop the 5% largest outcomes.
    vals = d * fwd[idx]
    ok = np.isfinite(vals)
    if ok.sum() >= 40:
        cut = np.percentile(np.abs(vals[ok]), 95)
        keep = ok & (np.abs(vals) <= cut)
        e_trim = _edge_all(fwd, idx[keep], d[keep])[0]
        add("leave_top_5pct_out", _same(sign, e_trim), edge_atr=e_trim)
    else:
        add("leave_top_5pct_out", None, "fewer than 40 outcomes")

    # 6. Circular shift (placement control).
    p_shift = validation.circular_shift_p(fwd, idx, d, slice(0, len(fwd)), seed=seed)
    add("circular_shift_control", p_shift < 0.05, p=p_shift)

    # 7. Redundancy: does the event add to known features?
    add(*_redundancy(bars, fwd, idx, d))

    # 8-13 need a re-runnable detector.
    if detector is None:
        for name in (
            "data_perturbation_drop_2pct",
            "feed_noise",
            "lookahead_truncation",
            "other_timeframes",
            "other_instruments",
            "parameter_plus_minus_20pct",
        ):
            add(name, None, "no re-runnable detector for this finding")
    else:
        e2 = _rerun_edge(detector, _drop(bars, 0.02, seed), horizon)
        add("data_perturbation_drop_2pct", _same(sign, e2[0]), edge_atr=e2[0], n=e2[1])
        e3 = _rerun_edge(detector, _perturb(bars, 0.05, seed), horizon)
        add("feed_noise", _same(sign, e3[0]), edge_atr=e3[0], n=e3[1], noise="N(0, 0.05 ATR)")
        add(*_truncation(detector, bars, idx, seed))
        tf_res = {}
        for tf in other_timeframes:
            try:
                hb = resample(bars, tf)
            except Exception as exc:  # noqa: BLE001 - recorded, not hidden
                tf_res[tf] = {"error": str(exc)}
                continue
            if len(hb) < 300:
                tf_res[tf] = {"error": f"{len(hb)} bars"}
                continue
            e, k = _rerun_edge(detector, hb, horizon)
            tf_res[tf] = {"edge_atr": e, "n": k}
        usable = [v for v in tf_res.values() if v.get("n", 0) >= 20]
        if usable:
            add(
                "other_timeframes",
                any(_same(sign, v["edge_atr"]) for v in usable),
                by_timeframe=tf_res,
            )
        else:
            add("other_timeframes", None, "no other timeframe with 20 events", by_timeframe=tf_res)
        inst = {}
        for sym, ob in (other_instruments or {}).items():
            e, k = _rerun_edge(detector, ob, horizon)
            inst[sym] = {"edge_atr": e, "n": k}
        usable = [v for v in inst.values() if v["n"] >= 20]
        if usable:
            share = float(np.mean([_same(sign, v["edge_atr"]) for v in usable]))
            add("other_instruments", share >= 0.5, by_instrument=inst, same_sign_share=share)
        else:
            add("other_instruments", None, "no other instrument with 20 events", by_instrument=inst)
        if detector_family is not None:
            grid = {}
            for s in (0.8, 1.2):
                e, k = _rerun_edge(detector_family(s), bars, horizon)
                grid[str(s)] = {"edge_atr": e, "n": k}
            add(
                "parameter_plus_minus_20pct",
                all(_same(sign, v["edge_atr"]) for v in grid.values()),
                by_scale=grid,
            )
        else:
            add("parameter_plus_minus_20pct", None, "no parameterised detector family")
    return _verdict(bars, idx, d, edge, n, tests, horizon, min_applicable)


def _rerun_edge(detector: Detector, bars: Bars, horizon: int) -> tuple[float, int]:
    i, dd = detector(bars)
    if not len(i):
        return float("nan"), 0
    return _edge_all(forward_atr_returns(bars, horizon), i, dd)


def _truncation(detector: Detector, bars: Bars, idx: np.ndarray, seed: int, k: int = 12):
    """Lookahead check: re-detect on data cut at each sampled confirmation
    bar. An event that only appears with later data used the future."""
    rng = np.random.default_rng(seed)
    cand = idx[idx > 300]
    if len(cand) == 0:
        return "lookahead_truncation", None, "no event after bar 300"
    picks = np.sort(rng.choice(cand, min(k, len(cand)), replace=False))
    missing = []
    for c in picks:
        i, _ = detector(bars.slice(0, int(c) + 1))
        if int(c) not in set(i.tolist()):
            missing.append(int(c))
    reason = f"{len(missing)} of {len(picks)} events absent when later data is removed"
    return "lookahead_truncation", not missing, reason if missing else ""


def _redundancy(bars: Bars, fwd: np.ndarray, idx: np.ndarray, d: np.ndarray):
    feats = compute(bars, ["ret5", "rsi14", "natr14", "er20"])
    base = np.column_stack(list(feats.values()))
    x = np.zeros(len(bars))
    x[idx] = d
    ok = np.isfinite(fwd) & np.isfinite(base).all(axis=1)
    if ok.sum() < 200:
        return "redundancy_vs_known_features", None, "too few rows"
    x0 = np.column_stack([np.ones(ok.sum()), base[ok]])
    x1 = np.column_stack([x0, x[ok]])

    def rss(m: np.ndarray) -> float:
        b, *_ = np.linalg.lstsq(m, fwd[ok], rcond=None)
        r = fwd[ok] - m @ b
        return float(r @ r)

    r0, r1 = rss(x0), rss(x1)
    df2 = int(ok.sum()) - x1.shape[1]
    f = (r0 - r1) / (r1 / df2) if r1 > 0 else 0.0
    p = stats.f_sf(f, 1, df2)
    return (
        "redundancy_vs_known_features",
        p < 0.05,
        "",
    )


def _verdict(bars, idx, d, edge, n, tests, horizon, min_applicable):
    applicable = [t for t in tests if t["status"] != "not_applicable"]
    failed = [t["test"] for t in applicable if t["status"] == "failed"]
    if failed:
        verdict = "broken"
    elif len(applicable) >= min_applicable:
        verdict = "robust"
    else:
        verdict = "insufficient_tests"
    body = {
        "instrument": bars.instrument,
        "timeframe": bars.timeframe,
        "series": bars.series,
        "events": n,
        "edge_atr": edge,
        "horizon": horizon,
        "tests": tests,
        "applicable": len(applicable),
        "failed": failed,
        "verdict": verdict,
        "evidence_level": "robust_under_adversarial_testing" if verdict == "robust" else None,
        "algorithm_version": VERSION,
    }
    body["challenge_hash"] = hashlib.sha256(
        json.dumps(body, sort_keys=True, default=str).encode()
    ).hexdigest()
    return body
