"""Shared study context and the evidence evaluator every AMQI X engine uses.

Data layout (chronological):

    | research region (Phase 09 train / validation / test split) | sealed holdout |

The research region is what every discovery method sees. The final
``holdout`` fraction is touched only to confirm a finding that already
reached ``out_of_sample_validated`` on the research region, and each use is
written to the holdout register. Selection never sees it.

Events are evaluated at their confirmation bar with the Phase 09
``validation.validate``/``classify`` ladder. Two corrections are applied
first, both found by running the engines on random walks:

* events closer than ``horizon`` bars to the previous kept event are
  dropped, so forward windows never overlap and the p-value is not inflated
  by counting one move several times;
* a magnitude outcome uses the absolute log move over the horizon divided by
  one constant (the training scale) minus the training mean for the bar's
  Phase 09 volatility state. Dividing by the ATR at the event instead makes
  any event that follows a wide bar look "quieter" on pure noise. The multiple-testing family is
the larger of the batch and the effective number of distinct trials the
ledger holds for the dataset, so running more experiments can only make the
correction stricter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from research.amqi_x import rigor
from research.amqi_x.knowledge import KnowledgeStore, digest
from research.discovery import stats
from research.discovery.bars import Bars, dataset_label
from research.discovery.discovery import chrono_split
from research.discovery.evidence import forward_atr_returns
from research.discovery.features import atr
from research.discovery.store import code_version
from research.intelligence import regimes, validation

ALPHA = 0.05
HOLDOUT_FRACTION = 0.15
# After this many configurations have looked at it, the holdout is no
# longer treated as untouched and no longer upgrades anything.
HOLDOUT_BUDGET = 25
MIN_EVENTS = 30
# Purged k-fold of the selection procedure (gates out_of_sample_validated).
CV_FOLDS = 5
CV_MIN_POSITIVE = 0.6
# Embargoed walk-forward after the training split (gates walk_forward_validated).
WF_WINDOWS = 4
WF_SAME_SIGN = 0.75
WINDOW_MIN_EVENTS = 10


@dataclass
class StudyContext:
    bars: Bars
    research: Bars
    label: str
    holdout_start: int
    horizon: int
    code: str
    seed: int = 0
    store: KnowledgeStore | None = None
    fwd: np.ndarray = field(init=False)
    abs_fwd: np.ndarray = field(init=False)

    def __post_init__(self) -> None:
        ref = chrono_split(len(self.research)).train.stop
        self.fwd = signed_target(self.bars, self.horizon, ref)
        self.abs_fwd = np.abs(self.fwd)

    @property
    def instrument(self) -> str:
        return self.bars.instrument

    @property
    def timeframe(self) -> str:
        return self.bars.timeframe

    @property
    def series(self) -> str:
        return self.bars.series

    @property
    def data_end(self) -> int:
        return int(self.bars.t[-1]) if len(self.bars) else 0

    def head(self) -> dict[str, Any]:
        return {
            "dataset": self.label,
            "instrument": self.instrument,
            "timeframe": self.timeframe,
            "series": self.series,
            "data_end": self.data_end,
            "code_version": self.code,
        }


def context(
    bars: Bars,
    *,
    horizon: int = 10,
    holdout: float = HOLDOUT_FRACTION,
    seed: int = 0,
    store: KnowledgeStore | None = None,
) -> StudyContext:
    n = len(bars)
    h = int(n * (1 - holdout)) if holdout > 0 else n
    return StudyContext(
        bars=bars,
        research=bars.slice(0, h),
        label=dataset_label(bars),
        holdout_start=h,
        horizon=horizon,
        code=code_version(),
        seed=seed,
        store=store,
    )


def thin(idx: np.ndarray, d: np.ndarray, horizon: int) -> tuple[np.ndarray, np.ndarray]:
    """Keep events at least ``horizon`` bars apart (first one wins)."""
    order = np.argsort(idx, kind="stable")
    idx, d = idx[order], d[order]
    keep = np.zeros(len(idx), dtype=bool)
    last = -(10**12)
    for k, i in enumerate(idx):
        if i - last >= horizon:
            keep[k] = True
            last = i
    return idx[keep], d[keep]


ATR_FLOOR = 0.1
INTRADAY_SECONDS = 4 * 3600
MIN_CELL = 30


def inactive(bars: Bars) -> np.ndarray:
    """Bars with no range and no volume: a closed market filled with flat candles
    (Dukascopy weekends). They carry no information and are not events."""
    vol = np.nan_to_num(np.asarray(bars.volume, dtype=float), nan=0.0)
    return (bars.high <= bars.low) & ~(vol > 0)


def signed_target(bars: Bars, horizon: int, ref_stop: int) -> np.ndarray:
    """Phase 08 forward move in ATR units, undefined where the ATR is degenerate.

    Wilder's ATR decays geometrically over flat bars, so after a weekend of
    flat candles it is ~1e-90 and the ratio explodes. Bars that are inactive,
    or whose ATR is below ``ATR_FLOOR`` x the median active ATR of the
    training split (``ref_stop``), get NaN.
    """
    out = forward_atr_returns(bars, horizon)
    a = atr(bars, 14)
    act = ~inactive(bars)
    ref = a[:ref_stop][act[:ref_stop] & np.isfinite(a[:ref_stop])]
    floor = ATR_FLOOR * float(np.median(ref)) if len(ref) else 0.0
    with np.errstate(invalid="ignore"):
        bad = ~act | ~np.isfinite(a) | (a <= floor)
    out[bad] = np.nan
    return out


def magnitude_target(bars: Bars, horizon: int, train_stop: int) -> np.ndarray:
    """|log C[t+h] - log C[t]| / s - m[cell of t]; s and m from training.

    The cell is the Phase 09 volatility state, and for intraday data also the
    UTC hour, because absolute moves are seasonal by session: without it,
    any pattern that forms at the London or New York open looks predictive.
    Inactive bars are excluded from the target and from the means.
    """
    lc = np.log(bars.close)
    y = np.full(len(bars), np.nan)
    y[: len(bars) - horizon] = np.abs(lc[horizon:] - lc[:-horizon])
    y[inactive(bars)] = np.nan
    scale = float(np.nanstd(y[:train_stop])) or 1.0
    y = y / scale
    state = np.asarray(regimes.rule_states(bars)["volatility"]).astype(str)
    cell = state
    step = float(np.median(np.diff(bars.t))) if len(bars) > 1 else 0.0
    if 0 < step < INTRADAY_SECONDS:
        hour = ((bars.t // 3600) % 24).astype(str)
        cell = np.char.add(np.char.add(state, "|"), hour)
    train = np.zeros(len(bars), dtype=bool)
    train[:train_stop] = True
    fin = np.isfinite(y)
    overall = float(np.nanmean(y[train])) if (fin & train).any() else float(np.nanmean(y))
    state_mu: dict[str, float] = {}
    for lab in np.unique(state):
        tr = (state == lab) & train & fin
        state_mu[lab] = float(y[tr].mean()) if tr.any() else overall
    out = y.copy()
    for lab in np.unique(cell):
        m = cell == lab
        tr = m & train & fin
        if tr.sum() >= MIN_CELL:
            mu = float(y[tr].mean())
        else:
            mu = state_mu[str(lab).split("|")[0]]
        out[m] = y[m] - mu
    return out


def _holdout_check(
    ctx: StudyContext, idx: np.ndarray, d: np.ndarray, fwd: np.ndarray, sign: float, key: str
) -> dict[str, Any]:
    """One look at the untouched final holdout for one configuration.

    A configuration that has not seen the holdout is refused once
    ``HOLDOUT_BUDGET`` distinct configurations have: the bars are then not
    read at all, and the finding has to wait for a newer dataset version.
    Looking again with the same configuration reads the same bars and adds
    no new configuration.
    """
    region = slice(ctx.holdout_start, len(ctx.bars) - ctx.horizon)
    uses = None
    if ctx.store is not None:
        seen = ctx.store.holdout_seen(ctx.label, key)
        before = ctx.store.holdout_uses(ctx.label)
        if not seen and before >= HOLDOUT_BUDGET:
            return {
                "n": 0,
                "status": "budget_exhausted",
                "uses": before,
                "untouched": False,
                "note": f"{before} configurations already used this holdout; not read",
            }
        uses = ctx.store.touch_holdout(ctx.label, ctx.holdout_start, key, "confirm finding")
    mask = (idx >= region.start) & (idx < region.stop)
    vals = d[mask] * fwd[idx[mask]]
    vals = vals[np.isfinite(vals)]
    base = fwd[region]
    base = base[np.isfinite(base)]
    if len(vals) < 10 or len(base) <= len(vals):
        return {"n": int(len(vals)), "status": "too_few_events", "uses": uses, "untouched": True}
    ok = np.isfinite(fwd[idx[mask]])
    edge = float(vals.mean() - d[mask][ok].mean() * base.mean())
    p = stats.random_subset_p(fwd[idx[mask]][ok], d[mask][ok], base)
    one_sided = p / 2 if np.sign(edge) == sign else 1 - p / 2
    return {
        "n": int(len(vals)),
        "edge": edge,
        "p_one_sided": float(one_sided),
        "same_sign": bool(np.sign(edge) == sign),
        "uses": uses,
        "untouched": True,
        "status": "confirmed"
        if np.sign(edge) == sign and one_sided < ALPHA
        else ("reversed" if np.sign(edge) != sign else "not_significant"),
    }


def fisher_p(ps: list[float]) -> float:
    """Fisher's combination of one-sided p-values (chi-square, 2k dof, closed form)."""
    ps = [min(max(float(p), 1e-300), 1.0) for p in ps if p is not None and np.isfinite(p)]
    if not ps:
        return 1.0
    half = -sum(np.log(p) for p in ps)  # X / 2
    term, total = 1.0, 1.0
    for j in range(1, len(ps)):
        term *= half / j
        total += term
    return float(min(1.0, np.exp(-half) * total))


def _window_edge(
    fwd: np.ndarray, idx: np.ndarray, d: np.ndarray, a: int, b: int, horizon: int, sign: float
) -> dict[str, Any]:
    """Edge of events in [a, b) whose outcome ends inside the window (purged)."""
    stop = b - horizon
    m = (idx >= a) & (idx < stop)
    i, dd = idx[m], d[m]
    ok = np.isfinite(fwd[i])
    i, dd = i[ok], dd[ok]
    base = fwd[a:stop]
    base = base[np.isfinite(base)]
    out: dict[str, Any] = {"start": int(a), "end": int(b), "n": int(len(i))}
    if len(i) < WINDOW_MIN_EVENTS or len(base) <= len(i):
        return out | {"edge": None, "p_one_sided": None}
    edge = float(np.mean(dd * fwd[i]) - dd.mean() * base.mean())
    p = stats.random_subset_p(fwd[i], dd, base)
    one = p / 2 if np.sign(edge) == sign else 1 - p / 2
    return out | {"edge": edge, "p_one_sided": float(one)}


def embargoed_walk_forward(
    fwd: np.ndarray,
    idx: np.ndarray,
    d: np.ndarray,
    *,
    start: int,
    stop: int,
    horizon: int,
    embargo: int,
    sign: float,
    windows: int = WF_WINDOWS,
) -> dict[str, Any]:
    """Frozen-rule walk-forward over the bars after the training split.

    The rule (and its direction) was fixed on the training split. The region
    ``[start, stop)`` is cut into consecutive windows with ``embargo`` bars
    between them, and an event counts only if its outcome ends inside its
    own window, so no outcome overlaps the next window or the training data.
    Pass: at least 3 usable windows, a same-sign share of at least
    ``WF_SAME_SIGN`` and a Fisher-combined one-sided p below ``ALPHA``.
    """
    base = {"method": "embargoed walk-forward, frozen rule", "embargo": int(embargo)}
    span = stop - start - embargo * (windows - 1)
    if not sign or span < windows * max(50, 3 * horizon):
        return base | {
            "passed": False,
            "status": "not_applicable",
            "windows": [],
            "reason": "too few bars after the training split",
        }
    w = span // windows
    wins = [
        _window_edge(
            fwd, idx, d, start + k * (w + embargo), start + k * (w + embargo) + w, horizon, sign
        )
        for k in range(windows)
    ]
    usable = [x for x in wins if x["edge"] is not None]
    share = float(np.mean([np.sign(x["edge"]) == sign for x in usable])) if usable else None
    comb = fisher_p([x["p_one_sided"] for x in usable]) if usable else 1.0
    passed = len(usable) >= 3 and share is not None and share >= WF_SAME_SIGN and comb < ALPHA
    return base | {
        "passed": bool(passed),
        "status": "passed" if passed else "failed",
        "windows": wins,
        "usable": len(usable),
        "same_sign_share": share,
        "combined_p": comb,
    }


def purged_cv(
    fwd: np.ndarray,
    idx: np.ndarray,
    dirs: np.ndarray | None,
    *,
    n: int,
    horizon: int,
    embargo: int,
    refit: Any = None,
    k: int = CV_FOLDS,
) -> dict[str, Any]:
    """Purged, embargoed k-fold cross-validation of the selection procedure.

    For each contiguous fold, rows within ``embargo`` bars of it are removed
    from training. ``refit(train_mask)`` re-selects the rule on the remaining
    rows (thresholds at the same quantile levels); without it the rule is
    fixed and only the direction is re-chosen when it was data-chosen. The
    chosen rule is then scored on the fold, counting only events whose
    outcome ends inside the fold.
    Pass: at least 3 usable folds, a positive share of at least
    ``CV_MIN_POSITIVE`` and a positive mean score.
    """
    folds = []
    for train_mask, fold in rigor.purged_kfold(n, k, embargo):
        if refit is not None:
            i_k, d_k = np.asarray(refit(train_mask), dtype=int), None
        else:
            i_k, d_k = idx, dirs
        i_k = i_k[i_k < n]
        if d_k is None:
            tr = i_k[train_mask[i_k]]
            v = fwd[tr]
            v = v[np.isfinite(v)]
            sgn = 1.0 if (len(v) and v.mean() >= 0) else -1.0
            d_k = np.full(len(i_k), sgn)
        i_k, d_k = thin(i_k, np.asarray(d_k, dtype=float), horizon)
        r = _window_edge(fwd, i_k, d_k, fold.start, fold.stop, horizon, 1.0)
        folds.append({"fold": [fold.start, fold.stop], "n": r["n"], "score": r["edge"]})
    vals = np.array([f["score"] for f in folds if f["score"] is not None], dtype=float)
    passed = len(vals) >= 3 and float(np.mean(vals > 0)) >= CV_MIN_POSITIVE and vals.mean() > 0
    return {
        "method": "purged k-fold of the selection procedure"
        + (" (thresholds refit per fold)" if refit is not None else " (rule fixed)"),
        "embargo": int(embargo),
        "folds": folds,
        "usable": int(len(vals)),
        "positive_share": float(np.mean(vals > 0)) if len(vals) else None,
        "mean_score": float(vals.mean()) if len(vals) else None,
        "passed": bool(passed),
    }


def evaluate(
    ctx: StudyContext,
    candidates: list[dict[str, Any]],
    *,
    family: str,
    magnitude: bool = False,
) -> list[dict[str, Any]]:
    """Grade candidate event sets.

    Each candidate has ``key`` (stable id), ``idx`` (confirmation bars on the
    full dataset) and ``dirs`` (+1/-1 per event, or None to let the training
    split choose one direction). ``magnitude`` tests the absolute forward
    move instead of the signed move (direction-free outcome).
    """
    research_n = len(ctx.research)
    split = chrono_split(research_n)
    if magnitude:
        fwd_full = magnitude_target(ctx.bars, ctx.horizon, split.train.stop)
        rfwd = fwd_full[:research_n].copy()
        # Outcomes that would read holdout bars are purged from the research copy.
        rfwd[max(0, research_n - ctx.horizon) :] = np.nan
    else:
        fwd_full = ctx.fwd
        rfwd = signed_target(ctx.research, ctx.horizon, split.train.stop)
    sd = float(np.nanstd(rfwd[split.train]))
    embargo = max(split.embargo, ctx.horizon)
    results = []
    for c in candidates:
        idx_all = np.asarray(c["idx"], dtype=int)
        dirs = c.get("dirs")
        if magnitude:
            d_all = np.ones(len(idx_all))
        elif dirs is None:
            tm = (idx_all >= split.train.start) & (idx_all < split.train.stop)
            v = rfwd[idx_all[tm & (idx_all < research_n)]]
            v = v[np.isfinite(v)]
            sign = 1.0 if (len(v) and v.mean() >= 0) else -1.0
            d_all = np.full(len(idx_all), sign)
        else:
            d_all = np.asarray(dirs, dtype=float)
        raw_events = len(idx_all)
        idx_all, d_all = thin(idx_all, d_all, ctx.horizon)
        c = {**c, "raw_events": raw_events}
        inside = idx_all < research_n
        v = validation.validate(
            ctx.research,
            idx_all[inside],
            d_all[inside],
            horizon=ctx.horizon,
            split=split,
            seed=ctx.seed,
            fwd=rfwd,
        )
        results.append({"candidate": c, "v": v, "idx": idx_all, "d": d_all, "chosen": dirs is None})
    trials_m = len(results)
    if ctx.store is not None:
        for r in results:
            ctx.store.add_trial(
                family=family + (":magnitude" if magnitude else ""),
                config_hash=digest(r["candidate"]["key"]),
                dataset=ctx.label,
                statistic=r["v"]["train"]["edge_atr"],
                p_value=r["v"]["train"]["p"],
                n=r["v"]["train"]["n"],
                signature=[int(i) for i in r["idx"][:256]],
            )
        trials_m = max(trials_m, ctx.store.trial_summary(dataset=ctx.label)["effective"])
    qs = rigor.bh_with_m([r["v"]["train"]["p"] for r in results], trials_m)
    out = []
    for r, q in zip(results, qs, strict=True):
        v = r["v"]
        v["train"]["q"] = float(q)
        v["multiple_testing"] = (
            f"Benjamini-Hochberg with family size {trials_m} (batch {len(results)}, "
            "or the effective trials in the ledger for this dataset if larger)"
        )
        grade, reasons = validation.classify(v, ALPHA, MIN_EVENTS)
        if ctx.series == "synthetic" and grade not in ("rejected", "inconclusive"):
            reasons.append("synthetic series: calibration only, never market evidence")
        edge = v["train"]["edge_atr"]
        sign = float(np.sign(edge)) if np.isfinite(edge) else 0.0
        inside = r["idx"][r["idx"] < research_n]
        cv = purged_cv(
            rfwd,
            inside,
            None if (r["chosen"] and not magnitude) else r["d"][: len(inside)],
            n=research_n,
            horizon=ctx.horizon,
            embargo=embargo,
            refit=r["candidate"].get("refit"),
        )
        wf = embargoed_walk_forward(
            rfwd,
            inside,
            r["d"][: len(inside)],
            start=split.train.stop + embargo,
            stop=research_n,
            horizon=ctx.horizon,
            embargo=embargo,
            sign=sign,
        )
        if validation.at_least(grade, "out_of_sample_validated") and not cv["passed"]:
            grade = "statistically_supported"
            reasons.append(
                f"purged CV of the selection procedure did not pass: {cv['usable']} usable "
                f"folds, positive share {cv['positive_share']}, mean {cv['mean_score']}"
            )
        if grade == "walk_forward_validated" and not wf["passed"]:
            grade = "out_of_sample_validated"
            reasons.append(
                f"embargoed walk-forward {wf['status']}: {wf.get('usable', 0)} usable windows, "
                f"same-sign share {wf.get('same_sign_share')}, combined p {wf.get('combined_p')}"
            )
        holdout = None
        if validation.at_least(grade, "out_of_sample_validated"):
            hkey = r["candidate"]["key"] + (":magnitude" if magnitude else "")
            holdout = _holdout_check(ctx, r["idx"], r["d"], fwd_full, sign, hkey)
            if holdout["status"] == "reversed":
                grade = "rejected"
                reasons.append("the untouched final holdout reverses the sign")
            elif holdout["status"] != "confirmed" and grade == "walk_forward_validated":
                grade = "out_of_sample_validated"
                reasons.append(
                    f"the untouched final holdout did not confirm ({holdout['status']}); "
                    "walk_forward_validated needs its confirmation"
                )
        tr = v["train"]
        feas = rigor.feasibility(tr["n"], sd)
        out.append(
            {
                "key": r["candidate"]["key"],
                "grade": grade,
                "reasons": reasons,
                "direction": "magnitude" if magnitude else (int(sign) if sign else 0),
                "events": int(len(r["idx"])),
                "validation": v,
                "holdout": holdout,
                "purged_cv": cv,
                "walk_forward_embargoed": wf,
                "feasibility": feas,
                "confidence": {
                    "train_edge_atr": edge,
                    "train_p": tr["p"],
                    "q": tr["q"],
                    "ci95": tr.get("ci95"),
                    "n_train": tr["n"],
                    "validation_edge_atr": v["validation"]["edge_atr"],
                    "test_edge_atr": v["test"]["edge_atr"],
                    "power_at_0_1_atr": feas["power_at_target"],
                    "family_size": trials_m,
                },
                "meta": {k: val for k, val in r["candidate"].items() if k not in ("idx", "dirs")},
            }
        )
    return out


LIMITATIONS = [
    "historical bars only; no order flow, no fundamentals, no calendar data",
    "a pattern is a measured regularity on one dataset, not a prediction or a trading signal",
    "evidence grades follow the Phase 09 ladder; tradability is not assessed here",
]
