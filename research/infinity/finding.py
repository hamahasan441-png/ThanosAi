"""A stored Infinity candidate as an object that can be tested again.

M1-M8 write candidates as ``information_relation`` and ``equation`` records.
Verification (M9) re-tests them many times: on folds, on sensitivity
variants, on adversarial copies and on a holdout. Every one of those tests
goes through the two functions here, so all of them share one definition of
"the same test":

* :func:`relation_test`: bin edges fitted on the fitting rows only, the
  statistic (MI or TE) measured on a contiguous test region, and a
  circular-shift null built on that region;
* :func:`equation_test`: the stored structure rebuilt from the variables,
  coefficients refitted by least squares on the fitting rows only, R² on the
  test region against the fitting-row mean, and a null of the same fixed
  structure refitted to circularly shifted targets.

Nothing is fitted on the test region, which is what makes fold-specific
preprocessing and fitting hold by construction.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from research.infinity.information import (
    discretize,
    fit_edges,
    mutual_information,
    shift_null,
    transfer_entropy,
)
from research.infinity.mathlab import Variable, _design, _finite_rows, null_p, r2

BINNINGS = ("quantile", "uniform")
DIRECTIONAL_TARGETS = ("next_ret", "next_up")


class FindingError(ValueError):
    pass


@dataclass(frozen=True)
class Finding:
    kind: str  # "relation" or "equation"
    subject: str
    target: str
    source: str | None = None
    measure: str | None = None
    lag: int = 0
    bins: int = 6
    spec: dict[str, Any] | None = field(default=None, compare=False)
    method: str = ""
    record_id: str | None = None
    dataset: str | None = None
    # M10: a derived source (cross-asset, regime or anomaly feature) and an
    # optional regime condition on the target; both rebuilt by
    # ``features.Builder``.
    feature_spec: dict[str, Any] | None = field(default=None, compare=False)
    condition: dict[str, Any] | None = field(default=None, compare=False)

    @property
    def directional_target(self) -> bool:
        return self.target in DIRECTIONAL_TARGETS

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def from_record(rec: dict[str, Any]) -> Finding:
    p = rec["payload"]
    if rec["kind"] == "information_relation":
        rel = p["relation"]
        return Finding(
            kind="relation",
            subject=p.get("subject", ""),
            target=rel["target"],
            source=rel["source"],
            measure=rel["measure"],
            lag=int(rel["lag"]),
            bins=int((p.get("method") or {}).get("bins", 6)),
            method="information_scan",
            record_id=rec["record_id"],
            dataset=rec["dataset"],
            feature_spec=rel.get("feature_spec"),
            condition=rel.get("condition"),
        )
    if rec["kind"] == "equation":
        if not p.get("structure_spec"):
            raise FindingError("the equation record has no structure to rebuild")
        return Finding(
            kind="equation",
            subject=p.get("subject", ""),
            target=p["equation"]["target"],
            spec=p["structure_spec"],
            method=(rec.get("payload", {}).get("equation", {}).get("method") or ""),
            record_id=rec["record_id"],
            dataset=rec["dataset"],
        )
    if rec["kind"] == "model_test":
        raise FindingError(
            "a model_test record (an M14 template whose claim is not one linear equation) "
            "is not verifiable by M9; only templates stored as equations are. The M22 "
            "template verifier (research.infinity.template_verify) tests it instead"
        )
    raise FindingError(f"a {rec['kind']} record is not a testable finding")


# ------------------------------------------------------------- relations
def fit_edges_by(x: np.ndarray, bins: int, binning: str = "quantile") -> np.ndarray:
    """Interior bin edges from finite values: quantile (the M1-M8 default)
    or equal width."""
    if binning == "quantile":
        return fit_edges(x, bins)
    if binning != "uniform":
        raise FindingError(f"binning must be one of {BINNINGS}")
    v = x[np.isfinite(x)]
    if v.size < bins * 5:
        raise ValueError("too few finite values to fit bins")
    lo, hi = float(v.min()), float(v.max())
    if not hi > lo:
        raise ValueError("constant series cannot be binned")
    return np.linspace(lo, hi, bins + 1)[1:-1]


def stat_for(measure: str, lag: int) -> Any:
    if measure == "mi":
        return mutual_information
    if measure == "te":
        return lambda a, b: transfer_entropy(a, b, lag)
    raise FindingError(f"unknown measure {measure!r}")


def relation_test(
    x: np.ndarray,
    y: np.ndarray,
    *,
    measure: str,
    lag: int,
    bins: int,
    fit: np.ndarray,
    test: slice,
    binning: str = "quantile",
    permutations: int = 99,
    alpha: float = 0.05,
    seed: int = 0,
) -> dict[str, Any]:
    """MI or TE on the contiguous ``test`` region with bins fitted on the
    rows where ``fit`` is true. ``fit`` must not overlap ``test``."""
    if np.any(fit[test]):
        raise FindingError("fitting rows overlap the test region")
    try:
        ex = fit_edges_by(np.where(fit, x, np.nan), bins, binning)
        ey = fit_edges_by(np.where(fit, y, np.nan), bins, binning)
    except ValueError as exc:
        return {"status": "not_computable", "reasons": [f"cannot discretize: {exc}"]}
    dx, dy = discretize(x, ex)[test], discretize(y, ey)[test]
    rows = int(((dx >= 0) & (dy >= 0)).sum())
    if rows < 60:
        return {"status": "not_computable", "reasons": [f"only {rows} usable test rows"]}
    stat = stat_for(measure, lag)
    p, null = shift_null(
        stat, dx, dy, permutations=permutations, rng=np.random.default_rng(seed)
    )
    value = float(stat(dx, dy))
    mean = float(null.mean()) if null.size else float("nan")
    supported = bool(np.isfinite(p) and p <= alpha and value > mean)
    return {
        "status": "supported" if supported else "not_supported",
        "value_nats": value,
        "null_mean_nats": mean,
        "null_sd_nats": float(null.std()) if null.size else float("nan"),
        "excess_nats": value - mean if np.isfinite(mean) else float("nan"),
        "p": p,
        "rows": rows,
        "reasons": [] if supported else [f"p={p:.3g}" if np.isfinite(p) else "no finite null"],
    }


# ------------------------------------------------------------- equations
def equation_test(
    spec: dict[str, Any],
    variables: list[Variable],
    target: Variable,
    *,
    fit: np.ndarray,
    test: slice,
    null_runs: int = 99,
    alpha: float = 0.05,
    seed: int = 0,
) -> dict[str, Any]:
    """The stored structure, refitted on ``fit`` rows, scored on ``test``."""
    if np.any(fit[test]):
        raise FindingError("fitting rows overlap the test region")
    x = _design(spec, variables, target.dimension)
    if x is None:
        return {"status": "not_computable", "reasons": ["structure cannot be built"]}
    y = target.values
    n = y.shape[0]

    def fit_eval(yy: np.ndarray) -> tuple[float, np.ndarray | None]:
        m = fit & _finite_rows(x, yy)
        if m.sum() < 50:
            return float("nan"), None
        a = np.column_stack([np.ones(m.sum()), x[m]])
        c = np.linalg.lstsq(a, yy[m], rcond=None)[0]
        pred = c[0] + x @ c[1:]
        return r2(yy[test], pred[test], float(np.mean(yy[m]))), c[1:]

    score, coef = fit_eval(y)
    if coef is None or not np.isfinite(score):
        return {"status": "not_computable", "reasons": ["too few finite rows to fit or score"]}
    rng = np.random.default_rng(seed + 104729)
    lo = max(1, n // 10)
    null = [fit_eval(np.roll(y, int(s)))[0] for s in rng.integers(lo, n - lo, size=null_runs)]
    null = [v if np.isfinite(v) else -math.inf for v in null]
    p = null_p(score, null)
    original = np.sign(np.asarray(spec.get("coefficients", []), dtype=float))
    same_sign = bool(original.size == coef.size and np.all(np.sign(coef) == original))
    finite = np.array([v for v in null if np.isfinite(v)])
    reasons = []
    if p > alpha:
        reasons.append(f"does not beat the fixed-structure null (p={p:.3g})")
    if not score > 0:
        reasons.append(f"no improvement over the fitting-row mean (R²={score:.3g})")
    if not same_sign:
        reasons.append("coefficient signs differ from the stored fit")
    return {
        "status": "supported" if not reasons else "not_supported",
        "test_r2": score,
        "null_mean_r2": float(finite.mean()) if finite.size else float("nan"),
        "null_sd_r2": float(finite.std()) if finite.size else float("nan"),
        "p": p,
        "coefficients": [float(v) for v in coef],
        "same_sign": same_sign,
        "rows": int(test.stop - test.start),
        "reasons": reasons,
    }


def chronological(n: int, fraction: float = 0.6) -> tuple[np.ndarray, slice]:
    """First ``fraction`` of rows for fitting, the rest as one test region."""
    cut = int(n * fraction)
    fit = np.zeros(n, dtype=bool)
    fit[:cut] = True
    return fit, slice(cut, n)


def retest(
    f: Finding,
    st: dict[str, Any],
    *,
    fit: np.ndarray,
    test: slice,
    binning: str = "quantile",
    bins: int | None = None,
    lag: int | None = None,
    permutations: int = 99,
    alpha: float = 0.05,
    seed: int = 0,
    x_override: np.ndarray | None = None,
    y_override: np.ndarray | None = None,
) -> dict[str, Any]:
    """Dispatch to the relation or equation test on a ``state()`` dict."""
    if f.kind == "relation":
        x = x_override if x_override is not None else st["info_features"].get(f.source)
        tv = st["targets"].get(f.target)
        if x is None or tv is None:
            return {"status": "not_computable", "reasons": ["variables not available"]}
        y = y_override if y_override is not None else tv.values
        return relation_test(
            x,
            y,
            measure=f.measure or "mi",
            lag=f.lag if lag is None else lag,
            bins=f.bins if bins is None else bins,
            fit=fit,
            test=test,
            binning=binning,
            permutations=permutations,
            alpha=alpha,
            seed=seed,
        )
    tv = st["targets"].get(f.target)
    if tv is None or f.spec is None:
        return {"status": "not_computable", "reasons": ["target or structure not available"]}
    if y_override is not None:
        tv = Variable(tv.name, y_override, tv.dimension, tv.definition)
    return equation_test(
        f.spec,
        st["variables"],
        tv,
        fit=fit,
        test=test,
        null_runs=permutations,
        alpha=alpha,
        seed=seed,
    )
