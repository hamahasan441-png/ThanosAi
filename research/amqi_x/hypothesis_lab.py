"""Autonomous Hypothesis Lab: deterministic generation, formal
specification, testing and a recorded lifecycle.

No language model is involved. Generators work on structured features
computed causally by ``research.discovery.features``:

| Generator | What it proposes |
| --- | --- |
| ``conditional`` | one feature at a training-split extreme (10th/90th percentile) |
| ``interaction`` | two of the strongest single conditions together |
| ``regime`` | a condition inside a Phase 09 volatility state |
| ``rule_induction`` | the leaves of a depth-2 regression tree fitted on the training split |
| ``symbolic`` | a product, difference or ratio of two standardised features at its |
|              | extreme (a small symbolic regression) |
| ``temporal`` | a condition that held ``k`` bars earlier (lagged relationship) |
| ``replication`` | a motif or grammar sequence found elsewhere, re-tested on this dataset |

Thresholds come from the training split, so a hypothesis never uses later
data. Events are the bars where a condition starts to hold (onsets), so one
long episode is one event. A hypothesis whose exact rule already failed on
data reaching at least as far is skipped (Phase 08 negative knowledge);
newer data is a reason to test again.
"""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np

from research.amqi_x.knowledge import KnowledgeStore, digest
from research.amqi_x.study import ALPHA, LIMITATIONS, MIN_EVENTS, StudyContext, evaluate
from research.discovery.discovery import chrono_split
from research.discovery.features import compute
from research.intelligence import regimes

VERSION = "12.0"
LAB_FEATURES = (
    "ret1",
    "ret5",
    "rsi14",
    "natr14",
    "er20",
    "z20",
    "range_atr",
    "body_ratio",
    "volume_z20",
    "vol20",
)
GENERATORS = (
    "conditional",
    "interaction",
    "regime",
    "rule_induction",
    "symbolic",
    "temporal",
    "replication",
)
MAX_HYPOTHESES = 80


def onsets(mask: np.ndarray) -> np.ndarray:
    m = np.asarray(mask, dtype=bool)
    prev = np.concatenate(([False], m[:-1]))
    return np.flatnonzero(m & ~prev)


def _features(ctx: StudyContext) -> dict[str, np.ndarray]:
    raw = compute(ctx.bars, [f for f in LAB_FEATURES])
    if not (np.isfinite(ctx.bars.volume).all() and ctx.bars.volume.sum() > 0):
        raw.pop("volume_z20", None)
    return raw


def _cond_mask(feats: dict[str, np.ndarray], cond: dict[str, Any], derived: dict) -> np.ndarray:
    x = derived[cond["feature"]] if cond["feature"] in derived else feats[cond["feature"]]
    lag = int(cond.get("lag", 0))
    if lag:
        x = np.concatenate((np.full(lag, np.nan), x[:-lag]))
    with np.errstate(invalid="ignore"):
        return x <= cond["value"] if cond["op"] == "<=" else x >= cond["value"]


def _spec(
    ctx: StudyContext,
    generator: str,
    conditions: list[dict[str, Any]],
    question: str,
    *,
    regime: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body = {
        "generator": generator,
        "conditions": [
            {k: v for k, v in c.items() if k != "value"} for c in conditions
        ],  # quantile levels, not values: the rule is portable across datasets
        "regime": regime,
        "horizon": ctx.horizon,
    } | (extra or {})
    fp = digest(body)[:24]
    formal = " AND ".join(
        f"{c['feature']}[t-{c.get('lag', 0)}] {c['op']} Q{int(c['quantile'] * 100)}(train) "
        f"= {c['value']:.6g}"
        for c in conditions
    )
    if regime:
        formal += f" AND volatility_state[t] = {regime}"
    return {
        "hypothesis_id": f"hy_{fp}_{digest(ctx.label)[:8]}",
        "fingerprint": fp,
        "generator": generator,
        "research_question": question,
        "formal_definition": f"E_t = onset of [{formal}]; Y_t = (C[t+{ctx.horizon}] - C[t]) / "
        f"ATR14[t]; test E[d * Y | E] - E[d] * E[Y] = 0 at confirmation bars t",
        "instrument": ctx.instrument,
        "timeframe": ctx.timeframe,
        "input_features": sorted({c["feature"] for c in conditions}),
        "conditions": conditions,
        "regime": regime,
        "expected_observation": "forward ATR-scaled return after the event differs from the "
        "unconditional forward return in the training direction",
        "null_hypothesis": "events are a random subset of bars: mean signed forward return "
        "equals the baseline",
        "alternative_hypothesis": "the mean signed forward return after events differs from "
        "the baseline (two-sided on the training split, one-sided in the training direction "
        "out of sample)",
        "test_methodology": "random-subset z test (Phase 08) per split, Benjamini-Hochberg with "
        "the ledger's effective trial count, Phase 09 evidence ladder, sealed final holdout",
        "feasibility_criteria": f"at least {MIN_EVENTS} training events and power >= 0.8 at "
        "0.1 ATR, otherwise 'requires_more_data' or 'inconclusive'",
        "confounders": [
            "volatility regime (events may cluster in high-volatility periods)",
            "trend state",
            "time of day / session",
            "overlapping forward windows between nearby events",
        ],
        "leakage_risks": [
            "thresholds are training quantiles only",
            "features at t use bars <= t; outcome starts at the close of t",
            "a sealed holdout is never used for selection",
        ],
        "validation_design": "60/20/20 chronological split of the research region with a "
        "20-bar embargo, 5 walk-forward windows, circular-shift control, then the sealed "
        "15% holdout for findings at out_of_sample_validated or better",
        "acceptance_criteria": "q < 0.05 on train, same sign on validation and test with "
        "combined one-sided p < 0.05, and the holdout does not reverse the sign",
        "rejection_criteria": "no effect although the test could detect 0.1 ATR, a sign "
        "reversal out of sample, or a failed adversarial challenge",
        "dataset_lineage": [ctx.label],
        "algorithm_version": VERSION,
    }


def _quantile_conditions(feats: dict[str, np.ndarray], train: slice) -> list[dict[str, Any]]:
    out = []
    for name in sorted(feats):
        x = feats[name][train]
        x = x[np.isfinite(x)]
        if len(x) < 200 or np.nanstd(x) == 0:
            continue
        for q, op in ((0.1, "<="), (0.9, ">=")):
            out.append(
                {"feature": name, "op": op, "quantile": q, "value": float(np.quantile(x, q))}
            )
    return out


def _tree_leaves(
    feats: dict[str, np.ndarray], y: np.ndarray, train: slice, min_leaf: int = 100
) -> list[list[dict[str, Any]]]:
    names = sorted(feats)

    def best_split(mask: np.ndarray) -> dict[str, Any] | None:
        best = None
        yy = y[mask]
        base = np.nansum((yy - np.nanmean(yy)) ** 2)
        for name in names:
            x = feats[name]
            vals = x[mask]
            ok = np.isfinite(vals) & np.isfinite(yy)
            if ok.sum() < 2 * min_leaf:
                continue
            for q in (0.2, 0.35, 0.5, 0.65, 0.8):
                cut = float(np.quantile(vals[ok], q))
                left = ok & (vals <= cut)
                right = ok & (vals > cut)
                if left.sum() < min_leaf or right.sum() < min_leaf:
                    continue
                sse = ((yy[left] - yy[left].mean()) ** 2).sum() + (
                    (yy[right] - yy[right].mean()) ** 2
                ).sum()
                gain = base - sse
                if best is None or gain > best["gain"]:
                    best = {"feature": name, "value": cut, "quantile": q, "gain": float(gain)}
        return best

    n = len(y)
    root_mask = np.zeros(n, dtype=bool)
    root_mask[train] = True
    root = best_split(root_mask)
    if root is None:
        return []
    leaves = []
    x = feats[root["feature"]]
    for op in ("<=", ">="):
        with np.errstate(invalid="ignore"):
            side = root_mask & (x <= root["value"] if op == "<=" else x > root["value"])
        c1 = {
            "feature": root["feature"],
            "op": op,
            "quantile": root["quantile"],
            "value": root["value"],
        }
        child = best_split(side)
        if child is None:
            continue
        for op2 in ("<=", ">="):
            c2 = {
                "feature": child["feature"],
                "op": op2,
                "quantile": child["quantile"],
                "value": child["value"],
            }
            leaves.append([c1, c2])
    return leaves


def generate(
    ctx: StudyContext,
    *,
    generators: tuple[str, ...] = GENERATORS,
    replications: list[dict[str, Any]] | None = None,
    limit: int = MAX_HYPOTHESES,
) -> tuple[list[dict[str, Any]], dict[str, np.ndarray], dict[str, np.ndarray]]:
    """Hypothesis specs plus the feature and derived arrays they refer to."""
    feats = _features(ctx)
    split = chrono_split(len(ctx.research))
    train = split.train
    y = ctx.fwd.copy()
    y[split.train.stop :] = np.nan  # selection sees training outcomes only
    derived: dict[str, np.ndarray] = {}
    singles = _quantile_conditions(feats, train)
    specs: list[dict[str, Any]] = []

    def strength(cond: dict[str, Any]) -> float:
        idx = onsets(_cond_mask(feats, cond, derived))
        idx = idx[idx < train.stop]
        v = y[idx]
        v = v[np.isfinite(v)]
        return (
            float(abs(v.mean()) * np.sqrt(len(v)) / (np.nanstd(y[train]) or 1))
            if len(v) > 5
            else 0.0
        )

    if "conditional" in generators:
        for c in singles:
            specs.append(
                _spec(
                    ctx,
                    "conditional",
                    [c],
                    f"Does {ctx.instrument} move differently after {c['feature']} reaches its "
                    f"training {int(c['quantile'] * 100)}th percentile?",
                )
            )
    ranked = sorted(singles, key=strength, reverse=True)
    if "interaction" in generators:
        top = ranked[:6]
        for a, b in itertools.combinations(top, 2):
            if a["feature"] == b["feature"]:
                continue
            specs.append(
                _spec(
                    ctx,
                    "interaction",
                    [a, b],
                    f"Do {a['feature']} and {b['feature']} extremes together carry information "
                    "that neither carries alone?",
                )
            )
    if "regime" in generators:
        vol = regimes.rule_states(ctx.bars)["volatility"]
        derived_regime = vol
        for c in ranked[:4]:
            for state in ("low", "high"):
                s = _spec(
                    ctx,
                    "regime",
                    [c],
                    f"Does the {c['feature']} condition behave differently in "
                    f"{state}-volatility regimes?",
                    regime=state,
                )
                s["_regime_mask"] = derived_regime == state
                specs.append(s)
    if "rule_induction" in generators:
        for leaf in _tree_leaves(feats, y, train):
            specs.append(
                _spec(
                    ctx,
                    "rule_induction",
                    leaf,
                    "Is a regression-tree leaf fitted on the training split a stable "
                    "conditional behaviour?",
                )
            )
    if "symbolic" in generators:
        names = sorted(feats)
        mu = {k: float(np.nanmean(feats[k][train])) for k in names}
        sd = {k: float(np.nanstd(feats[k][train])) or 1.0 for k in names}
        z = {k: (feats[k] - mu[k]) / sd[k] for k in names}
        scored = []
        for a, b in itertools.combinations(names, 2):
            for op in ("*", "-", "/"):
                with np.errstate(invalid="ignore", divide="ignore"):
                    e = z[a] * z[b] if op == "*" else (z[a] - z[b] if op == "-" else z[a] / z[b])
                e = np.where(np.isfinite(e), e, np.nan)
                ok = np.isfinite(e[train]) & np.isfinite(y[train])
                if ok.sum() < 300 or np.std(e[train][ok]) == 0:
                    continue
                r = float(np.corrcoef(e[train][ok], y[train][ok])[0, 1])
                scored.append((abs(r), f"({a}{op}{b})", e))
        for _, name, e in sorted(scored, key=lambda s: -s[0])[:3]:
            derived[name] = e
            xs = e[train][np.isfinite(e[train])]
            for q, opn in ((0.1, "<="), (0.9, ">=")):
                c = {"feature": name, "op": opn, "quantile": q, "value": float(np.quantile(xs, q))}
                specs.append(
                    _spec(
                        ctx,
                        "symbolic",
                        [c],
                        f"Is the expression {name} (standardised features, chosen by training "
                        "correlation) informative at its extreme?",
                    )
                )
    if "temporal" in generators:
        for c in ranked[:3]:
            for lag in (3, 5, 10):
                lc = dict(c, lag=lag)
                specs.append(
                    _spec(
                        ctx,
                        "temporal",
                        [lc],
                        f"Does the {c['feature']} condition matter {lag} bars later?",
                    )
                )
    for rep in replications or []:
        s = _spec(
            ctx,
            "replication",
            [],
            f"Does {rep['source_title']} replicate on {ctx.label}?",
            extra={"replicates": rep["source_key"]},
        )
        s["formal_definition"] = rep["definition"]
        s["_idx"] = rep["idx"]
        s["source_record"] = rep.get("source_record")
        specs.append(s)
    seen: set[str] = set()
    unique = []
    for s in specs:
        if s["fingerprint"] not in seen:
            seen.add(s["fingerprint"])
            unique.append(s)
    return unique[:limit], feats, derived


def events(spec: dict[str, Any], feats: dict, derived: dict, n: int) -> np.ndarray:
    if "_idx" in spec:
        return np.asarray(spec["_idx"], dtype=int)
    mask = np.ones(n, dtype=bool)
    for c in spec["conditions"]:
        mask &= _cond_mask(feats, c, derived)
    if "_regime_mask" in spec:
        mask &= spec["_regime_mask"]
    idx = onsets(mask)
    return idx[idx < n - 1]


def run(
    ctx: StudyContext,
    store: KnowledgeStore | None = None,
    *,
    generators: tuple[str, ...] = GENERATORS,
    replications: list[dict[str, Any]] | None = None,
    limit: int = MAX_HYPOTHESES,
) -> list[dict[str, Any]]:
    specs, feats, derived = generate(
        ctx, generators=generators, replications=replications, limit=limit
    )
    n = len(ctx.bars)
    tested, skipped = [], []
    for s in specs:
        if store is not None:
            if store.state(s["hypothesis_id"]) is None:
                store.transition(s["hypothesis_id"], "proposed", f"generated by {s['generator']}")
            prior = store.known_failure(
                s["fingerprint"], ctx.instrument, ctx.timeframe, ctx.data_end
            )
            if prior is not None:
                skipped.append({"spec": s, "prior": prior})
                continue
        idx = events(s, feats, derived, n)
        tested.append((s, idx))
    cands = [
        {
            "key": s["hypothesis_id"],
            "idx": idx,
            "dirs": None,
            "refit": refitter(s, feats, derived, n),
        }
        for s, idx in tested
    ]
    graded = {g["key"]: g for g in evaluate(ctx, cands, family="hypothesis")} if cands else {}
    out = []
    for s, idx in tested:
        g = graded[s["hypothesis_id"]]
        feas = g["feasibility"]
        state = g["grade"]
        if store is not None:
            advance(store, s["hypothesis_id"], state, g["reasons"], g["confidence"], feas)
            if state == "rejected":
                store.record_negative(
                    fingerprint=s["fingerprint"],
                    kind="hypothesis",
                    hypothesis=s["research_question"],
                    method=s["generator"],
                    instrument=ctx.instrument,
                    timeframe=ctx.timeframe,
                    dataset=ctx.label,
                    data_end=ctx.data_end,
                    reason="; ".join(g["reasons"])[:500],
                    failed_tests=["evidence_ladder"],
                    metrics=g["confidence"],
                    conditions={"conditions": s["conditions"], "regime": s["regime"]},
                )
        public = {k: v for k, v in s.items() if not k.startswith("_")}
        out.append(
            {
                **ctx.head(),
                "kind": "hypothesis",
                "key": s["hypothesis_id"],
                "title": s["research_question"],
                "spec": public,
                "events": int(len(idx)),
                "grade": state,
                "reasons": g["reasons"],
                "direction": g["direction"],
                "confidence": g["confidence"],
                "feasibility": feas,
                "holdout": g["holdout"],
                "idx": idx,
                "limitations": LIMITATIONS
                + [
                    "a supported hypothesis is a statistical regularity, not a causal mechanism",
                    f"alpha {ALPHA}; the family size grows with every trial on this dataset",
                ],
            }
        )
    for sk in skipped:
        s = sk["spec"]
        out.append(
            {
                **ctx.head(),
                "kind": "hypothesis",
                "key": s["hypothesis_id"],
                "title": s["research_question"],
                "spec": {k: v for k, v in s.items() if not k.startswith("_")},
                "grade": "rejected",
                "skipped": True,
                "reasons": [
                    "negative knowledge: this rule already failed on data reaching "
                    f"{sk['prior'].get('data_end')}; not re-tested on the same data"
                ],
                "confidence": {},
                "limitations": LIMITATIONS,
            }
        )
    return out


def advance(
    store: KnowledgeStore,
    hid: str,
    target: str,
    reasons: list[str],
    evidence: dict[str, Any],
    feasibility: dict[str, Any],
) -> None:
    """Walk the lifecycle to ``target``, recording every step with its reason."""
    if store.state(hid) is None:
        store.transition(hid, "proposed", "generated")
    if store.state(hid) == "proposed":
        store.transition(hid, "feasibility_checking", "checking sample size and power", feasibility)
    if store.state(hid) == "feasibility_checking":
        if target == "requires_more_data":
            store.transition(hid, target, "; ".join(reasons)[:2000], evidence)
            return
        store.transition(hid, "experimental", "feasible; testing", feasibility)
    current = store.state(hid)
    if current not in ("superseded",) and target != current:
        store.transition(hid, target, "; ".join(reasons)[:2000], evidence)


def refitter(spec: dict[str, Any], feats: dict, derived: dict, n: int):
    """Re-select a condition rule on a training mask for purged cross-validation.

    Thresholds are recomputed at the same quantile levels from the masked rows
    only; the feature choice stays as generated. Symbolic, replication and
    precomputed specs have no refit (their rule is scored fixed).
    """
    conds = spec.get("conditions") or []
    if (
        spec.get("generator") in ("symbolic", "replication")
        or "_idx" in spec
        or not conds
        or any("quantile" not in c or c["feature"] in derived for c in conds)
    ):
        return None

    def refit(train_mask: np.ndarray) -> np.ndarray:
        new = []
        for c in conds:
            x = feats[c["feature"]]
            lag = int(c.get("lag", 0))
            if lag:
                x = np.concatenate((np.full(lag, np.nan), x[:-lag]))
            v = x[: len(train_mask)][train_mask]
            v = v[np.isfinite(v)]
            if len(v) < 50:
                return np.array([], dtype=int)
            new.append({**c, "value": float(np.quantile(v, c["quantile"]))})
        return events({**spec, "conditions": new}, feats, derived, n)

    return refit


def detector_for(spec: dict[str, Any], direction: int):
    """A re-runnable detector for a condition hypothesis, with the training
    thresholds frozen. Symbolic and replication specs have none."""
    if spec.get("generator") in ("symbolic", "replication") or not spec.get("conditions"):
        return None
    conds = [dict(c) for c in spec["conditions"]]
    regime = spec.get("regime")

    def run(bars):
        feats = compute(bars, sorted({c["feature"] for c in conds}))
        mask = np.ones(len(bars), dtype=bool)
        for c in conds:
            mask &= _cond_mask(feats, c, {})
        if regime:
            mask &= regimes.rule_states(bars)["volatility"] == regime
        idx = onsets(mask)
        idx = idx[idx < len(bars) - 1]
        return idx, np.full(len(idx), float(direction or 1))

    return run


def ablations(spec: dict[str, Any], feats: dict, derived: dict, n: int) -> dict[str, np.ndarray]:
    """Event sets with one component removed, for the feature-removal attack."""
    out: dict[str, np.ndarray] = {}
    conds = spec.get("conditions") or []
    parts = [
        (f"{c['feature']} {c['op']} Q{int(c['quantile'] * 100)}", i) for i, c in enumerate(conds)
    ]
    if spec.get("regime"):
        parts.append((f"volatility_state = {spec['regime']}", -1))
    if len(parts) < 2:
        return out
    for label, i in parts:
        reduced = dict(spec)
        if i >= 0:
            reduced["conditions"] = [c for j, c in enumerate(conds) if j != i]
        else:
            reduced.pop("_regime_mask", None)
        out[label] = events(reduced, feats, derived, n)
    return out
