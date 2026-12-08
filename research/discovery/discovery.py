"""Pattern discovery without a preconceived chart vocabulary.

Every candidate goes through the same ten steps (``EVALUATION_STEPS``) on a
chronological train / validation / test split. Only the train part is used
to find and fit a candidate; validation and test are touched once each.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field

import numpy as np

from research.discovery import stats
from research.discovery.bars import Bars
from research.discovery.evidence import forward_atr_returns
from research.discovery.features import atr, compute

EVALUATION_STEPS = [
    "1 define the candidate as a deterministic rule on causal features",
    "2 split chronologically into train / validation / test with an embargo",
    "3 measure the in-sample effect on train only",
    "4 compare with the unconditional baseline over the same bars",
    "5 significance against random subsets of train bars (analytic; permutation cross-check)",
    "6 confirm the sign and size on validation",
    "7 measure once on the untouched test split",
    "8 Benjamini-Hochberg correction across every candidate in the batch",
    "9 stability: the effect keeps its sign in most train sub-windows",
    "10 verdict with the reason for any rejection",
]


@dataclass
class Split:
    train: slice
    validation: slice
    test: slice
    embargo: int

    def to_dict(self) -> dict[str, int]:
        return {
            "train_end": self.train.stop,
            "validation_start": self.validation.start,
            "validation_end": self.validation.stop,
            "test_start": self.test.start,
            "embargo": self.embargo,
        }


def chrono_split(n: int, train: float = 0.6, validation: float = 0.2, embargo: int = 20) -> Split:
    a = int(n * train)
    b = int(n * (train + validation))
    return Split(slice(0, a), slice(a + embargo, b), slice(b + embargo, n), embargo)


@dataclass
class Candidate:
    candidate_id: str
    method: str
    description: str
    rule: dict[str, object]
    events: np.ndarray
    direction: np.ndarray
    steps: dict[str, object] = field(default_factory=dict)
    verdict: str = "pending"
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        out = asdict(self)
        out["events"] = int(len(self.events))
        out.pop("direction")
        out["direction_sign"] = int(np.sign(np.sum(self.direction))) or 1
        return out


def _cid(method: str, rule: dict[str, object]) -> str:
    blob = json.dumps({"m": method, "r": rule}, sort_keys=True, default=str)
    return "cand_" + hashlib.sha256(blob.encode()).hexdigest()[:16]


def _edge(fwd: np.ndarray, idx: np.ndarray, dirs: np.ndarray, region: slice) -> tuple[float, int]:
    mask = (idx >= region.start) & (idx < region.stop)
    base = fwd[region]
    base = base[np.isfinite(base)]
    if mask.sum() == 0 or len(base) == 0:
        return float("nan"), 0
    vals = dirs[mask] * fwd[idx[mask]]
    vals = vals[np.isfinite(vals)]
    if len(vals) == 0:
        return float("nan"), 0
    return float(vals.mean() - dirs[mask].mean() * base.mean()), int(len(vals))


def evaluate_candidates(
    bars: Bars,
    candidates: list[Candidate],
    *,
    horizon: int = 10,
    split: Split | None = None,
    alpha: float = 0.05,
    min_events: int = 30,
    seed: int = 0,
    n_perm: int = 1000,
) -> list[Candidate]:
    split = split or chrono_split(len(bars))
    fwd = forward_atr_returns(bars, horizon)
    rng = np.random.default_rng(seed)
    pvals = []
    for cand in candidates:
        idx = np.asarray(cand.events, dtype=int)
        dirs = np.broadcast_to(cand.direction, idx.shape).astype(float)
        cand.steps["1_definition"] = cand.description
        cand.steps["2_split"] = split.to_dict()
        tr_edge, tr_n = _edge(fwd, idx, dirs, split.train)
        cand.steps["3_in_sample"] = {"edge_atr": tr_edge, "events": tr_n}
        base = fwd[split.train]
        base = base[np.isfinite(base)]
        cand.steps["4_baseline"] = {"mean_atr": float(base.mean()) if len(base) else None}
        tmask = (
            (idx >= split.train.start)
            & (idx < split.train.stop)
            & np.isfinite(fwd[np.clip(idx, 0, len(fwd) - 1)])
        )
        tidx, tdir = idx[tmask], dirs[tmask]
        p = 1.0
        perm_p = None
        if tr_n >= min_events and len(base) > tr_n:
            p = stats.random_subset_p(fwd[tidx], tdir, base)
            if n_perm:
                obs = abs(float(np.mean(tdir * fwd[tidx])) - tdir.mean() * base.mean())
                hits = 0
                for _ in range(n_perm):
                    draw = rng.choice(base, size=len(tidx), replace=False)
                    if abs(float(np.mean(tdir * draw)) - tdir.mean() * base.mean()) >= obs:
                        hits += 1
                perm_p = (hits + 1) / (n_perm + 1)
        cand.steps["5_significance"] = {
            "p_value": p,
            "permutation_p": perm_p,
            "method": "random-subset null, CLT with finite-population correction",
        }
        pvals.append(p)
        va_edge, va_n = _edge(fwd, idx, dirs, split.validation)
        cand.steps["6_validation"] = {"edge_atr": va_edge, "events": va_n}
        te_edge, te_n = _edge(fwd, idx, dirs, split.test)
        cand.steps["7_test"] = {"edge_atr": te_edge, "events": te_n}
        sub = []
        size = max(1, (split.train.stop - split.train.start) // 4)
        for w in range(4):
            e, n = _edge(fwd, idx, dirs, slice(w * size, (w + 1) * size))
            if n >= 5:
                sub.append(e)
        same = [s for s in sub if np.isfinite(s) and np.sign(s) == np.sign(tr_edge)]
        cand.steps["9_stability"] = {"windows": len(sub), "same_sign": len(same)}
    qs = stats.benjamini_hochberg(pvals)
    for cand, q in zip(candidates, qs, strict=True):
        cand.steps["8_q_value"] = q
        reasons = []
        tr = cand.steps["3_in_sample"]
        va = cand.steps["6_validation"]
        te = cand.steps["7_test"]
        st = cand.steps["9_stability"]
        if tr["events"] < min_events:
            reasons.append(f"only {tr['events']} train events (< {min_events})")
        if q >= alpha:
            reasons.append(f"not significant after correction (q={q:.3f})")
        if not (np.isfinite(va["edge_atr"]) and np.sign(va["edge_atr"]) == np.sign(tr["edge_atr"])):
            reasons.append("validation edge has the opposite sign or no events")
        if not (np.isfinite(te["edge_atr"]) and np.sign(te["edge_atr"]) == np.sign(tr["edge_atr"])):
            reasons.append("test edge has the opposite sign or no events")
        if st["windows"] and st["same_sign"] / st["windows"] < 0.75:
            reasons.append(f"unstable: {st['same_sign']}/{st['windows']} train windows agree")
        cand.reasons = reasons
        cand.verdict = "accepted" if not reasons else "rejected"
        cand.steps["10_verdict"] = cand.verdict
    return candidates


def kmeans(
    x: np.ndarray, k: int, *, seed: int = 0, iters: int = 100
) -> tuple[np.ndarray, np.ndarray]:
    """k-means++ initialisation, Lloyd iterations."""
    rng = np.random.default_rng(seed)
    centers = [x[rng.integers(len(x))]]
    for _ in range(1, k):
        d = np.min([np.sum((x - c) ** 2, axis=1) for c in centers], axis=0)
        total = d.sum()
        centers.append(x[rng.choice(len(x), p=d / total)] if total > 0 else x[rng.integers(len(x))])
    c = np.array(centers)
    labels = np.zeros(len(x), dtype=int)
    for _ in range(iters):
        dist = ((x[:, None, :] - c[None, :, :]) ** 2).sum(axis=2)
        new = dist.argmin(axis=1)
        if np.array_equal(new, labels) and _ > 0:
            break
        labels = new
        for j in range(k):
            if np.any(labels == j):
                c[j] = x[labels == j].mean(axis=0)
    return labels, c


FEATURE_SET = [
    "ret1",
    "ret5",
    "rsi14",
    "natr14",
    "er20",
    "z20",
    "volume_z20",
    "range_atr",
    "body_ratio",
]


def feature_matrix(bars: Bars, names: list[str] | None = None) -> tuple[list[str], np.ndarray]:
    """Features that are usable on this data (mostly finite, not constant)."""
    names = names or FEATURE_SET
    feats = compute(bars, names)
    keep = []
    for n in names:
        col = feats[n]
        finite = col[np.isfinite(col)]
        if len(finite) > 0.5 * len(col) and finite.std() > 0:
            keep.append(n)
    if not keep:
        raise ValueError("no usable features on this data")
    return keep, np.column_stack([feats[n] for n in keep])


def _standardize(train: np.ndarray, full: np.ndarray) -> np.ndarray:
    mu = np.nanmean(train, axis=0)
    sd = np.nanstd(train, axis=0)
    sd[sd == 0] = 1
    return (full - mu) / sd


def cluster_candidates(bars: Bars, split: Split, k: int = 6, seed: int = 0) -> list[Candidate]:
    """Unsupervised states; a cluster is a candidate if its members move."""
    names, x = feature_matrix(bars)
    ok = np.isfinite(x).all(axis=1)
    z = _standardize(x[split.train][ok[split.train]], x)
    train_rows = np.flatnonzero(ok[: split.train.stop])
    labels_train, centers = kmeans(z[train_rows], k, seed=seed)
    dist = ((z[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
    labels = np.where(ok, dist.argmin(axis=1), -1)
    fwd = forward_atr_returns(bars, 10)
    out = []
    for j in range(k):
        members = np.flatnonzero(labels == j)
        tr = members[members < split.train.stop]
        sign = np.sign(np.nanmean(fwd[tr])) if len(tr) else 1.0
        rule = {
            "centroid": [round(float(v), 4) for v in centers[j]],
            "features": names,
            "standardized_on": "train",
        }
        out.append(
            Candidate(
                _cid("kmeans", rule),
                "kmeans",
                f"cluster {j} of {k} (nearest centroid)",
                rule,
                members,
                np.full(len(members), sign or 1.0),
            )
        )
    return out


def symbolize(bars: Bars, threshold: float = 0.3) -> np.ndarray:
    """U / D / F per bar: close-to-close move vs threshold * ATR."""
    a = atr(bars)
    move = np.diff(bars.close, prepend=np.nan) / a
    sym = np.full(len(bars), "F", dtype="<U1")
    sym[move > threshold] = "U"
    sym[move < -threshold] = "D"
    sym[~np.isfinite(move)] = "?"
    return sym


def sequence_candidates(
    bars: Bars, split: Split, length: int = 3, min_count: int = 30
) -> list[Candidate]:
    """n-grams of the symbol stream that are frequent on train."""
    sym = symbolize(bars)
    counts: Counter[str] = Counter()
    for i in range(length - 1, split.train.stop):
        word = "".join(sym[i - length + 1 : i + 1])
        if "?" not in word:
            counts[word] += 1
    fwd = forward_atr_returns(bars, 10)
    positions = defaultdict(list)
    for i in range(length - 1, len(bars)):
        positions["".join(sym[i - length + 1 : i + 1])].append(i)
    out = []
    for word, c in counts.items():
        if c < min_count:
            continue
        idx = np.array(positions[word])
        tr = idx[idx < split.train.stop]
        sign = np.sign(np.nanmean(fwd[tr])) or 1.0
        rule = {"sequence": word, "threshold_atr": 0.3}
        out.append(
            Candidate(
                _cid("sequence", rule),
                "sequence_mining",
                f"after the move sequence {word}",
                rule,
                idx,
                np.full(len(idx), sign),
            )
        )
    return out


def anomaly_candidates(bars: Bars, split: Split, z: float = 4.0) -> list[Candidate]:
    """Bars whose feature vector is extreme by a robust (median/MAD) distance."""
    names, x = feature_matrix(bars, ["ret1", "range_atr", "volume_z20"])
    ret_col = x[:, names.index("ret1")] if "ret1" in names else np.zeros(len(bars))
    train = x[split.train]
    med = np.nanmedian(train, axis=0)
    mad = np.nanmedian(np.abs(train - med), axis=0) * 1.4826
    mad[mad == 0] = 1
    with np.errstate(invalid="ignore"):
        dev = np.abs((x - med) / mad)
    score = np.max(np.where(np.isfinite(dev), dev, 0.0), axis=1)
    idx = np.flatnonzero(np.nan_to_num(score) > z)
    ret_sign = np.sign(np.nan_to_num(ret_col[idx]))
    rule = {"robust_z": z, "features": names}
    # Hypothesis: extreme bars mean-revert, so trade against the bar's move.
    return [
        Candidate(
            _cid("anomaly", rule),
            "anomaly",
            f"robust z > {z} on {names}; fade the move",
            rule,
            idx,
            np.where(ret_sign == 0, 1, -ret_sign),
        )
    ]


def rare_event_candidates(bars: Bars, split: Split, q: float = 0.995) -> list[Candidate]:
    r = np.diff(np.log(bars.close), prepend=np.nan)
    tr = r[split.train]
    tr = tr[np.isfinite(tr)]
    hi, lo = np.quantile(tr, q), np.quantile(tr, 1 - q)
    out = []
    for name, mask, d in (("tail_up", r > hi, 1), ("tail_down", r < lo, -1)):
        for follow, sign in (("continuation", d), ("reversal", -d)):
            idx = np.flatnonzero(np.nan_to_num(mask))
            rule = {"event": name, "quantile": q, "hypothesis": follow}
            out.append(
                Candidate(
                    _cid("rare", rule),
                    "rare_event",
                    f"{name} beyond train q{q}: {follow}",
                    rule,
                    idx,
                    np.full(len(idx), sign),
                )
            )
    return out


def interaction_candidates(bars: Bars, split: Split, top: int = 5) -> list[Candidate]:
    """Pairwise products of standardized features, ranked by train IC."""
    names, x = feature_matrix(bars)
    z = _standardize(x[split.train], x)
    fwd = forward_atr_returns(bars, 10)
    scored = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            prod = z[:, i] * z[:, j]
            tr = slice(split.train.start, split.train.stop)
            ok = np.isfinite(prod[tr]) & np.isfinite(fwd[tr])
            if ok.sum() < 100:
                continue
            ic = np.corrcoef(prod[tr][ok], fwd[tr][ok])[0, 1]
            scored.append((abs(ic), ic, names[i], names[j], prod))
    scored.sort(key=lambda s: -s[0])
    out = []
    for _, ic, a, b, prod in scored[:top]:
        thr = np.nanquantile(prod[split.train], 0.9)
        idx = np.flatnonzero(np.nan_to_num(prod, nan=-np.inf) > thr)
        rule = {"interaction": [a, b], "threshold": float(thr), "train_ic": float(ic)}
        out.append(
            Candidate(
                _cid("interaction", rule),
                "feature_interaction",
                f"{a} x {b} above its train 90th percentile",
                rule,
                idx,
                np.full(len(idx), np.sign(ic) or 1.0),
            )
        )
    return out


_UNARY = {"neg": np.negative, "abs": np.abs, "tanh": np.tanh}
_BINARY = {"add": np.add, "sub": np.subtract, "mul": np.multiply}


def _random_expr(rng: np.random.Generator, names: list[str], depth: int) -> object:
    if depth == 0 or rng.random() < 0.3:
        return names[rng.integers(len(names))]
    if rng.random() < 0.3:
        return [list(_UNARY)[rng.integers(len(_UNARY))], _random_expr(rng, names, depth - 1)]
    op = list(_BINARY)[rng.integers(len(_BINARY))]
    return [op, _random_expr(rng, names, depth - 1), _random_expr(rng, names, depth - 1)]


def eval_expr(expr: object, cols: dict[str, np.ndarray]) -> np.ndarray:
    if isinstance(expr, str):
        return cols[expr]
    assert isinstance(expr, list)
    if expr[0] in _UNARY:
        return _UNARY[expr[0]](eval_expr(expr[1], cols))
    return _BINARY[expr[0]](eval_expr(expr[1], cols), eval_expr(expr[2], cols))


def expr_size(expr: object) -> int:
    return 1 if isinstance(expr, str) else 1 + sum(expr_size(e) for e in expr[1:])


def symbolic_regression(
    bars: Bars,
    split: Split,
    *,
    population: int = 200,
    seed: int = 0,
    max_size: int = 7,
    top: int = 3,
) -> list[Candidate]:
    """Random-search symbolic regression scored by train IC minus a size penalty."""
    rng = np.random.default_rng(seed)
    names, x = feature_matrix(bars)
    z = _standardize(x[split.train], x)
    cols = {n: z[:, i] for i, n in enumerate(names)}
    fwd = forward_atr_returns(bars, 10)
    tr = slice(split.train.start, split.train.stop)
    seen = {}
    for _ in range(population):
        expr = _random_expr(rng, names, 3)
        size = expr_size(expr)
        key = json.dumps(expr)
        if size > max_size or key in seen:
            continue
        with np.errstate(all="ignore"):
            val = eval_expr(expr, cols)
        ok = np.isfinite(val[tr]) & np.isfinite(fwd[tr])
        if ok.sum() < 100 or np.std(val[tr][ok]) == 0:
            continue
        ic = float(np.corrcoef(val[tr][ok], fwd[tr][ok])[0, 1])
        seen[key] = (abs(ic) - 0.002 * size, ic, expr, val)
    best = sorted(seen.values(), key=lambda s: -s[0])[:top]
    out = []
    for _, ic, expr, val in best:
        thr = float(np.nanquantile(val[tr], 0.9))
        idx = np.flatnonzero(np.nan_to_num(val, nan=-np.inf) > thr)
        rule = {"expression": expr, "threshold": thr, "train_ic": ic}
        out.append(
            Candidate(
                _cid("symbolic", rule),
                "symbolic_regression",
                f"expression {json.dumps(expr)} above train q90",
                rule,
                idx,
                np.full(len(idx), np.sign(ic) or 1.0),
            )
        )
    return out


def regime_states(
    bars: Bars, k: int = 3, seed: int = 0, train_end: int | None = None
) -> dict[str, object]:
    """Hidden-regime proxy: clusters of (volatility, trend efficiency) with
    their empirical transition matrix. Fit on ``[:train_end]``."""
    names, x = feature_matrix(bars, ["natr14", "er20"])
    ok = np.isfinite(x).all(axis=1)
    end = train_end or len(bars)
    fit_rows = np.flatnonzero(ok[:end])
    if len(fit_rows) < 3 * k:
        return {"available": False}
    z = _standardize(x[fit_rows], x)
    _, centers = kmeans(z[fit_rows], k, seed=seed)
    labels = np.where(ok, ((z[:, None, :] - centers[None]) ** 2).sum(axis=2).argmin(axis=1), -1)
    trans = np.zeros((k, k))
    for a, b in zip(labels[:-1], labels[1:], strict=True):
        if a >= 0 and b >= 0:
            trans[a, b] += 1
    rows = trans.sum(axis=1, keepdims=True)
    trans = np.divide(trans, rows, out=np.zeros_like(trans), where=rows > 0)
    return {
        "available": True,
        "method": "k-means on (NATR14, efficiency ratio 20); not a fitted HMM",
        "labels": labels,
        "centers": centers.round(4).tolist(),
        "transition": trans.round(4).tolist(),
        "persistence": [round(float(trans[i, i]), 4) for i in range(k)],
    }


def similarity_search(
    bars: Bars, window: int = 30, k: int = 10, horizon: int = 10
) -> dict[str, object]:
    """Nearest historical windows to the latest one (z-normalised shape).

    Neighbours must end at least ``horizon`` bars before the query starts so
    their outcomes are known and do not overlap the query.
    """
    c = bars.close
    if len(c) < window * 3 + horizon:
        return {"available": False, "reason": "not enough bars"}
    q = c[-window:]
    q = (q - q.mean()) / (q.std() or 1)
    wins = np.lib.stride_tricks.sliding_window_view(c, window)
    last_allowed = len(c) - window - horizon - window
    wins = wins[: last_allowed + 1]
    mu = wins.mean(axis=1, keepdims=True)
    sd = wins.std(axis=1, keepdims=True)
    sd[sd == 0] = 1
    d = np.sqrt((((wins - mu) / sd - q) ** 2).sum(axis=1))
    order = np.argsort(d)
    chosen: list[int] = []
    for i in order:
        if all(abs(i - j) >= window for j in chosen):
            chosen.append(int(i))
        if len(chosen) == k:
            break
    outcomes = [float(c[i + window - 1 + horizon] / c[i + window - 1] - 1) for i in chosen]
    return {
        "available": True,
        "window": window,
        "horizon": horizon,
        "neighbours": [
            {"start": int(bars.t[i]), "distance": float(d[i]), "forward_return": o}
            for i, o in zip(chosen, outcomes, strict=True)
        ],
        "mean_forward_return": float(np.mean(outcomes)),
        "up_fraction": float(np.mean(np.array(outcomes) > 0)),
        "note": "descriptive analogues only; neighbours are not independent evidence",
    }


METHODS = {
    "kmeans": cluster_candidates,
    "sequence": sequence_candidates,
    "anomaly": anomaly_candidates,
    "rare": rare_event_candidates,
    "interaction": interaction_candidates,
    "symbolic": symbolic_regression,
}


def discover(
    bars: Bars,
    *,
    methods: list[str] | None = None,
    seed: int = 0,
    horizon: int = 10,
    n_perm: int = 500,
) -> dict[str, object]:
    split = chrono_split(len(bars))
    candidates: list[Candidate] = []
    for name in methods or list(METHODS):
        fn = METHODS[name]
        if name in ("kmeans", "symbolic"):
            candidates.extend(fn(bars, split, seed=seed))
        else:
            candidates.extend(fn(bars, split))
    evaluate_candidates(bars, candidates, horizon=horizon, split=split, seed=seed, n_perm=n_perm)
    reg = regime_states(bars, seed=seed, train_end=split.train.stop)
    return {
        "series": bars.series,
        "split": split.to_dict(),
        "steps": EVALUATION_STEPS,
        "tested": len(candidates),
        "accepted": [c.to_dict() for c in candidates if c.verdict == "accepted"],
        "rejected": [c.to_dict() for c in candidates if c.verdict != "accepted"],
        "regimes": {k: v for k, v in reg.items() if k != "labels"},
        "similarity": similarity_search(bars),
        "family_wise_note": f"{len(candidates)} candidates tested; "
        "q-values are BH-adjusted over all of them",
    }
