"""Leakage-resistant validation for Infinity findings.

**Purged, embargoed K-fold** (``rigor.purged_kfold`` and
``rigor.purged_cv_selection``, reused). The purge width is derived, not
guessed: a target at bar t reads ``horizon`` future bars and an input reads
``lookback`` past bars, so training rows within ``horizon + lookback`` bars
of a test fold are removed on both sides. An embargo shorter than the target
horizon is refused as label overlap. Every fold is then re-checked: no
training row's label window may reach into the fold, and no training row
after the fold may read fold rows through its lookback.

Within each fold, everything is fitted on the purged training rows only:

* preprocessing: bin edges (``finding.relation_test``);
* feature selection: the whole feature family is re-tested on the training
  rows with Benjamini-Hochberg, and the finding's source must be selected
  again; sparse equations are re-selected by STLSQ on the training rows;
* model fitting: coefficients by least squares on the training rows.

**Walk-forward** adds strict chronological separation: each fold is scored
by a model fitted only on rows before it (minus the embargo), once at least
35% of the rows are available as history.

**Leakage audit.** Every ``state()`` input is recomputed on truncated data
(the ``check_lookahead`` criterion: a causal value at bar i does not change
when later bars are removed), and inputs are scanned for near-identity with
any forward target (a label used as an input).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

from research.amqi_x import rigor
from research.amqi_x.study import fisher_p
from research.discovery.bars import Bars
from research.discovery.data_quality import check_lookahead, check_split_leakage
from research.infinity.finding import (
    Finding,
    equation_test,
    fit_edges_by,
    relation_test,
    stat_for,
)
from research.infinity.information import discretize, shift_null
from research.infinity.mathlab import Term, library, sparse_search

MIN_POSITIVE_SHARE = 0.6
MIN_SELECTION_RATE = 0.6
# Walk-forward starts once this share of rows is available as history.
MIN_HISTORY_SHARE = 0.35


class LeakageError(ValueError):
    pass


# ------------------------------------------------------------ boundaries
def inputs_of(f: Finding) -> list[str]:
    if f.kind == "relation":
        return [f.source or ""]
    spec = f.spec or {}
    if spec.get("kind") == "template":
        return sorted(spec.get("inputs", []))
    if spec.get("kind") == "sparse":
        names: set[str] = set()
        for term in spec.get("terms", []):
            names.update(term.replace("/", "*").split("*"))
        return sorted(names)
    out: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, list | tuple) and node:
            if node[0] == "var":
                out.append(str(node[1]))
            else:
                for c in node[1:]:
                    walk(c)

    walk(spec.get("tree", []))
    return sorted(set(out))


def purge_width(f: Finding, st: dict[str, Any]) -> dict[str, int]:
    look = st.get("lookback", {})
    lb = max((int(look.get(v, 0)) for v in inputs_of(f)), default=0)
    if f.kind == "equation" and (f.spec or {}).get("kind") == "template":
        # A template column reads more bars than its inputs (SMA20, its sum).
        lb = max(lb, int((f.spec or {}).get("lookback", 0)))
    if f.kind == "relation" and f.measure == "te":
        lb += int(f.lag)
    horizon = int(st.get("horizon", {}).get(f.target, 1))
    return {"horizon": horizon, "lookback": lb, "width": horizon + lb}


def check_embargo(embargo: int, horizon: int) -> None:
    if embargo < horizon:
        raise LeakageError(
            f"label overlap: an embargo of {embargo} bars is shorter than the "
            f"target horizon of {horizon} bars"
        )


def fold_violations(
    train: np.ndarray, test: slice, *, horizon: int, lookback: int
) -> dict[str, list[int]]:
    """Training rows whose label reaches into the fold, or whose inputs read
    fold rows. Both lists are empty for a correctly purged fold."""
    n = train.shape[0]
    idx = np.flatnonzero(train)
    a, b = int(test.start), int(test.stop)
    label = idx[(idx < a) & (idx + horizon >= a)]
    feature = idx[(idx >= b) & (idx - lookback < b)]
    inside = idx[(idx >= a) & (idx < b)]
    return {
        "label_overlap": label.tolist()[:20],
        "feature_overlap": feature.tolist()[:20],
        "inside_fold": inside.tolist()[:20],
        "rows": [n],
    }


def folds(
    n: int, k: int, embargo: int, *, horizon: int, lookback: int
) -> list[tuple[np.ndarray, slice]]:
    check_embargo(embargo, horizon)
    out = rigor.purged_kfold(n, k, embargo)
    for train, fold in out:
        v = fold_violations(train, fold, horizon=horizon, lookback=lookback)
        if v["label_overlap"] or v["feature_overlap"] or v["inside_fold"]:
            raise LeakageError(f"fold {fold.start}-{fold.stop} leaks: {v}")
        tr_idx = np.flatnonzero(train)
        te_idx = np.arange(fold.start, fold.stop)
        before, after = tr_idx[tr_idx < fold.start], tr_idx[tr_idx >= fold.stop]
        if check_split_leakage(before, te_idx, embargo=embargo - 1) or check_split_leakage(
            te_idx, after, embargo=embargo - 1
        ):
            raise LeakageError(f"fold {fold.start}-{fold.stop} is closer than the embargo")
    return out


# ----------------------------------------------------- fold-specific work
def _train_only_test(
    x: np.ndarray,
    y: np.ndarray,
    train: np.ndarray,
    *,
    measure: str,
    lag: int,
    bins: int,
    permutations: int,
    seed: int,
) -> float:
    """p-value of the relation on training rows only (non-training rows are
    marked missing), with edges fitted on those rows."""
    try:
        ex = fit_edges_by(np.where(train, x, np.nan), bins)
        ey = fit_edges_by(np.where(train, y, np.nan), bins)
    except ValueError:
        return 1.0
    dx = discretize(np.where(train, x, np.nan), ex)
    dy = discretize(np.where(train, y, np.nan), ey)
    p, _ = shift_null(
        stat_for(measure, lag), dx, dy, permutations=permutations, rng=np.random.default_rng(seed)
    )
    return float(p) if np.isfinite(p) else 1.0


def _select_relation(
    f: Finding,
    st: dict[str, Any],
    train: np.ndarray,
    *,
    alpha: float,
    permutations: int,
    seed: int,
    family: list[str] | None,
) -> dict[str, Any]:
    y = st["targets"][f.target].values
    names = [n for n in (family or list(st["info_features"])) if n in st["info_features"]]
    if f.source not in names:
        names.append(f.source or "")
    ps = [
        _train_only_test(
            st["info_features"][n],
            y,
            train,
            measure=f.measure or "mi",
            lag=f.lag,
            bins=f.bins,
            permutations=permutations,
            seed=seed + i,
        )
        for i, n in enumerate(names)
    ]
    q = rigor.bh_with_m(ps)
    qi = q[names.index(f.source or "")]
    return {"train": train, "selected": bool(qi <= alpha), "q": float(qi), "family": len(names)}


def _select_equation(f: Finding, st: dict[str, Any], train: np.ndarray) -> dict[str, Any]:
    spec = f.spec or {}
    if spec.get("kind") != "sparse":
        return {"train": train, "selected": None, "terms": None}
    tv = st["targets"][f.target]
    terms = library(st["variables"], tv.dimension)
    idx = np.flatnonzero(train & np.isfinite(tv.values))
    if idx.size < 120:
        return {"train": train, "selected": False, "terms": []}
    compact = [Term(t.name, t.values[idx], t.dimension, t.complexity) for t in terms]
    cut = int(idx.size * 0.75)
    fit = sparse_search(compact, tv.values[idx], slice(0, cut), slice(cut, idx.size))
    chosen = sorted(compact[i].name for i in fit["support"]) if fit else []
    return {
        "train": train,
        "selected": bool(chosen == sorted(spec.get("terms", []))),
        "terms": chosen,
    }


def _score(
    f: Finding,
    st: dict[str, Any],
    chosen: dict[str, Any],
    fold: slice,
    *,
    alpha: float,
    permutations: int,
    seed: int,
) -> dict[str, Any]:
    train = chosen["train"]
    if f.kind == "relation":
        r = relation_test(
            st["info_features"][f.source],
            st["targets"][f.target].values,
            measure=f.measure or "mi",
            lag=f.lag,
            bins=f.bins,
            fit=train,
            test=fold,
            permutations=permutations,
            alpha=alpha,
            seed=seed,
        )
        return {
            "score": r.get("excess_nats", float("nan")),
            "p": r.get("p"),
            "status": r["status"],
            "selected": chosen["selected"],
        }
    r = equation_test(
        f.spec or {},
        st["variables"],
        st["targets"][f.target],
        fit=train,
        test=fold,
        null_runs=0,
        alpha=alpha,
        seed=seed,
    )
    return {
        "score": r.get("test_r2", float("nan")),
        "same_sign": r.get("same_sign"),
        "status": r["status"] if r["status"] == "not_computable" else "scored",
        "selected": chosen["selected"],
        "reselected_terms": chosen.get("terms"),
    }


def _summarise(kind: str, scored: list[dict[str, Any]]) -> dict[str, Any]:
    vals = np.array([s["score"] for s in scored if np.isfinite(s["score"])])
    sel = [s["selected"] for s in scored if s["selected"] is not None]
    out: dict[str, Any] = {
        "usable_folds": int(vals.size),
        "mean_score": float(vals.mean()) if vals.size else None,
        "positive_share": float(np.mean(vals > 0)) if vals.size else None,
        "selection_rate": float(np.mean(sel)) if sel else None,
    }
    if kind == "relation":
        out["fisher_p"] = fisher_p([s["p"] for s in scored if s.get("p") is not None])
    else:
        signs = [s["same_sign"] for s in scored if s.get("same_sign") is not None]
        out["same_sign_share"] = float(np.mean(signs)) if signs else None
    return out


def _passes(kind: str, s: dict[str, Any], alpha: float) -> tuple[bool, list[str]]:
    reasons = []
    if not s["usable_folds"] or s["usable_folds"] < 2:
        return False, ["fewer than two usable folds"]
    if (s["mean_score"] or 0) <= 0:
        reasons.append(f"mean fold score {s['mean_score']:.4g} is not positive")
    if (s["positive_share"] or 0) < MIN_POSITIVE_SHARE:
        reasons.append(f"positive in {s['positive_share']:.0%} of folds (< 60%)")
    if s["selection_rate"] is not None and s["selection_rate"] < MIN_SELECTION_RATE:
        reasons.append(f"re-selected in {s['selection_rate']:.0%} of folds (< 60%)")
    if kind == "relation" and s.get("fisher_p", 1.0) > alpha:
        reasons.append(f"fold p-values do not combine below alpha (Fisher p={s['fisher_p']:.3g})")
    if kind == "equation" and (s.get("same_sign_share") or 0) < MIN_POSITIVE_SHARE:
        reasons.append("coefficient signs change across folds")
    return not reasons, reasons


def purged_cv(
    f: Finding,
    st: dict[str, Any],
    *,
    k: int = 5,
    embargo: int | None = None,
    alpha: float = 0.05,
    permutations: int = 49,
    seed: int = 0,
    family: list[str] | None = None,
) -> dict[str, Any]:
    """Purged K-fold and walk-forward validation of one finding."""
    n = int(st["rows"])
    w = purge_width(f, st)
    emb = max(int(embargo or 0), w["width"])
    fl = folds(n, k, emb, horizon=w["horizon"], lookback=w["lookback"])

    def select(train: np.ndarray) -> dict[str, Any]:
        if f.kind == "relation":
            return _select_relation(
                f, st, train, alpha=alpha, permutations=permutations, seed=seed, family=family
            )
        return _select_equation(f, st, train)

    scored: list[dict[str, Any]] = []

    def score(chosen: dict[str, Any], fold: slice) -> float:
        s = _score(f, st, chosen, fold, alpha=alpha, permutations=permutations, seed=seed)
        s["fold"] = [int(fold.start), int(fold.stop)]
        scored.append(s)
        return float(s["score"])

    cv = rigor.purged_cv_selection(n, select, score, k=k, embargo=emb)
    cv_sum = _summarise(f.kind, scored)
    cv_ok, cv_reasons = _passes(f.kind, cv_sum, alpha)

    wf_scored = []
    for _, fold in fl[1:]:
        train = np.zeros(n, dtype=bool)
        train[: max(0, int(fold.start) - emb)] = True
        if train.sum() < max(200, int(MIN_HISTORY_SHARE * n)):
            continue
        chosen = select(train)
        s = _score(f, st, chosen, fold, alpha=alpha, permutations=permutations, seed=seed)
        s["fold"] = [int(fold.start), int(fold.stop)]
        wf_scored.append(s)
    wf_sum = _summarise(f.kind, wf_scored)
    wf_ok, wf_reasons = _passes(f.kind, wf_sum, alpha)
    t = st.get("t")

    def stamp(a: int, b: int) -> list[int] | None:
        if t is None or not len(t):
            return None
        return [int(t[a]), int(t[min(b, len(t)) - 1])]

    return {
        "k": k,
        "embargo": emb,
        "purge": w,
        "cv": {
            "folds": [
                {**{kk: v for kk, v in s.items() if kk != "train"}, "time": stamp(*s["fold"])}
                for s in scored
            ],
            "raw": {"mean": cv["mean"], "positive_share": cv["positive_share"]},
            **cv_sum,
            "passed": cv_ok,
            "reasons": cv_reasons,
        },
        "walk_forward": {
            "folds": [
                {**{kk: v for kk, v in s.items() if kk != "train"}, "time": stamp(*s["fold"])}
                for s in wf_scored
            ],
            **wf_sum,
            "passed": wf_ok,
            "reasons": wf_reasons,
        },
        "passed": bool(cv_ok and wf_ok),
        "boundaries": "purged and embargoed both sides; walk-forward trains only on earlier rows",
        "fold_specific": ["bin edges", "feature selection (BH)", "sparse re-selection", "fit"],
    }


# ---------------------------------------------------------- leakage audit
def audit_feature(fn: Callable[[Bars], np.ndarray], bars: Bars, *, probes: int = 8) -> list[int]:
    """``check_lookahead`` on one feature function."""
    return check_lookahead(fn, bars, probes=probes)


def audit_state(
    bars: Bars, *, window: int = 20, probes: int = 6, seed: int = 0, max_rows: int = 4000,
    build: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Every ``state()`` input recomputed on truncated bars (same criterion
    as ``check_lookahead``; one ``state()`` per cut covers every input).
    ``build`` (a ``features.Builder``) adds the derived features, so the
    cross-asset, regime and anomaly inputs are audited the same way."""
    from research.infinity.engine import state

    if build is None:
        build = state
    if len(bars) > max_rows:
        bars = bars.slice(len(bars) - max_rows, len(bars))
    full = build(bars, window=window)
    rng = np.random.default_rng(seed)
    # Derived features (a cross-asset alignment needs 300 shared bars) are
    # probed from a later first cut.
    lo = min(len(bars) - 1, 60 if build is state else 600)
    cuts = sorted(set(rng.integers(lo, len(bars), size=probes).tolist()))
    leaks: dict[str, list[int]] = {}
    refused: list[int] = []
    for cut in cuts:
        try:
            part = build(bars.slice(0, cut + 1), window=window)
        except ValueError:
            # A derived feature refuses too short a prefix: nothing is
            # compared at this cut, and the cut is reported.
            refused.append(int(cut))
            continue
        arrays = {
            **{v.name: (v.values, pv.values)
               for v, pv in zip(full["variables"], part["variables"], strict=True)},
            **{k: (full["info_features"][k], part["info_features"][k])
               for k in full["info_features"]},
        }
        for name, (a_full, a_part) in arrays.items():
            a, b = a_part[cut], a_full[cut]
            if not (np.isnan(a) and np.isnan(b)) and not np.isclose(a, b, rtol=1e-9, atol=1e-12):
                leaks.setdefault(name, []).append(int(cut))
    out = {"inputs": len(full["variables"]) + len(full["info_features"]), "cuts": cuts,
           "leaks": leaks, "passed": not leaks and len(refused) < len(cuts)}
    if refused:
        out["cuts_refused"] = refused
    return out


def audit_label_identity(
    features: dict[str, np.ndarray], targets: dict[str, np.ndarray], threshold: float = 0.999
) -> list[dict[str, Any]]:
    """Inputs that are (almost) a forward target: a label used as an input."""
    found = []
    for fn, x in features.items():
        for tn, y in targets.items():
            m = np.isfinite(x) & np.isfinite(y)
            if m.sum() < 30 or x[m].std() == 0 or y[m].std() == 0:
                continue
            r = float(np.corrcoef(x[m], y[m])[0, 1])
            if abs(r) >= threshold:
                found.append({"input": fn, "target": tn, "correlation": r})
    return found


def audit(
    bars: Bars,
    st: dict[str, Any],
    *,
    extra: dict[str, Callable[[Bars], np.ndarray]] | None = None,
    build: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    look = audit_state(bars, window=int(st.get("window", 20)), build=build)
    ident = audit_label_identity(
        {**st["info_features"], **{v.name: v.values for v in st["variables"]}},
        {k: v.values for k, v in st["targets"].items()},
    )
    extra_leaks = {name: audit_feature(fn, bars) for name, fn in (extra or {}).items()}
    extra_leaks = {k: v for k, v in extra_leaks.items() if v}
    return {
        "lookahead": look,
        "label_identity": ident,
        "extra_features": extra_leaks,
        "passed": bool(look["passed"] and not ident and not extra_leaks),
    }
