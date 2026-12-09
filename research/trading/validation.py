"""Strategy eligibility evidence (Phase 13 sections 2 and 3).

Every number comes from the Phase 08 backtester on stored bars. Trades are
labelled by their information interval [signal bar, exit bar]; that
interval, not the entry bar alone, decides purging.

* **Purged CV** (k folds over the research region). Training trades are
  those whose whole interval lies at least ``embargo`` bars away from the
  test fold on both sides; test trades lie wholly inside the fold. When
  the package declares a tuning grid, the parameters are chosen on the
  training trades of each fold, so the selection procedure is what is
  validated.
* **Embargoed walk-forward**, expanding and rolling. Parameters are chosen
  on the past window (purged at its end), an embargo follows, and the next
  window is scored. A pass needs several positive windows, no single
  window carrying more than half of the profit, and no losing volatility
  regime.
* **Untouched final holdout**: the bars of the validation dataset that are
  newer than every dataset the strategy was discovered on. It is reserved
  before any tuning and read once per strategy, after every other choice
  is fixed. A strategy that failed it can never be re-tested there, in any
  version; once more strategies than the budget have read it, it is
  compromised for good and a new reserved dataset is needed.

The embargo is ``max(20, max holding bars + entry delay)``: a label lives
from the signal to the exit, which is at most that long.
"""

from __future__ import annotations

import copy
import itertools
import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from research.amqi_x import rigor
from research.discovery import stats
from research.discovery.adversarial import attack
from research.discovery.backtest import BacktestResult, Costs, run_backtest
from research.discovery.bars import Bars, dataset_label
from research.trading import VERSION, capabilities
from research.trading.contracts import SymbolSpec

LADDER = (
    "research_candidate",
    "reproduced",
    "purged_cv_validated",
    "embargoed_walk_forward_validated",
    "untouched_holdout_validated",
    "adversarial_validated",
    "cost_robust_validated",
    "paper_eligible",
    "paper_testing",
    "paper_validated",
    "human_review_required",
)
REJECTED = "rejected"
ALPHA = 0.05
CV_FOLDS = 5
WF_SEGMENTS = 6
MIN_FOLD_TRADES = 5
MIN_RESEARCH_TRADES = 30
DEFAULT_MIN_HOLDOUT_TRADES = 20
HOLDOUT_MIN_BARS = 300
HOLDOUT_BUDGET = 5
MAX_WINDOW_SHARE = 0.5
POSITIVE_SHARE = 0.6


def _r(x: Any) -> Any:
    if isinstance(x, float):
        return round(x, 6) if math.isfinite(x) else None
    return x


def one_sided_t(r: np.ndarray) -> float:
    """p for mean(r) > 0 (one-sided t)."""
    r = r[np.isfinite(r)]
    if len(r) < 3 or r.std(ddof=1) == 0:
        return 1.0
    t, _ = stats.one_sample_t(r)
    p2 = stats.t_sf_two_sided(t, len(r) - 1)
    return float(p2 / 2 if t > 0 else 1 - p2 / 2)


def combos(rule: dict[str, Any], tuning: dict[str, list[float]] | None) -> list[dict[str, Any]]:
    if not tuning:
        return [{"params": {}, "rule": rule}]
    keys = sorted(tuning)
    out = []
    for vals in itertools.product(*(tuning[k] for k in keys)):
        r = copy.deepcopy(rule)
        params = {}
        for k, v in zip(keys, vals, strict=True):
            field_ = k.split(".", 1)[1]
            r["exit"][field_] = int(v) if field_ == "max_bars" else float(v)
            params[k] = r["exit"][field_]
        out.append({"params": params, "rule": r})
    return out


def costs_for(
    package: dict[str, Any], bars: Bars, spec: SymbolSpec, scale: float = 1.0
) -> tuple[Costs | None, str | None]:
    """Phase 08 costs from the package's declared assumptions."""
    c = package["costs"]
    point = spec.point or spec.tick_size
    if point is None:
        return None, "symbol spec has no point or tick size"
    slip = float(c["slippage_points"]) * point * scale
    if c["spread"] == "observed":
        if bars.spread is None or not np.isfinite(bars.spread).all():
            return None, "the package needs observed spreads and the data has none"
        spread = None
        if scale != 1.0:
            # Scaling an observed column: the extra spread is charged as slippage.
            slip += (scale - 1.0) * float(np.median(bars.spread))
    else:
        spread = float(c["spread"]) * scale
    commission_rate = 0.0
    if float(c["commission_per_lot"]) > 0:
        if spec.contract_size is None:
            return None, "commission per lot needs the symbol's contract size"
        notional = float(np.median(bars.close)) * spec.contract_size
        commission_rate = float(c["commission_per_lot"]) * scale / notional
    step_ms = bars.step * 1000
    delay = 1 + int(int(c["latency_ms"]) // step_ms)
    return Costs(
        spread=spread, slippage=slip, commission_rate=commission_rate, entry_delay=delay
    ), None


def horizon(rule: dict[str, Any], costs: Costs) -> int:
    return int(rule["exit"]["max_bars"]) + costs.entry_delay


def _trade_r(res: BacktestResult) -> list[tuple[int, int, float]]:
    return [(t.signal_index, t.exit_index, t.r_multiple) for t in res.trades]


def _mean(xs: list[float]) -> float | None:
    return float(np.mean(xs)) if xs else None


def _choose(runs: list[list[tuple[int, int, float]]], keep: Any) -> int:
    """Index of the combination with the best mean R on the kept trades."""
    best, best_i = -math.inf, 0
    for i, tr in enumerate(runs):
        rs = [r for s, e, r in tr if keep(s, e)]
        if len(rs) < MIN_FOLD_TRADES:
            continue
        m = float(np.mean(rs))
        if m > best:
            best, best_i = m, i
    return best_i


def purged_cv(
    runs: list[list[tuple[int, int, float]]], n: int, embargo: int, k: int = CV_FOLDS
) -> dict[str, Any]:
    edges = np.linspace(0, n, k + 1).astype(int)
    folds, pooled = [], []
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        a, b = int(a), int(b)

        def train(s: int, e: int, a: int = a, b: int = b) -> bool:
            return e < a - embargo or s >= b + embargo

        i = _choose(runs, train)
        rs = [r for s, e, r in runs[i] if s >= a and e < b]
        purged = sum(1 for s, e, _ in runs[i] if s < b and e >= a and not (s >= a and e < b))
        pooled += rs
        folds.append(
            {
                "fold": [a, b],
                "chosen": i,
                "train_trades": sum(1 for s, e, _ in runs[i] if train(s, e)),
                "test_trades": len(rs),
                "purged_trades": purged,
                "mean_r": _r(_mean(rs)),
                "sum_r": _r(float(np.sum(rs)) if rs else 0.0),
            }
        )
    usable = [f for f in folds if f["test_trades"] >= MIN_FOLD_TRADES]
    pos = [f for f in usable if (f["mean_r"] or 0) > 0]
    p = one_sided_t(np.array(pooled))
    share = len(pos) / len(usable) if usable else 0.0
    passed = len(usable) >= 3 and share >= POSITIVE_SHARE and (_mean(pooled) or 0) > 0 and p < ALPHA
    return {
        "method": "purged k-fold over trade information intervals",
        "folds": folds,
        "embargo": embargo,
        "usable_folds": len(usable),
        "positive_share": _r(share),
        "pooled_trades": len(pooled),
        "pooled_mean_r": _r(_mean(pooled)),
        "p_one_sided": _r(p),
        "passed": bool(passed),
    }


def walk_forward(
    runs: list[list[tuple[int, int, float]]],
    n: int,
    embargo: int,
    mode: str,
    vol_regime: np.ndarray,
    segments: int = WF_SEGMENTS,
) -> dict[str, Any]:
    edges = np.linspace(0, n, segments + 1).astype(int)
    wins, pooled = [], []
    by_regime: dict[str, list[float]] = {}
    for w in range(1, segments):
        tr_a = 0 if mode == "expanding" else int(edges[w - 1])
        tr_b, te_a, te_b = int(edges[w]), int(edges[w]) + embargo, int(edges[w + 1])
        if te_a >= te_b:
            continue

        def train(s: int, e: int, tr_a: int = tr_a, tr_b: int = tr_b) -> bool:
            return s >= tr_a and e < tr_b

        i = _choose(runs, train)
        rs = [r for s, e, r in runs[i] if s >= te_a and e < te_b]
        reg = "high_vol" if float(np.nanmean(vol_regime[te_a:te_b])) > 0.5 else "low_vol"
        by_regime.setdefault(reg, []).extend(rs)
        pooled += rs
        wins.append(
            {
                "train": [tr_a, tr_b],
                "test": [te_a, te_b],
                "chosen": i,
                "trades": len(rs),
                "sum_r": _r(float(np.sum(rs)) if rs else 0.0),
                "mean_r": _r(_mean(rs)),
                "regime": reg,
            }
        )
    usable = [x for x in wins if x["trades"] >= MIN_FOLD_TRADES]
    pos_sum = sum(x["sum_r"] for x in usable if x["sum_r"] > 0)
    top = max((x["sum_r"] for x in usable), default=0.0)
    top_share = top / pos_sum if pos_sum > 0 else 1.0
    share = sum(1 for x in usable if x["sum_r"] > 0) / len(usable) if usable else 0.0
    regimes = {k: {"trades": len(v), "mean_r": _r(_mean(v))} for k, v in by_regime.items()}
    losing_regime = [k for k, v in regimes.items() if v["trades"] >= 10 and (v["mean_r"] or 0) <= 0]
    means = [x["mean_r"] for x in usable if x["mean_r"] is not None]
    p = one_sided_t(np.array(pooled))
    passed = (
        len(usable) >= 3
        and share >= POSITIVE_SHARE
        and top_share <= MAX_WINDOW_SHARE
        and not losing_regime
        and (_mean(pooled) or 0) > 0
        and p < ALPHA
    )
    return {
        "mode": mode,
        "embargo": embargo,
        "windows": wins,
        "usable_windows": len(usable),
        "positive_share": _r(share),
        "largest_window_share_of_profit": _r(top_share),
        "regimes": regimes,
        "losing_regimes": losing_regime,
        "stability_std_mean_r": _r(float(np.std(means)) if len(means) > 1 else None),
        "pooled_mean_r": _r(_mean(pooled)),
        "p_one_sided": _r(p),
        "passed": bool(passed),
    }


@dataclass
class DatasetInput:
    bars: Bars
    spec: SymbolSpec
    reservation: dict[str, Any] | None  # trading holdout reservation for these bars
    declared_types: list[str] | None = None


def assess_dataset(
    package: dict[str, Any],
    d: DatasetInput,
    *,
    strategy_id: str,
    trials: int,
    seed: int,
    read_holdout: Any,
) -> dict[str, Any]:
    """All gates on one dataset, in ladder order, stopping at the first
    failure. ``read_holdout(reservation, purpose) -> str | None`` records
    the access and returns a refusal reason, or None if reading is allowed."""
    bars = d.bars
    rule = package["rule"]
    out: dict[str, Any] = {"dataset": dataset_label(bars), "dataset_hash": bars.content_hash()}
    gates: list[dict[str, Any]] = []
    out["gates"] = gates

    def gate(state: str, passed: bool, **ev: Any) -> bool:
        gates.append({"state": state, "passed": bool(passed), **ev})
        return passed

    pre = []
    if bars.series != "historical":
        pre.append(f"series is {bars.series}; only historical market data can qualify")
    if bars.instrument not in package["instruments"]:
        pre.append(f"instrument {bars.instrument} is not in the package restrictions")
    if bars.timeframe not in package["timeframes"]:
        pre.append(f"timeframe {bars.timeframe} is not in the package restrictions")
    caps = capabilities.of_bars(bars, d.declared_types)
    pre += capabilities.check(package["required_capabilities"], caps["capabilities"])
    out["capabilities"] = caps
    res = d.reservation
    if res is None:
        pre.append("no independent holdout: the dataset has no bars newer than the discovery data")
    costs, why = costs_for(package, bars, d.spec)
    if why:
        pre.append(why)
    if pre:
        out["verdict"] = "data_rejected"
        out["reasons"] = pre
        return out
    assert costs is not None and res is not None
    R = int(res["start_index"])
    research = bars.slice(0, R)
    emb = max(20, horizon(rule, costs))
    out["embargo"] = emb
    out["research_bars"] = R
    out["holdout"] = {"reservation": res["id"], "bars": [R, int(res["end_index"])]}
    cands = combos(rule, package.get("tuning"))
    runs_res = [run_backtest(research, c["rule"], costs=costs) for c in cands]
    runs = [_trade_r(x) for x in runs_res]
    out["combinations"] = [c["params"] for c in cands]

    # reproduced: the recorded configuration gives the same result again.
    again = run_backtest(research, cands[0]["rule"], costs=costs)
    total_trades = int(runs_res[0].metrics["trades"])
    if not gate(
        "reproduced",
        again.result_hash == runs_res[0].result_hash and total_trades >= MIN_RESEARCH_TRADES,
        result_hash=runs_res[0].result_hash,
        rerun_hash=again.result_hash,
        research_trades=total_trades,
        minimum_trades=MIN_RESEARCH_TRADES,
    ):
        return out | {"verdict": "failed"}

    cv = purged_cv(runs, R, emb)
    if not gate("purged_cv_validated", cv["passed"], report=cv):
        return out | {"verdict": "failed"}

    from research.discovery.features import atr

    a = atr(research)
    med = float(np.nanmedian(a))
    vol_regime = (a > med).astype(float)
    wf_e = walk_forward(runs, R, emb, "expanding", vol_regime)
    wf_r = walk_forward(runs, R, emb, "rolling", vol_regime)
    if not gate(
        "embargoed_walk_forward_validated",
        wf_e["passed"] and wf_r["passed"],
        expanding=wf_e,
        rolling=wf_r,
    ):
        return out | {"verdict": "failed"}

    # The final choice is fixed on the research region before the holdout is read.
    final_i = _choose(runs, lambda s, e: True)
    final_rule = cands[final_i]["rule"]
    out["final_params"] = cands[final_i]["params"]
    refusal = read_holdout(res, "final evaluation")
    if refusal:
        gate("untouched_holdout_validated", False, refused=refusal)
        return out | {"verdict": "holdout_refused"}
    full = run_backtest(bars, final_rule, costs=costs)
    hr = np.array([t.r_multiple for t in full.trades if t.signal_index >= R])
    fc = package["failure_conditions"]
    min_trades = int(fc.get("min_trades", DEFAULT_MIN_HOLDOUT_TRADES))
    hp = one_sided_t(hr)
    eq = np.cumprod(1 + hr * float(full.risk_per_trade)) if len(hr) else np.array([1.0])
    hdd = stats.max_drawdown(np.concatenate(([1.0], eq)))
    hold = {
        "trades": int(len(hr)),
        "mean_r": _r(float(hr.mean()) if len(hr) else None),
        "p_one_sided": _r(hp),
        "max_drawdown_r_compounded": _r(hdd),
        "minimum_trades": min_trades,
    }
    hold_ok = (
        len(hr) >= min_trades
        and hr.mean() > 0
        and hp < ALPHA
        and hdd < float(fc.get("max_drawdown", 1.0))
    )
    out["holdout"]["result"] = hold
    out["holdout"]["passed"] = bool(hold_ok)
    if not gate("untouched_holdout_validated", hold_ok, report=hold):
        return out | {"verdict": "holdout_failed"}

    adv = attack(research, final_rule, costs=costs, seed=seed, trials=trials, monte_carlo_runs=500)
    if not gate(
        "adversarial_validated",
        adv["verdict"] == "survived",
        failed=adv["failed"],
        report_hash=adv["report_hash"],
        tests=[{"test": t["test"], "passed": t["passed"]} for t in adv["tests"]],
    ):
        return out | {"verdict": "failed"}

    cost_rows = []
    for k in (1.5, 2.0, 3.0):
        ck, _ = costs_for(package, research, d.spec, k)
        assert ck is not None
        rk = run_backtest(research, final_rule, costs=ck)
        cost_rows.append(
            {
                "scale": k,
                "expectancy_r": _r(rk.metrics["expectancy_r"]),
                "total_return": _r(rk.metrics["total_return"]),
                "trades": int(rk.metrics["trades"]),
            }
        )
    at2 = next(c for c in cost_rows if c["scale"] == 2.0)
    if not gate(
        "cost_robust_validated",
        (at2["expectancy_r"] or 0) > 0 and (at2["total_return"] or 0) > 0,
        rule="positive expectancy and return at twice the declared costs",
        scales=cost_rows,
    ):
        return out | {"verdict": "failed"}

    base = runs_res[final_i]
    eqs = base.equity[np.isfinite(base.equity)]
    rets = np.diff(eqs) / eqs[:-1] if len(eqs) > 2 else np.zeros(1)
    sharpes = [
        float(np.mean(np.diff(e) / e[:-1]) / np.std(np.diff(e) / e[:-1], ddof=1))
        for e in (x.equity[np.isfinite(x.equity)] for x in runs_res)
        if len(e) > 3 and np.std(np.diff(e) / e[:-1], ddof=1) > 0
    ]
    sr_var = float(np.var(sharpes, ddof=1)) if len(sharpes) > 1 else 0.0
    sk, ku = stats.skew_kurt(rets)
    sr = float(rets.mean() / rets.std(ddof=1)) if rets.std(ddof=1) > 0 else 0.0
    out["statistics"] = {
        "deflated_sharpe_probability": _r(
            stats.deflated_sharpe(sr, len(rets), sk, ku, max(1, trials), sr_var)
        ),
        "trials": trials,
        "corrected": {
            k: [_r(x) for x in v]
            for k, v in {
                "benjamini_hochberg": stats.benjamini_hochberg(
                    [cv["p_one_sided"], wf_e["p_one_sided"], wf_r["p_one_sided"], hp]
                ),
                "holm": stats.holm(
                    [cv["p_one_sided"], wf_e["p_one_sided"], wf_r["p_one_sided"], hp]
                ),
            }.items()
        },
        "p_order": ["purged_cv", "walk_forward_expanding", "walk_forward_rolling", "holdout"],
    }
    if len(cands) > 1:
        lens = min(len(x.equity) for x in runs_res)
        mat = np.column_stack(
            [np.nan_to_num(np.diff(x.equity[:lens]) / x.equity[: lens - 1]) for x in runs_res]
        )
        out["statistics"]["pbo"] = rigor.pbo(mat)
    holm_ok = all((1.0 if x is None else x) < ALPHA for x in out["statistics"]["corrected"]["holm"])
    dsr = out["statistics"]["deflated_sharpe_probability"] or 0.0
    if not gate(
        "paper_eligible",
        holm_ok and dsr > 0.95,
        rule="Holm-corrected p < 0.05 for CV, both walk-forwards and the holdout; DSR > 0.95",
        holm=out["statistics"]["corrected"]["holm"],
        deflated_sharpe_probability=dsr,
    ):
        return out | {"verdict": "failed"}
    return out | {"verdict": "passed"}


def summarise(per_dataset: list[dict[str, Any]]) -> dict[str, Any]:
    """The highest state every dataset reached (a strategy is only as
    eligible as its weakest instrument/timeframe)."""
    reached = []
    for d in per_dataset:
        ok = [g["state"] for g in d.get("gates", []) if g["passed"]]
        idx = max((LADDER.index(s) for s in ok), default=0)
        reached.append(idx)
    final = LADDER[min(reached)] if reached else "research_candidate"
    failed = [
        {"dataset": d["dataset"], "state": g["state"], "verdict": d.get("verdict")}
        for d in per_dataset
        for g in d.get("gates", [])
        if not g["passed"]
    ] + [
        {
            "dataset": d["dataset"],
            "state": "data",
            "verdict": d["verdict"],
            "reasons": d.get("reasons"),
        }
        for d in per_dataset
        if d.get("verdict") == "data_rejected"
    ]
    return {"state": final, "failed": failed, "version": VERSION}
