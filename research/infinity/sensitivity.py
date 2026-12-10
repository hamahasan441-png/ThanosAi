"""Sensitivity analysis: does a finding survive reasonable choices?

One pre-declared grid. Each variant re-runs *the same test* as the base
(``finding.retest``: fitting rows = first 60%, test region = last 40%) with
one choice changed:

=============  =========================================================
dimension      variants
=============  =========================================================
binning        equal-width bins instead of quantile bins (relations)
bins           4, 6, 8, 10 bins (relations)
lag            neighbouring lags: TE lag +/- 1, 3, 5; MI source lag 1, 2
window         rolling window 10 and 40 instead of 20 (window inputs)
transform      rank, signed log, winsorised 1% (equal-width bins, since
               quantile bins are invariant to monotone transforms)
volnorm        source and magnitude target divided by rv20 (relations)
sampling       the next coarser timeframes with at least 1,500 bars
session        UTC hours 00-11 and 12-23 only
missing        2% and 5% of bars removed in 24-bar gaps
outliers       rows with |next return| above the fitting-row 99th
               percentile removed; target winsorised at 1%/99%
=============  =========================================================

Variant p-values are adjusted with Benjamini-Hochberg over the grid. A
variant *supports* the finding when its adjusted q <= alpha, it beats its
null, and its sign agrees with the base (rank correlation for relations,
coefficient signs for equations).

Classification (fixed thresholds):

* ``failed``: the base test does not pass;
* ``inconclusive``: fewer than 60% of applicable variants could be computed;
* ``stable``: at least 80% of computed variants support;
* ``parameter_dependent``: 40-80%;
* ``fragile``: below 40%.

Only ``stable`` findings may receive strong evidence classifications.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from research.amqi_x import rigor
from research.discovery.bars import TIMEFRAMES, Bars, resample
from research.infinity.engine import state
from research.infinity.finding import Finding, chronological, retest
from research.infinity.sign import shifted, spearman
from research.infinity.temporal import inputs_of

STABLE = 0.8
DEPENDENT = 0.4
MIN_COMPUTABLE = 0.6
WINDOW_INPUTS = {"vol20", "rv20", "er20", "volume_rel"}
CLASSES = ("stable", "parameter_dependent", "fragile", "failed", "inconclusive")


@dataclass(frozen=True)
class Variant:
    name: str
    dimension: str
    # returns (state, retest kwargs) or None when not applicable
    build: Callable[[Bars, Finding, dict[str, Any], int], tuple[dict[str, Any], dict] | None]


def _transform(kind: str) -> Callable[[np.ndarray], np.ndarray]:
    def rank(x: np.ndarray) -> np.ndarray:
        out = np.full_like(x, np.nan, dtype=np.float64)
        m = np.isfinite(x)
        order = np.argsort(x[m], kind="mergesort")
        r = np.empty(order.size)
        r[order] = np.arange(order.size)
        out[m] = r
        return out

    def slog(x: np.ndarray) -> np.ndarray:
        return np.sign(x) * np.log1p(np.abs(x) / (np.nanmedian(np.abs(x)) + 1e-12))

    def winsor(x: np.ndarray) -> np.ndarray:
        lo, hi = np.nanquantile(x, [0.01, 0.99])
        return np.clip(x, lo, hi)

    return {"rank": rank, "signed_log": slog, "winsor": winsor}[kind]


def _drop_gaps(bars: Bars, share: float, seed: int, block: int = 24) -> Bars:
    n = len(bars)
    rng = np.random.default_rng(seed)
    keep = np.ones(n, dtype=bool)
    target = int(n * share)
    while (~keep).sum() < target:
        a = int(rng.integers(0, max(1, n - block)))
        keep[a : a + block] = False
    idx = np.flatnonzero(keep)
    return Bars(
        instrument=bars.instrument,
        timeframe=bars.timeframe,
        t=bars.t[idx],
        open=bars.open[idx],
        high=bars.high[idx],
        low=bars.low[idx],
        close=bars.close[idx],
        volume=bars.volume[idx],
        spread=None if bars.spread is None else bars.spread[idx],
        source=bars.source,
        series=bars.series,
        meta={**bars.meta, "gaps_removed_share": share},
    )


def _target(f: Finding, st: dict[str, Any]) -> np.ndarray:
    return st["targets"][f.target].values


def _fit_rows(n: int) -> np.ndarray:
    return chronological(n)[0]


def _categorical(f: Finding, st: dict[str, Any]) -> bool:
    return bool(st.get("derived", {}).get(f.source or "", {}).get("categorical"))


def grid(base_timeframe: str, rows: int, rebuild: Callable[..., dict[str, Any]] = state
         ) -> list[Variant]:
    """``rebuild`` recomputes the state (``state`` or a ``features.Builder``
    that adds the finding's derived features)."""
    v: list[Variant] = []

    def rel_only(fn: Callable[..., Any]) -> Callable[..., Any]:
        def wrap(b: Bars, f: Finding, st: dict[str, Any], seed: int) -> Any:
            return fn(b, f, st, seed) if f.kind == "relation" else None

        return wrap

    def numeric(fn: Callable[..., Any]) -> Callable[..., Any]:
        # binning, bin counts, transforms and rescaling are undefined for a
        # categorical source (a regime label).
        def wrap(b: Bars, f: Finding, st: dict[str, Any], seed: int) -> Any:
            if f.kind != "relation" or _categorical(f, st):
                return None
            return fn(b, f, st, seed)

        return wrap

    v.append(Variant("binning_uniform", "binning",
                     numeric(lambda b, f, st, s: (st, {"binning": "uniform"}))))
    for k in (4, 6, 8, 10):
        v.append(
            Variant(
                f"bins_{k}",
                "bins",
                numeric(lambda b, f, st, s, k=k: None if k == f.bins else (st, {"bins": k})),
            )
        )

    def lag_variant(k: int) -> Callable[..., Any]:
        def build(b: Bars, f: Finding, st: dict[str, Any], s: int) -> Any:
            if f.kind != "relation":
                return None
            if f.measure == "te":
                return None if k == f.lag else (st, {"lag": k})
            if k > 2:
                return None
            return st, {"x_override": shifted(st["info_features"][f.source], k)}

        return build

    for k in (1, 2, 3, 5):
        v.append(Variant(f"lag_{k}", "lag", lag_variant(k)))

    def window_variant(w: int) -> Callable[..., Any]:
        def build(b: Bars, f: Finding, st: dict[str, Any], s: int) -> Any:
            if not set(inputs_of(f)) & WINDOW_INPUTS:
                return None
            return rebuild(b, window=w), {}

        return build

    v.append(Variant("window_10", "window", window_variant(10)))
    v.append(Variant("window_40", "window", window_variant(40)))
    for kind in ("rank", "signed_log", "winsor"):
        v.append(
            Variant(
                f"transform_{kind}",
                "transform",
                numeric(
                    lambda b, f, st, s, kind=kind: (
                        st,
                        {
                            "binning": "uniform",
                            "x_override": _transform(kind)(st["info_features"][f.source]),
                        },
                    )
                ),
            )
        )

    def volnorm(b: Bars, f: Finding, st: dict[str, Any], s: int) -> Any:
        if f.kind != "relation" or f.source == "rv20" or _categorical(f, st):
            return None
        rv = st["info_features"]["rv20"]
        with np.errstate(divide="ignore", invalid="ignore"):
            x = st["info_features"][f.source] / np.where(rv > 0, rv, np.nan)
            y = _target(f, st)
            if f.target in ("next_ret", "next_absret", "next_range"):
                y = y / np.where(rv > 0, rv, np.nan)
        return st, {"x_override": x, "y_override": y}

    v.append(Variant("volnorm_rv20", "volnorm", volnorm))
    step = TIMEFRAMES.get(base_timeframe.upper(), 0)
    coarser = [
        tf
        for tf, sec in sorted(TIMEFRAMES.items(), key=lambda kv: kv[1])
        if step and sec > step and sec % step == 0 and rows * step / sec >= 1500
    ][:2]
    for tf in coarser:
        v.append(
            Variant(
                f"resample_{tf}",
                "sampling",
                lambda b, f, st, s, tf=tf: (rebuild(resample(b, tf), window=int(st["window"])), {}),
            )
        )

    def session(lo: int, hi: int) -> Callable[..., Any]:
        def build(b: Bars, f: Finding, st: dict[str, Any], s: int) -> Any:
            hours = (st["t"] // 3600) % 24
            if step >= 86400:
                return None
            y = np.where((hours >= lo) & (hours < hi), _target(f, st), np.nan)
            return st, {"y_override": y}

        return build

    v.append(Variant("session_utc_00_11", "session", session(0, 12)))
    v.append(Variant("session_utc_12_23", "session", session(12, 24)))
    for share in (0.02, 0.05):
        v.append(
            Variant(
                f"gaps_{int(share * 100)}pct",
                "missing",
                lambda b, f, st, s, share=share: (
                    rebuild(_drop_gaps(b, share, s), window=int(st["window"])),
                    {},
                ),
            )
        )

    def outliers(mode: str) -> Callable[..., Any]:
        def build(b: Bars, f: Finding, st: dict[str, Any], s: int) -> Any:
            fit = _fit_rows(st["rows"])
            r = np.abs(st["targets"]["next_ret"].values)
            cap = np.nanquantile(np.where(fit, r, np.nan), 0.99)
            y = _target(f, st)
            if mode == "trim":
                return st, {"y_override": np.where(r > cap, np.nan, y)}
            lo, hi = np.nanquantile(np.where(fit, y, np.nan), [0.01, 0.99])
            return st, {"y_override": np.clip(y, lo, hi)}

        return build

    v.append(Variant("outliers_trim_1pct", "outliers", outliers("trim")))
    v.append(Variant("outliers_winsor_1pct", "outliers", outliers("winsor")))
    return v


def _sign_of(f: Finding, st: dict[str, Any], kw: dict[str, Any], res: dict[str, Any]) -> int:
    if f.kind == "equation":
        return 1 if res.get("same_sign") else -1
    x = kw.get("x_override")
    if x is None:
        x = st["info_features"].get(f.source)
    y = kw.get("y_override")
    if y is None:
        y = _target(f, st)
    if x is None:
        return 0
    x = shifted(x, int(kw.get("lag", f.lag)) if f.measure == "te" else 0)
    _, test = chronological(st["rows"])
    r = spearman(x[test], y[test])
    return int(np.sign(r)) if np.isfinite(r) else 0


def classify(base_supported: bool, computed_share: float, supported_share: float) -> str:
    """Pre-declared thresholds. A finding that holds under only one
    configuration has a low supported share and is fragile, never stable."""
    if not base_supported:
        return "failed"
    if computed_share < MIN_COMPUTABLE:
        return "inconclusive"
    if supported_share >= STABLE:
        return "stable"
    if supported_share >= DEPENDENT:
        return "parameter_dependent"
    return "fragile"


def analyse(
    f: Finding,
    bars: Bars,
    *,
    window: int = 20,
    max_rows: int | None = None,
    alpha: float = 0.05,
    permutations: int = 99,
    seed: int = 0,
    max_variants: int = 40,
    deadline: Callable[[], bool] | None = None,
    build: Callable[..., dict[str, Any]] | None = None,
    extra: list[Variant] | None = None,
) -> dict[str, Any]:
    """Run the grid for one finding on one dataset. ``build`` replaces
    ``state`` for findings on derived features; ``extra`` variants are
    appended to the pre-declared grid (the M10 regime-method variant)."""
    build = build or state
    if max_rows and len(bars) > max_rows:
        bars = bars.slice(len(bars) - max_rows, len(bars))
    base_st = build(bars, window=window)
    fit, test = chronological(base_st["rows"])
    base = retest(f, base_st, fit=fit, test=test, permutations=permutations, alpha=alpha, seed=seed)
    base_sign = _sign_of(f, base_st, {}, base)
    variants = (grid(bars.timeframe, base_st["rows"], build) + list(extra or []))[:max_variants]
    rows: list[dict[str, Any]] = []
    for i, var in enumerate(variants):
        if deadline is not None and deadline():
            rows.append({"name": var.name, "dimension": var.dimension, "status": "not_run_time"})
            continue
        built = var.build(bars, f, base_st, seed + i)
        if built is None:
            rows.append({"name": var.name, "dimension": var.dimension, "status": "not_applicable"})
            continue
        st, kw = built
        vfit, vtest = chronological(st["rows"])
        res = retest(
            f, st, fit=vfit, test=vtest, permutations=permutations, alpha=alpha, seed=seed, **kw
        )
        stat = res.get("excess_nats", res.get("test_r2"))
        rows.append(
            {
                "name": var.name,
                "dimension": var.dimension,
                "status": res["status"],
                "p": res.get("p"),
                "statistic": stat,
                "rows": res.get("rows"),
                "sign": _sign_of(f, st, kw, res) if res["status"] != "not_computable" else 0,
                "reasons": res.get("reasons", []),
            }
        )
    computed = [r for r in rows if r["status"] in ("supported", "not_supported")]
    q = rigor.bh_with_m([r["p"] if r["p"] is not None else 1.0 for r in computed])
    for r, qv in zip(computed, q, strict=True):
        r["q"] = float(qv)
        r["supports"] = bool(
            r["status"] == "supported" and qv <= alpha and r["sign"] == base_sign and base_sign != 0
        )
    applicable = [r for r in rows if r["status"] != "not_applicable"]
    share_computed = len(computed) / len(applicable) if applicable else 0.0
    share = sum(r["supports"] for r in computed) / len(computed) if computed else 0.0
    cls = classify(base["status"] == "supported", share_computed, share)
    by_dim: dict[str, dict[str, int]] = {}
    for r in computed:
        d = by_dim.setdefault(r["dimension"], {"computed": 0, "supports": 0})
        d["computed"] += 1
        d["supports"] += int(r["supports"])
    return {
        "classification": cls,
        "base": {**base, "sign": base_sign},
        "variants": rows,
        "supported_share": round(share, 4),
        "computed_share": round(share_computed, 4),
        "by_dimension": by_dim,
        "failing_dimensions": sorted(d for d, c in by_dim.items() if c["supports"] < c["computed"]),
        "thresholds": {
            "stable": STABLE,
            "parameter_dependent": DEPENDENT,
            "min_computed": MIN_COMPUTABLE,
            "alpha": alpha,
            "multiple_testing": "Benjamini-Hochberg over the computed variants",
        },
    }
