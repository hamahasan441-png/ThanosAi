"""Hypothesis engine.

Every hypothesis is a comparison of two groups of bars, A (the condition)
and B (the reference), on the same outcome: the direction-adjusted forward
move in ATR units at a fixed horizon. The test is fixed before any outcome
is read. It is selected on nothing: the groups come from causal event
detectors, and the outcome is compared on the training split (Welch,
Benjamini-Hochberg over the batch), then the sign must hold on validation
and on the untouched test split.

The engine can reject its own hypotheses. A rejected hypothesis goes into
negative knowledge, and the same test on the same data is not run again
unless one of ``RETEST_REASONS`` applies; the reason is stored with the new
test.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from statistics import NormalDist
from typing import Any

import numpy as np

from research.discovery import stats
from research.discovery.bars import Bars, dataset_label
from research.discovery.discovery import Split, chrono_split
from research.discovery.evidence import forward_atr_returns
from research.discovery.features import atr
from research.intelligence import liquidity, mtf, regimes, sessions, structure, validation
from research.intelligence.events import EventRecord

VERSION = "9.2"  # 9.2: acceptance also needs combined out-of-sample significance
OUTCOMES = ("accepted", "rejected", "inconclusive", "requires_more_data")
RETEST_REASONS = (
    "new_data",
    "different_instrument_or_timeframe",
    "regime_change",
    "material_modification",
    "previously_underpowered",
    "newer_method_version",
)
FIELDS = (
    "hypothesis_id",
    "statement",
    "template",
    "instrument",
    "timeframe",
    "source_observation",
    "rationale",
    "condition_group",
    "reference_group",
    "outcome_metric",
    "horizon",
    "null_hypothesis",
    "alternative_hypothesis",
    "test_method",
    "minimum_sample",
    "significance",
    "invalidation_criteria",
    "created_by",
    "method_version",
)


@dataclass
class Context:
    bars: Bars
    events: list[EventRecord]
    fwd: dict[int, np.ndarray]
    split: Split
    regime_label: np.ndarray
    related: dict[str, Bars]


def build_context(
    bars: Bars, *, related: dict[str, Bars] | None = None, horizons: tuple[int, ...] = (10,)
) -> Context:
    ev = structure.detect(bars) + liquidity.interactions(bars)
    res = regimes.classify(bars)
    return Context(
        bars=bars,
        events=ev,
        fwd={h: forward_atr_returns(bars, h) for h in horizons},
        split=chrono_split(len(bars)),
        regime_label=np.asarray(res.rules["environment"]).astype(str),
        related=related or {},
    )


def _by(ctx: Context, *names: str) -> list[EventRecord]:
    return [e for e in ctx.events if e.name in names]


def _preceded(target: list[EventRecord], prior: list[EventRecord], window: int, same_dir: bool):
    a, b = [], []
    pc = np.array(sorted(e.confirm for e in prior))
    pd = {e.confirm: e.direction for e in prior}
    for e in target:
        lo = np.searchsorted(pc, e.confirm - window)
        hi = np.searchsorted(pc, e.confirm, side="right")
        hits = pc[lo:hi]
        ok = any((pd[c] == e.direction) or not same_dir for c in hits)
        (a if ok else b).append(e)
    return a, b


def _idx(group: list[EventRecord]) -> tuple[np.ndarray, np.ndarray]:
    return (
        np.array([e.confirm for e in group], dtype=int),
        np.array([e.direction or 1 for e in group], dtype=float),
    )


# Templates return (A events, B events) or (A idx, A dirs, B idx, B dirs).
GroupFn = Callable[[Context], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]


def _sweep_then_shift(ctx: Context):
    shifts = _by(ctx, "mss_bull", "mss_bear", "internal_choch_bull", "internal_choch_bear")
    sweeps = _by(ctx, "liquidity_sweep")
    a, b = _preceded(shifts, sweeps, 10, same_dir=True)
    return (*_idx(a), *_idx(b))


def _compression_breakout(ctx: Context):
    brk = _by(ctx, "breakout_bull", "breakout_bear")
    comp = _by(ctx, "compression_start")
    a, b = _preceded(brk, comp, 30, same_dir=False)
    return (*_idx(a), *_idx(b))


def _failed_breakout_cluster(ctx: Context):
    fails = sorted(_by(ctx, "failed_breakout_bull", "false_breakdown"), key=lambda e: e.confirm)
    a, b = [], []
    for i, e in enumerate(fails):
        prior = [f for f in fails[:i] if e.confirm - 50 <= f.confirm < e.confirm]
        (a if prior else b).append(e)
    return (*_idx(a), *_idx(b))


def _high_vs_low_vol(ctx: Context):
    brk = _by(ctx, "breakout_bull", "breakout_bear")
    natr = atr(ctx.bars) / ctx.bars.close
    tr = natr[ctx.split.train]
    lo, hi = np.nanpercentile(tr, [33.3, 66.7]) if np.isfinite(tr).any() else (np.nan, np.nan)
    a = [e for e in brk if natr[e.confirm] >= hi]
    b = [e for e in brk if natr[e.confirm] <= lo]
    return (*_idx(a), *_idx(b))


def _htf_alignment(ctx: Context, htf: str = "H4"):
    fr = mtf.frames(ctx.bars, [htf])
    if htf not in fr:
        return (np.array([], int), np.array([]), np.array([], int), np.array([]))
    tc = mtf.TemporalContext(ctx.bars, fr)
    trend = tc.layers[htf]["trend"]
    bos = _by(
        ctx, "internal_bos_bull", "internal_bos_bear", "external_bos_bull", "external_bos_bear"
    )
    a = [e for e in bos if trend[e.confirm] == e.direction]
    b = [e for e in bos if trend[e.confirm] == -e.direction]
    return (*_idx(a), *_idx(b))


def _session_fn(name: str) -> GroupFn:
    def fn(ctx: Context):
        lab = sessions.session_labels(ctx.bars.t)
        n = len(ctx.bars)
        idx = np.arange(n)
        # Forward moves overlap for ``horizon`` bars; sample one bar in every
        # ``horizon`` so the groups hold non-overlapping outcomes.
        stride = min(ctx.fwd) if ctx.fwd else 10
        keep = idx % stride == 0
        a = idx[keep & (lab == name)]
        b = idx[keep & (lab != name)]
        return a, np.ones(len(a)), b, np.ones(len(b))

    return fn


def _divergence_fn(other: str) -> GroupFn:
    def fn(ctx: Context):
        from research.intelligence import crossmarket

        b_bars = ctx.related.get(other)
        empty = (np.array([], int), np.array([]), np.array([], int), np.array([]))
        if b_bars is None:
            return empty
        al = crossmarket.align(ctx.bars, b_bars)
        if not al["available"]:
            return empty
        ca, cb, ia = al["close_a"], al["close_b"], al["ia"]
        a_idx, a_dir, b_idx, b_dir = [], [], [], []
        for i in range(20, len(ca)):
            hi_a = ca[i] > ca[i - 20 : i].max()
            lo_a = ca[i] < ca[i - 20 : i].min()
            if not (hi_a or lo_a):
                continue
            d = 1 if hi_a else -1
            confirmed = cb[i] > cb[i - 20 : i].max() if hi_a else cb[i] < cb[i - 20 : i].min()
            (b_idx if confirmed else a_idx).append(int(ia[i]))
            (b_dir if confirmed else a_dir).append(d)
        return (
            np.array(a_idx, int),
            np.array(a_dir, float),
            np.array(b_idx, int),
            np.array(b_dir, float),
        )

    return fn


TEMPLATES: dict[str, dict[str, Any]] = {
    "sweep_then_structure_shift": {
        "fn": _sweep_then_shift,
        "statement": "A structure shift preceded within 10 bars by a liquidity sweep in the same "
        "direction moves further in its direction than a shift without a sweep",
        "observation": "liquidity sweeps and structure shifts often appear together on charts",
        "a": "MSS / internal CHoCH confirmed within 10 bars after a same-direction sweep",
        "b": "MSS / internal CHoCH with no such sweep",
    },
    "compression_breakout_follow_through": {
        "fn": _compression_breakout,
        "statement": "Range breakouts within 30 bars of a compression start follow through "
        "further than other breakouts",
        "observation": "volatility compression is commonly said to precede expansion",
        "a": "breakout confirmed within 30 bars after compression_start",
        "b": "other breakouts",
    },
    "failed_breakout_cluster_reversal": {
        "fn": _failed_breakout_cluster,
        "statement": "A failed breakout that follows another failed breakout within 50 bars "
        "reverses further than an isolated one",
        "observation": "clusters of failed breakouts mark contested levels",
        "a": "failed breakout with another in the previous 50 bars",
        "b": "isolated failed breakout",
    },
    "breakout_high_vs_low_volatility": {
        "fn": _high_vs_low_vol,
        "statement": "Breakouts in the top volatility tercile follow through differently from "
        "breakouts in the bottom tercile",
        "observation": "breakout behaviour is said to depend on volatility",
        "a": "breakout with NATR14 >= train 67th percentile",
        "b": "breakout with NATR14 <= train 33rd percentile",
    },
    "htf_trend_alignment": {
        "fn": _htf_alignment,
        "statement": "Break-of-structure events aligned with the last closed H4 structure trend "
        "follow through further than counter-trend ones",
        "observation": "traders weight higher-timeframe trend",
        "a": "BOS in the direction of the closed H4 trend",
        "b": "BOS against the closed H4 trend",
    },
}
for _s in sessions.LABELS:
    TEMPLATES[f"session_{_s}_magnitude"] = {
        "fn": _session_fn(_s),
        "statement": f"Absolute forward moves starting in the {_s} session differ from other bars",
        "observation": "session behaviour differs by instrument",
        "a": f"bars labelled {_s}",
        "b": "all other bars",
        "abs_outcome": True,
    }


def fingerprint(template: str, instrument: str, timeframe: str, horizon: int, params: Any) -> str:
    blob = json.dumps([template, instrument, timeframe, horizon, params], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def make(
    template: str,
    bars: Bars,
    *,
    horizon: int = 10,
    params: dict[str, Any] | None = None,
    created_by: str = "hypothesis_engine",
    related: str | None = None,
) -> dict[str, Any]:
    spec = spec_for(template)
    fp = fingerprint(
        template, bars.instrument, bars.timeframe, horizon, {**(params or {}), "related": related}
    )
    metric = (
        f"|forward close move| over {horizon} bars in ATR14 units"
        if spec.get("abs_outcome")
        else f"direction-adjusted forward close move over {horizon} bars in ATR14 units"
    )
    h = {
        "hypothesis_id": "hyp_" + fp[:16],
        "fingerprint": fp,
        "statement": spec["statement"],
        "template": template,
        "instrument": bars.instrument,
        "timeframe": bars.timeframe,
        "source_observation": spec["observation"],
        "rationale": "generated from a fixed template; groups come from causal detectors",
        "condition_group": spec["a"],
        "reference_group": spec["b"],
        "outcome_metric": metric,
        "horizon": horizon,
        "null_hypothesis": "mean outcome of A equals mean outcome of B",
        "alternative_hypothesis": "means differ (two-sided); the sign must persist out of sample",
        "test_method": "Welch z on the training split; Benjamini-Hochberg over the batch; "
        "same sign on validation and test (>= 10 per group each); MDE from training variance",
        "minimum_sample": 30,
        "significance": 0.05,
        "invalidation_criteria": [
            "q >= 0.05 with power to detect 0.1 ATR",
            "validation or test difference has the opposite sign",
        ],
        "created_by": created_by,
        "method_version": VERSION,
        "related_instrument": related,
        "params": params or {},
        "created_at": time.time(),
    }
    return h


def _divergence_spec(sym: str) -> dict[str, Any]:
    return {
        "fn": _divergence_fn(sym),
        "statement": f"A 20-bar extreme not confirmed by {sym} behaves differently from "
        "one that is confirmed",
        "observation": "cross-market divergence is watched as a warning sign",
        "a": f"20-bar closing extreme with no matching {sym} extreme",
        "b": f"20-bar closing extreme matched by {sym}",
    }


def spec_for(template: str) -> dict[str, Any]:
    """Fixed templates, plus ``divergence_with_<SYMBOL>`` built per symbol."""
    if template in TEMPLATES:
        return TEMPLATES[template]
    if template.startswith("divergence_with_"):
        return _divergence_spec(template.removeprefix("divergence_with_"))
    raise KeyError(f"unknown hypothesis template {template!r}")


def generate(bars: Bars, related: dict[str, Bars] | None = None, horizon: int = 10) -> list[dict]:
    hs = [make(t, bars, horizon=horizon) for t in TEMPLATES]
    for sym in sorted(related or {}):
        hs.append(make(f"divergence_with_{sym}", bars, horizon=horizon, related=sym))
    return hs


def _region_vals(vals: np.ndarray, idx: np.ndarray, region: slice) -> np.ndarray:
    m = (idx >= region.start) & (idx < region.stop)
    v = vals[m]
    return v[np.isfinite(v)]


def measure(h: dict[str, Any], ctx: Context) -> dict[str, Any]:
    spec = spec_for(h["template"])
    fwd = ctx.fwd.get(h["horizon"])
    if fwd is None:
        fwd = forward_atr_returns(ctx.bars, h["horizon"])
    a_idx, a_dir, b_idx, b_dir = spec["fn"](ctx)

    def outcome(idx: np.ndarray, d: np.ndarray) -> np.ndarray:
        if not len(idx):
            return np.array([])
        v = fwd[idx]
        return np.abs(v) if spec.get("abs_outcome") else d * v

    va, vb = outcome(a_idx, a_dir), outcome(b_idx, b_dir)
    out: dict[str, Any] = {"groups": {"a": int(len(a_idx)), "b": int(len(b_idx))}}
    for name, region in (
        ("train", ctx.split.train),
        ("validation", ctx.split.validation),
        ("test", ctx.split.test),
    ):
        x, y = _region_vals(va, a_idx, region), _region_vals(vb, b_idx, region)
        diff, p = mtf._welch(x, y)
        out[name] = {
            "n_a": int(len(x)),
            "n_b": int(len(y)),
            "mean_a": float(x.mean()) if len(x) else None,
            "mean_b": float(y.mean()) if len(y) else None,
            "difference": diff,
            "p": p,
        }
    x = _region_vals(va, a_idx, ctx.split.train)
    y = _region_vals(vb, b_idx, ctx.split.train)
    sd = float(np.sqrt((x.var() + y.var()) / 2)) if len(x) > 1 and len(y) > 1 else float("nan")
    out["train"]["mde_atr"] = validation.mde(min(len(x), len(y)), sd) if len(x) and len(y) else None
    if len(x) >= 5 and len(y) >= 5:
        rng = np.random.default_rng(0)
        boots = [rng.choice(x, len(x)).mean() - rng.choice(y, len(y)).mean() for _ in range(500)]
        out["train"]["ci95"] = [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))]
    by_regime: dict[str, Any] = {}
    for r in sorted({str(s) for s in ctx.regime_label[a_idx]} if len(a_idx) else []):
        m = np.array([str(s) == r for s in ctx.regime_label[a_idx]])
        vals = va[m]
        vals = vals[np.isfinite(vals)]
        if len(vals) >= 10:
            by_regime[r] = {"n": int(len(vals)), "mean_a": float(vals.mean())}
    out["by_regime"] = by_regime
    years = (ctx.bars.t[a_idx] // (365.25 * 86400)).astype(int) + 1970 if len(a_idx) else []
    by_year = {}
    for y_ in sorted(set(int(v) for v in years)):
        m = years == y_
        vals = va[m]
        vals = vals[np.isfinite(vals)]
        if len(vals) >= 10:
            by_year[str(y_)] = {"n": int(len(vals)), "mean_a": float(vals.mean())}
    out["by_year"] = by_year
    return out


def decide(m: dict[str, Any], alpha: float = 0.05, min_n: int = 30) -> tuple[str, list[str]]:
    tr, va, te = m["train"], m["validation"], m["test"]
    q = tr.get("q", tr["p"])
    if tr["n_a"] < min_n or tr["n_b"] < min_n or not np.isfinite(tr["difference"]):
        return "requires_more_data", [f"train groups {tr['n_a']}/{tr['n_b']}; need {min_n} each"]
    if q >= alpha:
        mde = tr.get("mde_atr")
        if tr["p"] < alpha:
            return "inconclusive", [f"nominal p={tr['p']:.3g} but q={q:.3g} after correction"]
        if mde is not None and mde <= 0.1:
            return "rejected", [f"q={q:.3g}; test could detect {mde:.3f} ATR and found nothing"]
        return "inconclusive", [f"q={q:.3g}; underpowered (MDE {mde})"]
    sign = np.sign(tr["difference"])
    for name, r in (("validation", va), ("test", te)):
        if r["n_a"] < 10 or r["n_b"] < 10 or not np.isfinite(r["difference"]):
            return "inconclusive", [f"train q={q:.3g}; {name} has too few events to confirm"]
        if np.sign(r["difference"]) != sign:
            return "rejected", [f"train q={q:.3g} but the {name} difference has the opposite sign"]
    # Two holdouts agree in sign by chance a quarter of the time, so the sign
    # alone is not confirmation: combine their one-sided p-values (Stouffer)
    # in the training direction and require that to be significant too.
    p_oos = oos_combined_p(sign, va, te)
    if p_oos >= alpha:
        return "inconclusive", [
            f"train q={q:.3g}; validation and test have the same sign but their combined "
            f"one-sided p={p_oos:.3g} is not significant"
        ]
    return "accepted", [
        f"train difference {tr['difference']:+.3f} ATR, q={q:.3g}; same sign on validation "
        f"and test, combined one-sided out-of-sample p={p_oos:.3g}"
    ]


def oos_combined_p(sign: float, *splits: dict[str, Any]) -> float:
    norm = NormalDist()
    z = []
    for r in splits:
        p = float(r["p"]) if np.isfinite(r.get("p", np.nan)) else 1.0
        one = p / 2 if np.sign(r["difference"]) == sign else 1 - p / 2
        z.append(norm.inv_cdf(1 - min(max(one, 1e-12), 1 - 1e-12)))
    return float(1 - norm.cdf(sum(z) / np.sqrt(len(z))))


def retest_reason(
    previous: list[dict[str, Any]],
    *,
    data_end: int,
    regime_now: str | None,
    requested: str | None = None,
) -> tuple[bool, str]:
    """Decide whether a hypothesis may be tested again, and why."""
    if not previous:
        return True, "first_test"
    if requested == "material_modification":
        return True, requested
    last_end = max(p["data_end"] for p in previous)
    if data_end > last_end:
        return True, "new_data"
    if any(p.get("method_version") != VERSION for p in previous):
        return True, "newer_method_version"
    latest = previous[0]
    if latest["outcome"] in ("inconclusive", "requires_more_data"):
        if latest.get("data_end") is not None and data_end > latest["data_end"]:
            return True, "previously_underpowered"
        return False, "previously underpowered on the same data: more data is needed first"
    if regime_now and latest.get("regime_at_end") and regime_now != latest["regime_at_end"]:
        return True, "regime_change"
    return False, f"already tested on the same data (outcome {latest['outcome']})"


class HypothesisEngine:
    def __init__(self, store: Any | None = None, agent: str = "hypothesis_engine") -> None:
        self.store = store
        self.agent = agent

    def run(
        self,
        bars: Bars,
        *,
        related: dict[str, Bars] | None = None,
        horizon: int = 10,
        templates: list[str] | None = None,
        requested_reason: str | None = None,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        ctx = ctx or build_context(bars, related=related, horizons=(horizon,))
        hyps = generate(bars, related, horizon)
        if templates:
            hyps = [h for h in hyps if h["template"] in templates]
        label = dataset_label(bars)
        data_end = int(bars.t[-1])
        regime_now = str(ctx.regime_label[-1]) if len(ctx.regime_label) else None
        tested, skipped = [], []
        for h in hyps:
            prev = self.store.previous_tests(h["fingerprint"]) if self.store else []
            allowed, reason = retest_reason(
                prev, data_end=data_end, regime_now=regime_now, requested=requested_reason
            )
            if not allowed:
                skipped.append({"hypothesis_id": h["hypothesis_id"], "reason": reason})
                continue
            h["_retest_reason"] = reason
            h["_measure"] = measure(h, ctx)
            tested.append(h)
        qs = stats.benjamini_hochberg([h["_measure"]["train"]["p"] for h in tested])
        results = []
        for h, q in zip(tested, qs, strict=True):
            m = h.pop("_measure")
            reason = h.pop("_retest_reason")
            m["train"]["q"] = float(q)
            outcome, why = decide(m)
            result = {
                "hypothesis_id": h["hypothesis_id"],
                "dataset": label,
                "series": bars.series,
                "data_end": data_end,
                "regime_at_end": regime_now,
                "outcome": outcome,
                "reasons": why,
                "measurement": m,
                "multiple_testing": f"Benjamini-Hochberg over {len(tested)} hypotheses",
                "retest_reason": reason,
                "method_version": VERSION,
                "tested_at": time.time(),
            }
            if self.store:
                self.store.save_hypothesis(h)
                result["test_id"] = self.store.record_hypothesis_test(h["hypothesis_id"], result)
                if outcome == "rejected":
                    self.store.add_negative(
                        fingerprint=h["fingerprint"],
                        kind="hypothesis",
                        hypothesis=h["statement"],
                        method=h["template"],
                        instrument=bars.instrument,
                        timeframe=bars.timeframe,
                        dataset=label,
                        data_end=data_end,
                        failure_reason="; ".join(why),
                        failed_tests=["hypothesis_test"],
                        metrics={
                            "train": m["train"],
                            "validation": m["validation"],
                            "test": m["test"],
                        },
                        conditions={"horizon": horizon, "series": bars.series},
                        agent=self.agent,
                        tags=["phase09", h["template"]],
                    )
            results.append({"hypothesis": h, "result": result})
        return {
            "dataset": label,
            "series": bars.series,
            "tested": len(results),
            "skipped": skipped,
            "results": results,
            "outcome_counts": {
                o: sum(r["result"]["outcome"] == o for r in results) for o in OUTCOMES
            },
        }
