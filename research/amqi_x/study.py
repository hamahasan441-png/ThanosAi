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
    region = slice(ctx.holdout_start, len(ctx.bars) - ctx.horizon)
    mask = (idx >= region.start) & (idx < region.stop)
    vals = d[mask] * fwd[idx[mask]]
    vals = vals[np.isfinite(vals)]
    base = fwd[region]
    base = base[np.isfinite(base)]
    uses = None
    if ctx.store is not None:
        uses = ctx.store.touch_holdout(ctx.label, ctx.holdout_start, key, "confirm finding")
    if len(vals) < 10 or len(base) <= len(vals):
        return {"n": int(len(vals)), "status": "too_few_events", "uses": uses}
    edge = float(vals.mean() - d[mask].mean() * base.mean())
    p = stats.random_subset_p(fwd[idx[mask]], d[mask], base)
    one_sided = p / 2 if np.sign(edge) == sign else 1 - p / 2
    untouched = uses is None or uses <= HOLDOUT_BUDGET
    return {
        "n": int(len(vals)),
        "edge": edge,
        "p_one_sided": float(one_sided),
        "same_sign": bool(np.sign(edge) == sign),
        "uses": uses,
        "untouched": untouched,
        "status": "confirmed"
        if np.sign(edge) == sign and one_sided < ALPHA
        else ("reversed" if np.sign(edge) != sign else "not_significant"),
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
        results.append({"candidate": c, "v": v, "idx": idx_all, "d": d_all})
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
        holdout = None
        if validation.at_least(grade, "out_of_sample_validated"):
            holdout = _holdout_check(ctx, r["idx"], r["d"], fwd_full, sign, r["candidate"]["key"])
            if holdout["status"] == "reversed":
                grade = "rejected"
                reasons.append("the sealed final holdout reverses the sign")
            elif not holdout.get("untouched", True):
                reasons.append(
                    f"the holdout has been used by {holdout['uses']} configurations; "
                    "it no longer counts as untouched"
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
