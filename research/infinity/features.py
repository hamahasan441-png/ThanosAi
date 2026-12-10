"""Derived feature families for Infinity questions (M10).

Three families extend the single-instrument ``state()`` of the discovery
cycle. Each one reuses an engine that already exists and was verified in an
earlier phase; none of those engines is modified here.

=============  ===============================================  ====================
family         values at bar t                                   engine
=============  ===============================================  ====================
cross_asset    ``logret``, ``absret`` or ``rv20`` of another     ``engine.state`` on
               instrument B at its bar with the same open time   B, mapped onto A
regime         rule labels (volatility, trend, behaviour) and    ``intelligence.
               an HMM state                                      regimes``
anomaly        robust z-scores and an isolation-forest score    ``amqi_x.anomalies``
=============  ===============================================  ====================

**Causality.** Every value at bar t is computed from bars up to and including
t. Model-based features (the HMM and the isolation forest) are refitted on a
fixed schedule anchored at the first row (every ``REFIT`` rows, on at most
``FIT_ROWS`` past rows), so their value at t never depends on a later bar and
does not change when later bars are removed: the M9 truncation audit applies
to them unchanged. Their declared lookback includes the whole fitting window,
so purged CV removes every training row whose model could have seen a test
fold.

**Timestamps.** Every stored dataset uses UTC epoch seconds at bar open
(enforced by ``research.discovery.data_quality``), so B's bar t closes when A's
bar t closes. Rows where B has no bar are missing; nothing is filled forward.
A return of B across a gap in B is missing too. :func:`clock_check` looks for
a timestamp offset between A and B (a series whose labels are one bar late or
early shows its strongest co-movement at a non-zero lag).

Each derived feature carries a JSON ``feature_spec`` from which the cycle and
the verifier rebuild it identically (:class:`Builder`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

from research.amqi_x import anomalies
from research.discovery.bars import TIMEFRAMES, Bars, resample
from research.infinity.information import (
    conditional_mi,
    discretize,
    mutual_information,
    shift_null,
    transfer_entropy,
)
from research.infinity.mathlab import Variable
from research.intelligence import crossmarket, regimes

FAMILIES = ("cross_asset", "regime", "anomaly")
CROSS_VARIABLES = ("logret", "absret", "rv20")
# Rule labels from ``regimes.rule_states``; "unknown" is a missing value.
RULE_LEVELS: dict[str, tuple[str, tuple[str, ...]]] = {
    "vol": ("volatility", ("low", "normal", "high")),
    "trend": ("trend", ("strong_bear", "weak_bear", "range", "weak_bull", "strong_bull")),
    "behavior": ("behavior", ("mean_reverting", "neutral", "momentum")),
}
HMM_LEVELS = ("calm", "normal", "turbulent")
REGIMES = (*RULE_LEVELS, "hmm")
ANOMALIES = ("abs_ret_z", "range_z", "volume_z", "iforest")
# Rule lookbacks: volatility percentile over 500 bars of a 20-bar std; EMA(50)
# is recursive (three periods bound its memory); variance ratio over 200.
RULE_LOOKBACK = {"vol": 521, "trend": 150, "behavior": 206}
Z_LOOKBACK = 501  # anomalies._robust_z: the previous 500 values
# Model-based features: refit schedule.
FIRST_FIT = 1000
REFIT = 2000
FIT_ROWS = 2000
HMM_ITERS = 30
HMM_WARM = 100
IF_TREES = 50
MAX_MEMO = 12


class FeatureError(ValueError):
    pass


# ------------------------------------------------------------- naming
def name_of(spec: dict[str, Any]) -> str:
    fam = spec.get("family")
    if fam == "cross_asset":
        return f"xa.{spec['instrument']}.{spec['variable']}"
    if fam in ("regime", "anomaly"):
        return f"{fam}.{spec['name']}"
    raise FeatureError(f"unknown feature family {fam!r}")


def cross_spec(dataset: str, instrument: str, variable: str) -> dict[str, Any]:
    if variable not in CROSS_VARIABLES:
        raise FeatureError(f"cross-asset variable must be one of {CROSS_VARIABLES}")
    return {"family": "cross_asset", "dataset": dataset, "instrument": instrument.upper(),
            "variable": variable}


def regime_spec(name: str) -> dict[str, Any]:
    if name not in REGIMES:
        raise FeatureError(f"regime must be one of {REGIMES}")
    return {"family": "regime", "name": name}


def anomaly_spec(name: str) -> dict[str, Any]:
    if name not in ANOMALIES:
        raise FeatureError(f"anomaly feature must be one of {ANOMALIES}")
    return {"family": "anomaly", "name": name}


def check_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate a stored spec and return a normalised copy."""
    fam = spec.get("family")
    if fam == "cross_asset":
        return cross_spec(str(spec["dataset"]), str(spec["instrument"]), str(spec["variable"]))
    if fam == "regime":
        return regime_spec(str(spec["name"]))
    if fam == "anomaly":
        return anomaly_spec(str(spec["name"]))
    raise FeatureError(f"unknown feature family {fam!r}")


# ---------------------------------------------------------- cross-asset
def _as_timeframe(other: Bars, timeframe: str) -> Bars:
    if other.timeframe.upper() == timeframe.upper():
        return other
    a, b = TIMEFRAMES.get(timeframe.upper(), 0), TIMEFRAMES.get(other.timeframe.upper(), 0)
    if not a or not b or a < b or a % b:
        raise FeatureError(
            f"{other.instrument} {other.timeframe} cannot be aligned with {timeframe}: "
            "only a finer timeframe that divides it can be resampled"
        )
    return resample(other, timeframe)


def cross_values(
    bars: Bars, other: Bars, variable: str, *, window: int = 20
) -> tuple[np.ndarray, dict[str, Any]]:
    """B's ``variable`` at each of A's bars (same open time), else missing."""
    from research.infinity.engine import state

    b = _as_timeframe(other, bars.timeframe)
    # Only B's bars up to A's last bar: truncating A truncates B too.
    b = b.slice(0, int(np.searchsorted(b.t, bars.t[-1], side="right")))
    if len(b) < 50:
        raise FeatureError(f"{other.instrument} has fewer than 50 bars before {bars.t[-1]}")
    sb = state(b, window=window)
    vals = np.asarray(sb["info_features"][variable], dtype=np.float64).copy()
    if variable in ("logret", "absret"):
        gap = np.concatenate(([True], np.diff(b.t) != b.step))
        vals[gap] = np.nan
    idx = np.searchsorted(b.t, bars.t)
    ok = idx < len(b)
    hit = np.zeros(len(bars), dtype=bool)
    hit[ok] = b.t[idx[ok]] == bars.t[ok]
    out = np.full(len(bars), np.nan)
    out[hit] = vals[idx[hit]]
    overlap = int(hit.sum())
    if overlap < crossmarket.MIN_OVERLAP:
        raise FeatureError(
            f"only {overlap} shared timestamps between {bars.instrument} and "
            f"{other.instrument}; need {crossmarket.MIN_OVERLAP}"
        )
    return out, {
        "shared_rows": overlap,
        "rows_without_b": int(len(bars) - overlap),
        "b_timeframe": other.timeframe,
        "b_resampled": b.timeframe != other.timeframe,
        "timestamps": "UTC epoch seconds at bar open on both sides; no forward fill",
    }


def clock_check(bars: Bars, other: Bars, *, max_lag: int = 2) -> dict[str, Any]:
    """Correlation of B's return at t with A's return at t+k, k in
    [-max_lag, max_lag]. Two series on the same clock co-move most at k=0. A
    clearly stronger link at k != 0 means B's timestamps may be offset; at
    k=+1 B's label would carry A's next bar (a look-ahead)."""
    b = _as_timeframe(other, bars.timeframe)
    al = crossmarket.align(bars, b)
    if not al["available"]:
        return {"available": False, "reason": al["reason"], "flagged": False}
    ra, rb = al["ra"], al["rb"]
    n = len(ra)
    lags = {}
    for k in range(-max_lag, max_lag + 1):
        if k >= 0:
            c = crossmarket.corr(rb[: n - k], ra[k:])
        else:
            c = crossmarket.corr(rb[-k:], ra[: n + k])
        lags[k] = c
    r0 = abs(lags[0].get("r") or 0.0)
    best = max(lags, key=lambda k: abs(lags[k].get("r") or 0.0))
    rb_ = abs(lags[best].get("r") or 0.0)
    pb = lags[best].get("p")
    flagged = bool(best != 0 and rb_ > r0 + 0.05 and pb is not None and pb < 0.01)
    return {
        "available": True,
        "rows": int(n),
        "correlation_by_lag": {str(k): v.get("r") for k, v in lags.items()},
        "strongest_lag": int(best),
        "flagged": flagged,
        "interpretation": (
            "B's return co-moves most with A's return "
            + ("at the same bar" if best == 0 else f"{best:+d} bar(s) away")
            + ("; the clocks may be offset, so a cross-asset lead cannot be trusted"
               if flagged else "")
        ),
    }


# --------------------------------------------------------------- regimes
def _anchors(n: int) -> list[int]:
    return list(range(FIRST_FIT, n, REFIT))


def hmm_online(bars: Bars, *, seed: int = 0) -> np.ndarray:
    """HMM state (0 calm, 1 normal, 2 turbulent) by forward filtering, the
    model refitted every ``REFIT`` rows on at most ``FIT_ROWS`` earlier rows."""
    x = regimes.hmm_features(bars)
    n = len(bars)
    out = np.full(n, np.nan)
    ok = np.isfinite(x).all(axis=1)
    anchors = _anchors(n)
    for j, a in enumerate(anchors):
        stop = anchors[j + 1] if j + 1 < len(anchors) else n
        rows = np.flatnonzero(ok[max(0, a - FIT_ROWS) : a]) + max(0, a - FIT_ROWS)
        if rows.size < 200:
            continue
        mu, sd = x[rows].mean(axis=0), x[rows].std(axis=0) + 1e-12
        model = regimes.GaussianHMM(n_states=3, iters=HMM_ITERS, seed=seed).fit(
            (x[rows] - mu) / sd
        )
        lo = max(0, a - HMM_WARM)
        post = model.filter((x[lo:stop] - mu) / sd)
        good = np.isfinite(post).all(axis=1)
        st = np.where(good, np.nanargmax(np.nan_to_num(post, nan=-1.0), axis=1), -1)
        part = st[a - lo :].astype(np.float64)
        part[part < 0] = np.nan
        out[a:stop] = part
    return out


def rule_codes(bars: Bars, name: str) -> np.ndarray:
    key, levels = RULE_LEVELS[name]
    lab = regimes.rule_states(bars)[key]
    out = np.full(len(bars), np.nan)
    for i, lv in enumerate(levels):
        out[lab == lv] = i
    return out


# ------------------------------------------------------------- anomalies
def iforest_online(bars: Bars, *, seed: int = 0) -> np.ndarray:
    """Isolation-forest anomaly score on (|return| z, range z), refitted every
    ``REFIT`` rows on at most ``FIT_ROWS`` earlier rows."""
    f = anomalies.features(bars)
    x = np.column_stack([f["abs_ret_z"], f["range_z"]])
    n = len(bars)
    out = np.full(n, np.nan)
    ok = np.isfinite(x).all(axis=1)
    anchors = _anchors(n)
    for j, a in enumerate(anchors):
        stop = anchors[j + 1] if j + 1 < len(anchors) else n
        rows = np.flatnonzero(ok[max(0, a - FIT_ROWS) : a]) + max(0, a - FIT_ROWS)
        if rows.size < 200:
            continue
        model = anomalies.IsolationForest(trees=IF_TREES, seed=seed + j).fit(x[rows])
        idx = np.flatnonzero(ok[a:stop]) + a
        if idx.size:
            out[idx] = model.score(x[idx])
    return out


# --------------------------------------------------------------- compute
def compute(
    spec: dict[str, Any],
    bars: Bars,
    *,
    window: int = 20,
    others: dict[str, Bars] | None = None,
    seed: int = 0,
) -> tuple[np.ndarray, dict[str, Any]]:
    spec = check_spec(spec)
    fam = spec["family"]
    meta: dict[str, Any] = {"spec": spec, "categorical": False, "levels": None}
    if fam == "cross_asset":
        other = (others or {}).get(spec["dataset"])
        if other is None:
            raise FeatureError(f"cross-asset source {spec['dataset']} is not loaded")
        if other.instrument.upper() == bars.instrument.upper():
            raise FeatureError("a cross-asset source must be another instrument")
        vals, rep = cross_values(bars, other, spec["variable"], window=window)
        meta.update(
            definition=f"{spec['variable']} of {spec['instrument']} at the bar with the same "
            f"open time (from {spec['dataset']})",
            lookback={"logret": 1, "absret": 1, "rv20": window + 1}[spec["variable"]],
            alignment=rep,
        )
        return vals, meta
    if fam == "regime":
        name = spec["name"]
        if name == "hmm":
            vals = hmm_online(bars, seed=seed)
            meta.update(
                definition="3-state Gaussian HMM state by forward filter (0 calm, 1 normal, "
                f"2 turbulent), refitted every {REFIT} bars on the previous {FIT_ROWS}",
                lookback=FIT_ROWS + HMM_WARM + 20,
                categorical=True,
                levels=list(HMM_LEVELS),
            )
        else:
            vals = rule_codes(bars, name)
            meta.update(
                definition=f"rule-based {RULE_LEVELS[name][0]} regime label (codes in level "
                "order; unknown is missing)",
                lookback=RULE_LOOKBACK[name],
                categorical=True,
                levels=list(RULE_LEVELS[name][1]),
            )
        return vals, meta
    name = spec["name"]
    if name == "iforest":
        vals = iforest_online(bars, seed=seed)
        meta.update(
            definition="isolation-forest score of (|return| z, range z), refitted every "
            f"{REFIT} bars on the previous {FIT_ROWS}",
            lookback=FIT_ROWS + Z_LOOKBACK,
        )
        return vals, meta
    f = anomalies.features(bars)
    if name not in f:
        vals = np.full(len(bars), np.nan)
        meta["reason"] = f"{name} is not available for this source"
    else:
        vals = np.asarray(f[name], dtype=np.float64)
    meta.update(
        definition=f"robust z-score ({name}) against the previous 500 values",
        lookback=Z_LOOKBACK,
    )
    return vals, meta


def extend(
    st: dict[str, Any],
    bars: Bars,
    specs: list[dict[str, Any]],
    *,
    window: int = 20,
    others: dict[str, Bars] | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """A copy of ``st`` with each spec's feature added to ``info_features``."""
    out = dict(st)
    info = dict(st["info_features"])
    look = dict(st.get("lookback", {}))
    derived = dict(st.get("derived", {}))
    for spec in specs:
        name = name_of(spec)
        if name in info:
            continue
        vals, meta = compute(spec, bars, window=window, others=others, seed=seed)
        info[name] = vals
        look[name] = int(meta["lookback"])
        derived[name] = meta
    out.update(info_features=info, lookback=look, derived=derived)
    return out


def apply_condition(st: dict[str, Any], target: str, condition: dict[str, Any]) -> dict[str, Any]:
    """The target kept only on bars where the regime feature has the stated
    level; every other bar becomes missing."""
    feat, level = condition["feature"], condition["level"]
    meta = st.get("derived", {}).get(feat)
    if meta is None or not meta.get("categorical"):
        raise FeatureError(f"{feat} is not a categorical feature of this state")
    levels = meta["levels"]
    if level not in levels:
        raise FeatureError(f"{level!r} is not a level of {feat}")
    mask = st["info_features"][feat] == levels.index(level)
    tv = st["targets"][target]
    targets = dict(st["targets"])
    targets[target] = Variable(
        tv.name, np.where(mask, tv.values, np.nan), tv.dimension,
        f"{tv.definition}, only on bars where {feat} is {level}",
    )
    out = dict(st)
    out.update(targets=targets, condition=dict(condition))
    return out


def _fingerprint(bars: Bars) -> tuple[Any, ...]:
    if not len(bars):
        return (bars.instrument, 0)
    return (bars.instrument, bars.timeframe, len(bars), int(bars.t[0]), int(bars.t[-1]),
            float(np.nansum(bars.close)), float(np.nansum(bars.volume)))


class Builder:
    """``state()`` plus the derived features a finding needs, with an
    optional regime condition on its target. Called like ``state``."""

    def __init__(
        self,
        specs: list[dict[str, Any]] | None = None,
        others: dict[str, Bars] | None = None,
        *,
        condition: dict[str, Any] | None = None,
        target: str | None = None,
        seed: int = 0,
    ) -> None:
        self.specs = [check_spec(s) for s in (specs or [])]
        if condition is not None:
            cspec = check_spec(condition["spec"])
            if cspec not in self.specs:
                self.specs.append(cspec)
            if target is None:
                raise FeatureError("a condition needs the target it restricts")
        self.others = dict(others or {})
        self.condition = condition
        self.target = target
        self.seed = seed
        self._memo: dict[tuple[Any, ...], dict[str, Any]] = {}

    @property
    def derived(self) -> bool:
        return bool(self.specs)

    def with_others(self, others: dict[str, Bars]) -> Builder:
        return Builder(self.specs, others, condition=self.condition, target=self.target,
                       seed=self.seed)

    def __call__(self, bars: Bars, max_rows: int | None = None, *, window: int = 20
                 ) -> dict[str, Any]:
        from research.infinity.engine import state

        if max_rows and len(bars) > max_rows:
            bars = bars.slice(len(bars) - max_rows, len(bars))
        key = (_fingerprint(bars), int(window))
        hit = self._memo.get(key)
        if hit is not None:
            return hit
        st = state(bars, window=window)
        if self.specs:
            st = extend(st, bars, self.specs, window=window, others=self.others, seed=self.seed)
        if self.condition is not None and self.target is not None:
            st = apply_condition(st, self.target, self.condition)
        if len(self._memo) >= MAX_MEMO:
            self._memo.pop(next(iter(self._memo)))
        self._memo[key] = st
        return st


# ------------------------------------------------------- pairing tests
def _joint(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    out = a * (int(max(b.max(), 0)) + 1) + b
    out[(a < 0) | (b < 0)] = -1
    return out


def _edges(x: np.ndarray, fit: np.ndarray, bins: int) -> np.ndarray:
    from research.infinity.finding import fit_edges_by

    return fit_edges_by(np.where(fit, x, np.nan), bins)


def beyond_own(
    xb: np.ndarray,
    xa: np.ndarray,
    y: np.ndarray,
    *,
    measure: str,
    lag: int,
    bins: int,
    fit: np.ndarray,
    test: slice,
    permutations: int = 99,
    alpha: float = 0.05,
    seed: int = 0,
) -> dict[str, Any]:
    """Does B's variable add information about A's target beyond A's own
    variable of the same name? Two conditions, both on the test region with
    bin edges from the fitting rows:

    1. conditional MI I(B; y | A) (for TE: I(y_t; B_{t-lag} | y_{t-1}, A_{t-lag}))
       above a circular-shift null of B;
    2. B more informative than A itself: the block-bootstrap interval of
       MI(B; y) - MI(A; y) (TE for TE) lies above zero.

    A near-copy of A passes (1) through information inside A's bins but fails
    (2), so a common shock is not mistaken for a lead."""
    from research.infinity.reliability import block_bootstrap_ci

    try:
        db = discretize(xb, _edges(xb, fit, bins))[test]
        da = discretize(xa, _edges(xa, fit, bins))[test]
        dy = discretize(y, _edges(y, fit, bins))[test]
    except ValueError as exc:
        return {"passed": False, "reason": f"cannot discretize: {exc}"}
    n = dy.shape[0]
    if measure == "te":
        k = max(int(lag), 1)
        y_now, y_past = dy[k:], dy[k - 1 : n - 1]
        a_past = da[k - lag : n - lag]
        z = _joint(y_past, a_past)

        def cond(bb: np.ndarray, _y: np.ndarray) -> float:
            return conditional_mi(y_now, bb[k - lag : n - lag], z)

        def diff(bb: np.ndarray, aa: np.ndarray, yy: np.ndarray) -> float:
            return transfer_entropy(bb, yy, lag) - transfer_entropy(aa, yy, lag)
    else:

        def cond(bb: np.ndarray, _y: np.ndarray) -> float:
            return conditional_mi(bb, dy, da)

        def diff(bb: np.ndarray, aa: np.ndarray, yy: np.ndarray) -> float:
            return mutual_information(bb, yy) - mutual_information(aa, yy)

    p, null = shift_null(cond, db, dy, permutations=permutations,
                         rng=np.random.default_rng(seed + 7))
    value = float(cond(db, dy))
    mean = float(null.mean()) if null.size else float("nan")
    ci = block_bootstrap_ci(diff, (db, da, dy), n_boot=200, seed=seed)
    cond_ok = bool(np.isfinite(p) and p <= alpha and value > mean)
    more_ok = ci.get("lo") is not None and ci["lo"] > 0
    reasons = []
    if not cond_ok:
        reasons.append(f"no information beyond A's own variable (conditional p={p:.3g})")
    if not more_ok:
        reasons.append("B is not more informative than A's own variable "
                       "(the interval of the difference includes 0)")
    return {
        "passed": bool(cond_ok and more_ok),
        "conditional_nats": value,
        "conditional_null_mean_nats": mean,
        "conditional_p": p,
        "difference_vs_own": ci,
        "rows": int(n),
        "reasons": reasons,
    }


def heterogeneity(
    x: np.ndarray,
    y: np.ndarray,
    codes: np.ndarray,
    level: int,
    *,
    bins: int,
    fit: np.ndarray,
    test: slice,
    permutations: int = 99,
    seed: int = 0,
    scale: np.ndarray | None = None,
    scale_x: bool = True,
) -> dict[str, Any]:
    """Is the x-y information larger inside the regime level than in the
    other levels? Statistic: MI inside the level minus the mean of the MI
    computed separately inside each other level (test region, edges from the
    fitting rows). Each level is scored on its own rows, so a mixture of
    volatility levels does not create dependence that no level has. Null:
    circular shifts of the regime labels, which keep their persistence but
    break their timing.

    ``scale`` (normally rv20, known at the close of t) divides y, and x when
    ``scale_x``, so that regimes defined by volatility do not differ merely
    because returns are larger in one of them."""
    if scale is not None:
        sc = np.where(np.asarray(scale) > 0, scale, np.nan)
        with np.errstate(divide="ignore", invalid="ignore"):
            y = y / sc
            if scale_x:
                x = x / sc
    try:
        dx = discretize(x, _edges(x, fit, bins))[test]
        dy = discretize(y, _edges(y, fit, bins))[test]
    except ValueError as exc:
        return {"p": float("nan"), "reason": f"cannot discretize: {exc}"}
    cc = np.where(np.isfinite(codes[test]), codes[test], -1).astype(np.int64)

    levels = sorted(int(v) for v in np.unique(cc) if v >= 0 and v != level)

    def stat(c: np.ndarray, _y: np.ndarray) -> float:
        inside = c == level
        if inside.sum() < 60:
            return float("nan")
        rest = [mutual_information(dx[c == lv], dy[c == lv]) for lv in levels
                if (c == lv).sum() >= 60]
        rest = [v for v in rest if np.isfinite(v)]
        if not rest:
            return float("nan")
        return mutual_information(dx[inside], dy[inside]) - float(np.mean(rest))

    p, null = shift_null(stat, cc, dy, permutations=permutations,
                         rng=np.random.default_rng(seed + 11))
    value = float(stat(cc, dy))
    return {
        "difference_nats": value,
        "null_mean_nats": float(null.mean()) if null.size else float("nan"),
        "p": p,
        "rows_inside": int((cc == level).sum()),
        "rows_outside": int(((cc >= 0) & (cc != level)).sum()),
    }


SCALE_FREE = frozenset({"logret", "absret", "range_rel"})


def own_variable(spec: dict[str, Any] | None) -> str | None:
    if spec and spec.get("family") == "cross_asset":
        return str(spec["variable"])
    return None


Loader = Callable[[str, str], Bars]
