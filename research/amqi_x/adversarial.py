"""Adversarial research: every finding is attacked before it is trusted.

The Phase 09 ``challenge`` (14 attacks) runs first on the research region.
AMQI X adds the attacks that were missing there and puts every result in
one record format:

    {id, test, method, dataset, expected, actual, status, numbers, explanation}

``status`` is ``passed``, ``failed`` or ``not_applicable`` (with the reason);
nothing that did not run is reported as passed. A failure downgrades the
finding; a failure of a critical test (look-ahead, data integrity, the
randomised control, multiple testing) rejects it. Only a finding with no
failure and enough applicable tests may hold
``robust_under_adversarial_testing``.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import Any

import numpy as np

from research.amqi_x import rigor
from research.amqi_x.knowledge import digest
from research.amqi_x.study import ALPHA, StudyContext, signed_target
from research.discovery.bars import Bars, synthetic_walk
from research.discovery.discovery import chrono_split
from research.discovery.features import atr
from research.intelligence import challenge as p09
from research.intelligence import regimes, validation

VERSION = "12.0"
Detector = Callable[[Bars], tuple[np.ndarray, np.ndarray]]
CRITICAL = {
    "lookahead_truncation",
    "data_timezone_grid",
    "data_duplicate_candles",
    "randomized_control",
    "multiple_testing",
    "placebo_matched",
}
MIN_APPLICABLE = 12
PLACEBO_DRAWS = 300


def _rec(
    ctx: StudyContext,
    test: str,
    method: str,
    expected: str,
    status: str,
    actual: str = "",
    explanation: str = "",
    **numbers: Any,
) -> dict[str, Any]:
    return {
        "id": "adv_" + digest([ctx.label, test, method, numbers])[:16],
        "test": test,
        "method": method,
        "dataset": ctx.label,
        "expected": expected,
        "actual": actual,
        "status": status,
        "numbers": numbers,
        "explanation": explanation,
        "critical": test in CRITICAL,
    }


def _st(passed: bool | None) -> str:
    return "not_applicable" if passed is None else ("passed" if passed else "failed")


def _edge(fwd: np.ndarray, idx: np.ndarray, d: np.ndarray) -> tuple[float, int]:
    return p09._edge_all(fwd, idx, d)


def _p09_record(ctx: StudyContext, t: dict[str, Any]) -> dict[str, Any]:
    numbers = {k: v for k, v in t.items() if k not in ("test", "status", "reason")}
    return _rec(
        ctx,
        t["test"],
        "phase09_challenge",
        "the edge keeps its sign under this attack",
        t["status"],
        actual=t.get("reason", ""),
        explanation="Phase 09 attack, run on the research region only",
        **numbers,
    )


def data_integrity(ctx: StudyContext) -> list[dict[str, Any]]:
    """Timezone grid, duplicate candles and impossible bars on the research region."""
    b = ctx.research
    out = []
    step = b.step
    off = (b.t % step) if step < 86400 else (b.t % 3600)
    mode = int(np.bincount((off // 60).astype(int)).argmax()) * 60 if len(off) else 0
    off_grid = int(np.sum(off != mode))
    out.append(
        _rec(
            ctx,
            "data_timezone_grid",
            "bar open times modulo the timeframe",
            "every bar opens on the same UTC grid offset",
            _st(off_grid == 0),
            actual=f"{off_grid} bars off the dominant offset {mode}s",
            explanation="a mixed timezone or DST shift in the source moves bars off the grid",
            off_grid=off_grid,
            offset_seconds=mode,
        )
    )
    dup_t = int(len(b.t) - len(np.unique(b.t)))
    same = (
        (b.open[1:] == b.open[:-1])
        & (b.high[1:] == b.high[:-1])
        & (b.low[1:] == b.low[:-1])
        & (b.close[1:] == b.close[:-1])
        & (b.high[1:] > b.low[1:])
    )
    rep = int(same.sum())
    out.append(
        _rec(
            ctx,
            "data_duplicate_candles",
            "duplicate timestamps and repeated identical OHLC rows",
            "no duplicate timestamps; repeated rows under 0.1%",
            _st(dup_t == 0 and rep <= 0.001 * len(b)),
            actual=f"{dup_t} duplicate timestamps, {rep} repeated rows",
            duplicate_timestamps=dup_t,
            repeated_rows=rep,
        )
    )
    return out


def challenge(
    ctx: StudyContext,
    idx: np.ndarray,
    dirs: np.ndarray,
    *,
    grade: str,
    raw_p: float | None = None,
    detector: Detector | None = None,
    detector_family: Callable[[float], Detector] | None = None,
    ablations: dict[str, np.ndarray] | None = None,
    other_instruments: dict[str, Bars] | None = None,
    other_sources: dict[str, Bars] | None = None,
    cost_atr: float | None = None,
) -> dict[str, Any]:
    """Attack one finding.

    ``ablations`` maps a removed component (a condition, a token) to the
    event set without it; ``other_sources`` is the same instrument from a
    different provider for the source-change test.
    """
    bars = ctx.research
    n = len(bars)
    idx = np.asarray(idx, dtype=int)
    d = np.asarray(dirs, dtype=float)
    keep = idx < n
    idx, d = idx[keep], d[keep]
    fwd = signed_target(bars, ctx.horizon, chrono_split(n).train.stop)
    edge, k = _edge(fwd, idx, d)
    sign = float(np.sign(edge)) if np.isfinite(edge) else 0.0
    base = p09.challenge(
        bars,
        idx,
        d,
        horizon=ctx.horizon,
        detector=detector,
        detector_family=detector_family,
        other_instruments={
            s: o.slice(0, int(np.searchsorted(o.t, bars.t[-1], side="right")))
            for s, o in (other_instruments or {}).items()
        },
        cost_atr=cost_atr,
        seed=ctx.seed,
    )
    tests = [_p09_record(ctx, t) for t in base["tests"]]
    tests += data_integrity(ctx)
    if k < 30 or not sign:
        # Nothing to defend: the Phase 09 baseline already failed.
        return verdict(ctx, tests, grade, edge, k)
    rng = np.random.default_rng(ctx.seed)

    # Volatility-matched placebo: random bars from the same volatility states.
    vol = np.asarray(regimes.rule_states(bars)["volatility"]).astype(str)
    valid = np.flatnonzero(np.isfinite(fwd))
    if k >= 30 and sign:
        draws = []
        by_state = {s: valid[vol[valid] == s] for s in np.unique(vol[valid])}
        states = vol[idx]
        for _ in range(PLACEBO_DRAWS):
            pick = np.empty(len(idx), dtype=int)
            for s in np.unique(states):
                m = states == s
                pool = by_state.get(s, valid)
                pick[m] = rng.choice(pool if len(pool) else valid, int(m.sum()))
            draws.append(_edge(fwd, pick, d)[0])
        draws_a = np.asarray(draws)
        p = float((np.sum(sign * draws_a >= sign * edge) + 1) / (len(draws_a) + 1))
        tests.append(
            _rec(
                ctx,
                "placebo_matched",
                f"{PLACEBO_DRAWS} placebo event sets matched on volatility state and count",
                f"the real edge beats 95% of placebos (p < {ALPHA})",
                _st(p < ALPHA),
                actual=f"placebo p = {p:.3f}",
                p=p,
                edge_atr=edge,
            )
        )
    else:
        tests.append(
            _rec(ctx, "placebo_matched", "matched placebo", "", "not_applicable", "no edge")
        )

    # Temporal perturbation: each event moves 0-3 bars later, independently.
    if k >= 30 and sign:
        jit = idx + rng.integers(0, 4, len(idx))
        ok = jit < n
        e_j, _ = _edge(fwd, jit[ok], d[ok])
        tests.append(
            _rec(
                ctx,
                "temporal_perturbation",
                "independent forward jitter of 0-3 bars per event",
                "sign kept and at least half the edge",
                _st(bool(np.isfinite(e_j) and np.sign(e_j) == sign and abs(e_j) >= abs(edge) / 2)),
                actual=f"edge {e_j:.4f} vs {edge:.4f}",
                edge_atr=e_j,
            )
        )

    # Extremes: the edge must not live only in abnormal bars.
    abn = np.asarray(regimes.rule_states(bars)["abnormal"], dtype=bool)
    near = np.zeros(n, dtype=bool)
    for lag in range(0, 6):
        near[lag:] |= abn[: n - lag] if lag else abn
    m = ~near[idx]
    e_x, k_x = _edge(fwd, idx[m], d[m])
    tests.append(
        _rec(
            ctx,
            "extreme_conditions_excluded",
            "drop events within 5 bars after an abnormal bar",
            "sign kept without the extremes",
            _st(None if k_x < 20 or not sign else bool(np.sign(e_x) == sign)),
            actual=f"{k_x} events left, edge {e_x:.4f}" if k_x else "no events left",
            edge_atr=e_x,
            n=k_x,
        )
    )

    # Spread widening and latency on top of the Phase 09 cost check.
    if cost_atr is None and bars.spread is not None:
        cost_atr = float(np.nanmedian(bars.spread / atr(bars)))
    if cost_atr is not None and sign:
        j = idx + 3
        ok = j < n
        e_late, _ = _edge(fwd, j[ok], d[ok])
        net = abs(e_late) - 2 * cost_atr if np.isfinite(e_late) else float("nan")
        tests.append(
            _rec(
                ctx,
                "spread_slippage_latency",
                "doubled round-trip cost plus three bars of latency",
                "the delayed edge still exceeds twice the round-trip cost",
                _st(bool(np.isfinite(net) and np.sign(e_late) == sign and net > 0)),
                actual=f"delayed edge {e_late:.4f}, cost x2 {2 * cost_atr:.4f}",
                delayed_edge_atr=e_late,
                round_trip_cost_atr=cost_atr,
            )
        )
    else:
        tests.append(
            _rec(
                ctx,
                "spread_slippage_latency",
                "cost and latency",
                "",
                "not_applicable",
                "no spread column and no cost given" if cost_atr is None else "no edge",
            )
        )

    # Selection bias: the edge was chosen on train; does it survive outside it?
    split = chrono_split(n)
    tr = (idx >= split.train.start) & (idx < split.train.stop)
    oos = idx >= split.validation.start
    e_tr, k_tr = _edge(fwd, idx[tr], d[tr])
    e_oos, k_oos = _edge(fwd, idx[oos], d[oos])
    if k_tr >= 20 and k_oos >= 20 and sign:
        ratio = e_oos / e_tr if e_tr else float("nan")
        tests.append(
            _rec(
                ctx,
                "selection_bias",
                "out-of-selection edge relative to the selection-period edge",
                "same sign and at least 25% of the selection edge",
                _st(bool(np.isfinite(ratio) and ratio >= 0.25)),
                actual=f"ratio {ratio:.2f}",
                train_edge=e_tr,
                oos_edge=e_oos,
                ratio=ratio,
            )
        )
    else:
        tests.append(
            _rec(ctx, "selection_bias", "split edges", "", "not_applicable", "too few events")
        )

    # Multiple testing with the ledger's family size.
    if raw_p is not None and ctx.store is not None:
        m_eff = max(1, ctx.store.trial_summary(dataset=ctx.label)["effective"])
        q = rigor.bh_with_m([raw_p], m_eff)[0]
        tests.append(
            _rec(
                ctx,
                "multiple_testing",
                "Bonferroni-equivalent BH for one p in a family of the ledger's effective trials",
                f"q < {ALPHA}",
                _st(q < ALPHA),
                actual=f"q = {q:.4f} with m = {m_eff}",
                q=q,
                m=m_eff,
                raw_p=raw_p,
            )
        )
    else:
        tests.append(
            _rec(ctx, "multiple_testing", "ledger BH", "", "not_applicable", "no p or no ledger")
        )

    # Feature removal (ablation): each component must matter.
    if ablations and sign:
        for comp, a_idx in ablations.items():
            a_idx = np.asarray(a_idx, dtype=int)
            a_idx = a_idx[a_idx < n]
            e_a, k_a = _edge(fwd, a_idx, np.full(len(a_idx), sign))
            needed = not (np.isfinite(e_a) and sign * e_a >= sign * edge * 0.9)
            tests.append(
                _rec(
                    ctx,
                    "feature_removal",
                    f"remove component {comp}",
                    "removing a component weakens the edge (otherwise it is superfluous)",
                    _st(None if k_a < 20 else needed),
                    actual=f"without it: edge {e_a:.4f} on {k_a} events",
                    component=comp,
                    edge_atr=e_a,
                    n=k_a,
                )
            )
    else:
        tests.append(
            _rec(ctx, "feature_removal", "ablation", "", "not_applicable", "no components given")
        )

    if detector is not None and sign:
        # Missing data in blocks, not just isolated bars.
        holes = np.ones(n, dtype=bool)
        for start in rng.choice(max(1, n - 50), 5, replace=False):
            holes[start : start + int(n * 0.01)] = False
        holes[0] = True
        gapped = _subset(bars, holes)
        e_g, k_g = p09._rerun_edge(detector, gapped, ctx.horizon)
        tests.append(
            _rec(
                ctx,
                "missing_data_blocks",
                "remove five blocks of 1% of the bars and re-detect",
                "sign kept",
                _st(None if k_g < 20 else bool(np.sign(e_g) == sign)),
                actual=f"edge {e_g:.4f} on {k_g} events",
                edge_atr=e_g,
                n=k_g,
            )
        )
        shifted = dataclasses.replace(bars, t=bars.t + 3600)
        e_tz, k_tz = p09._rerun_edge(detector, shifted, ctx.horizon)
        tests.append(
            _rec(
                ctx,
                "timezone_shift",
                "re-detect with every timestamp moved one hour",
                "a price-structure finding does not depend on the clock label",
                _st(None if k_tz < 20 else bool(np.sign(e_tz) == sign)),
                actual=f"edge {e_tz:.4f} on {k_tz} events",
                edge_atr=e_tz,
                n=k_tz,
            )
        )
        dup = _duplicate(bars, rng)
        e_d, k_d = p09._rerun_edge(detector, dup, ctx.horizon)
        tests.append(
            _rec(
                ctx,
                "duplicate_candle_injection",
                "repeat 1% of candles and re-detect",
                "sign kept",
                _st(None if k_d < 20 else bool(np.sign(e_d) == sign)),
                actual=f"edge {e_d:.4f} on {k_d} events",
                edge_atr=e_d,
                n=k_d,
            )
        )
        rw = synthetic_walk(
            n,
            seed=ctx.seed + 101,
            instrument=bars.instrument + "_CONTROL",
            timeframe=bars.timeframe,
            price=float(bars.close[0]),
            vol=float(np.nanstd(np.diff(np.log(bars.close)))),
        )
        ri, rd = detector(rw)
        if len(ri) >= 30:
            rfwd = signed_target(rw, ctx.horizon, chrono_split(len(rw)).train.stop)
            v = validation.validate(rw, ri, rd, horizon=ctx.horizon, seed=ctx.seed, fwd=rfwd)
            p_rw = v["train"]["p"]
            tests.append(
                _rec(
                    ctx,
                    "randomized_control",
                    "run the same detector on a volatility-matched random walk",
                    "no significant edge on data with no structure",
                    _st(not (p_rw < 0.01)),
                    actual=f"random-walk train p = {p_rw:.4f}",
                    p=p_rw,
                    n=int(len(ri)),
                )
            )
        else:
            tests.append(
                _rec(
                    ctx,
                    "randomized_control",
                    "random walk",
                    "",
                    "not_applicable",
                    "too few events on the control",
                )
            )
        for name, src in (other_sources or {}).items():
            cut = src.slice(0, int(np.searchsorted(src.t, bars.t[-1], side="right")))
            e_s, k_s = p09._rerun_edge(detector, cut, ctx.horizon)
            tests.append(
                _rec(
                    ctx,
                    "source_change",
                    f"re-detect on the same instrument from {name}",
                    "sign kept on another provider's bars",
                    _st(None if k_s < 20 else bool(np.sign(e_s) == sign)),
                    actual=f"edge {e_s:.4f} on {k_s} events",
                    source=name,
                    edge_atr=e_s,
                    n=k_s,
                )
            )
        if not other_sources:
            tests.append(
                _rec(ctx, "source_change", "", "", "not_applicable", "no second source supplied")
            )
    else:
        for name in (
            "missing_data_blocks",
            "timezone_shift",
            "duplicate_candle_injection",
            "randomized_control",
            "source_change",
        ):
            tests.append(
                _rec(ctx, name, "", "", "not_applicable", "no re-runnable detector or no edge")
            )
    tests.append(
        _rec(
            ctx,
            "survivorship",
            "instrument universe check",
            "",
            "not_applicable",
            "single-instrument price history; survivorship applies to universes, and the "
            "user selects instruments explicitly",
        )
    )
    return verdict(ctx, tests, grade, edge, k)


def _subset(bars: Bars, keep: np.ndarray) -> Bars:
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


def _duplicate(bars: Bars, rng: np.random.Generator) -> Bars:
    n = len(bars)
    order = np.arange(n)
    rep = np.sort(rng.choice(n, max(1, n // 100), replace=False))
    order = np.sort(np.concatenate([order, rep]))
    # A duplicated candle keeps its own timestamp + 1 s so the series stays sorted.
    t = bars.t[order].copy()
    t[1:][np.diff(order) == 0] += 1
    return dataclasses.replace(
        bars,
        t=t,
        open=bars.open[order],
        high=bars.high[order],
        low=bars.low[order],
        close=bars.close[order],
        volume=bars.volume[order],
        spread=None if bars.spread is None else bars.spread[order],
    )


_DOWN = {
    "robust_under_adversarial_testing": "walk_forward_validated",
    "walk_forward_validated": "preliminary",
    "out_of_sample_validated": "preliminary",
    "statistically_supported": "preliminary",
    "preliminary": "inconclusive",
    "experimental": "inconclusive",
}


def verdict(
    ctx: StudyContext, tests: list[dict[str, Any]], grade: str, edge: float, n: int
) -> dict[str, Any]:
    applicable = [t for t in tests if t["status"] != "not_applicable"]
    failed = [t for t in applicable if t["status"] == "failed"]
    critical = [t["test"] for t in failed if t["critical"]]
    if critical:
        new_grade, outcome = "rejected", "rejected"
    elif failed:
        new_grade, outcome = _DOWN.get(grade, grade), "downgraded"
    elif len(applicable) >= MIN_APPLICABLE and validation.at_least(grade, "walk_forward_validated"):
        new_grade, outcome = "robust_under_adversarial_testing", "upgraded"
    else:
        new_grade, outcome = grade, "unchanged"
    if ctx.series == "synthetic" and new_grade == "robust_under_adversarial_testing":
        new_grade, outcome = grade, "unchanged"
    return {
        **ctx.head(),
        "version": VERSION,
        "edge_atr": edge,
        "events": n,
        "tests": tests,
        "applicable": len(applicable),
        "failed": [t["test"] for t in failed],
        "critical_failures": critical,
        "grade_before": grade,
        "grade_after": new_grade,
        "outcome": outcome,
        "rules": [
            "a failed critical test rejects",
            "any other failure moves the grade down",
            f"robust needs no failure, >= {MIN_APPLICABLE} applicable tests and a "
            "walk-forward validated grade",
            "a test that did not run is not_applicable, never passed",
        ],
    }
