"""Adversarial testing agent: tries to break a strategy before anyone trusts it.

Each attack re-runs the real backtester under a harder assumption. The report
lists every attack with the measured numbers and a pass/fail, plus the seed,
dataset and strategy fingerprint, and a hash of its content: running it again
with the same inputs reproduces the same hash.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from typing import Any

import numpy as np

from research.discovery import stats
from research.discovery.backtest import BacktestResult, Costs, run_backtest
from research.discovery.bars import Bars
from research.discovery.chart import regimes
from research.discovery.discovery import Split, chrono_split
from research.discovery.features import atr
from research.discovery.strategy import Context, StrategyError, fingerprint, validate


def _r(x: float) -> float:
    return (
        float(round(x, 6))
        if np.isfinite(x)
        else (999.0 if x > 0 else -999.0)
        if np.isinf(x)
        else 0.0
    )


def _numeric_paths(spec: dict[str, Any]) -> list[tuple[Any, ...]]:
    paths: list[tuple[Any, ...]] = []
    for side in ("long_when", "short_when"):
        for i, cond in enumerate(spec.get(side, [])):
            if isinstance(cond.get("value"), (int, float)):
                paths.append((side, i, "value"))
            if "threshold" in cond and isinstance(cond["threshold"], (int, float)):
                paths.append((side, i, "threshold"))
    paths += [("exit", "stop_atr"), ("exit", "target_atr"), ("exit", "max_bars")]
    return paths


def _get(spec: dict[str, Any], path: tuple[Any, ...]) -> Any:
    node: Any = spec
    for k in path:
        node = node[k]
    return node


def _set(spec: dict[str, Any], path: tuple[Any, ...], value: Any) -> dict[str, Any]:
    out = copy.deepcopy(spec)
    node: Any = out
    for k in path[:-1]:
        node = node[k]
    node[path[-1]] = value
    return out


def _with_bars(bars: Bars, **cols: np.ndarray) -> Bars:
    b = bars.slice(0, len(bars))
    for k, v in cols.items():
        setattr(b, k, v)
    b.meta = {**bars.meta, "perturbed": True}
    return b


def _run(
    bars: Bars, spec: dict[str, Any], costs: Costs, split: slice | None = None
) -> BacktestResult:
    if split is None:
        return run_backtest(bars, spec, costs=costs)
    return run_backtest(bars, spec, costs=costs, start=split.start, stop=split.stop)


def attack(
    bars: Bars,
    spec: dict[str, Any],
    *,
    costs: Costs | None = None,
    seed: int = 0,
    trials: int = 1,
    trial_sharpe_var: float = 0.0,
    split: Split | None = None,
    monte_carlo_runs: int = 1000,
) -> dict[str, Any]:
    """``trials`` is how many strategies were tried before this one; it feeds
    the deflated Sharpe ratio so a lucky pick from many tries is penalised."""
    validate(spec)
    costs = costs or Costs()
    split = split or chrono_split(len(bars))
    rng = np.random.default_rng(seed)
    base = run_backtest(bars, spec, costs=costs)
    tests: list[dict[str, Any]] = []

    def add(name: str, passed: bool, **numbers: Any) -> None:
        tests.append(
            {
                "test": name,
                "passed": bool(passed),
                **{k: (_r(v) if isinstance(v, float) else v) for k, v in numbers.items()},
            }
        )

    train = _run(bars, spec, costs, split.train)
    test = _run(bars, spec, costs, split.test)
    val = _run(bars, spec, costs, split.validation)
    tr_s, te_s = train.metrics["sharpe"], test.metrics["sharpe"]
    add(
        "out_of_sample",
        te_s > 0 and val.metrics["sharpe"] > 0 and test.metrics["trades"] >= 10,
        train_sharpe=tr_s,
        validation_sharpe=val.metrics["sharpe"],
        test_sharpe=te_s,
        test_trades=test.metrics["trades"],
    )
    degradation = (tr_s - te_s) / abs(tr_s) if tr_s else 0.0
    add(
        "overfitting_degradation",
        tr_s <= 0 or degradation < 0.5,
        train_sharpe=tr_s,
        test_sharpe=te_s,
        degradation=degradation,
    )

    eq = base.equity[np.isfinite(base.equity)]
    rets = np.diff(eq) / eq[:-1] if len(eq) > 1 else np.zeros(1)
    sk, ku = stats.skew_kurt(rets)
    sr = float(rets.mean() / rets.std(ddof=1)) if len(rets) > 2 and rets.std(ddof=1) > 0 else 0.0
    dsr = stats.deflated_sharpe(sr, len(rets), sk, ku, max(1, trials), trial_sharpe_var)
    add(
        "deflated_sharpe",
        dsr > 0.95,
        deflated_sharpe_probability=dsr,
        trials=trials,
        per_bar_sharpe=sr,
    )

    # Parameter instability: +/-10% and +/-20% on every numeric parameter.
    stable, total, spread_s = 0, 0, []
    for path in _numeric_paths(spec):
        v = _get(spec, path)
        for f in (0.8, 0.9, 1.1, 1.2):
            nv = int(max(1, round(v * f))) if path[-1] == "max_bars" else round(float(v) * f, 6)
            try:
                variant = validate(_set(spec, path, nv))
            except StrategyError:
                continue
            res = run_backtest(bars, variant, costs=costs)
            total += 1
            spread_s.append(res.metrics["sharpe"])
            if (
                np.sign(res.metrics["total_return"]) == np.sign(base.metrics["total_return"])
                and res.metrics["total_return"] > 0
            ):
                stable += 1
    frac = stable / total if total else 0.0
    add(
        "parameter_stability",
        frac >= 0.7,
        variants=total,
        profitable_fraction=frac,
        sharpe_std=float(np.std(spread_s)) if spread_s else 0.0,
    )

    reg = regimes(bars)
    per_regime = {}
    for label, name in ((1, "trend_up"), (-1, "trend_down"), (0, "range")):
        trades = [t for t in base.trades if reg["trend"][t.signal_index] == label]
        if trades:
            per_regime[name] = {
                "trades": len(trades),
                "expectancy_r": _r(float(np.mean([t.r_multiple for t in trades]))),
            }
    losing = [k for k, v in per_regime.items() if v["trades"] >= 10 and v["expectancy_r"] < 0]
    add("regime_robustness", len(losing) <= 1, per_regime=per_regime, losing_regimes=losing)

    med_spread = float(np.median(bars.spread)) if bars.spread is not None else (costs.spread or 0.0)
    a = atr(bars)
    unit = float(np.nanmedian(a)) if np.isfinite(a).any() else 0.0
    for mult in (2.0, 3.0):
        res = run_backtest(
            bars, spec, costs=replace(costs, spread=max(med_spread, unit * 0.02) * mult)
        )
        add(
            f"spread_x{int(mult)}",
            res.metrics["total_return"] > 0,
            total_return=res.metrics["total_return"],
            sharpe=res.metrics["sharpe"],
        )
    res = run_backtest(bars, spec, costs=replace(costs, slippage=costs.slippage + 0.05 * unit))
    add(
        "slippage_0.05atr",
        res.metrics["total_return"] > 0,
        total_return=res.metrics["total_return"],
    )
    for delay in (2, 3):
        res = run_backtest(bars, spec, costs=replace(costs, entry_delay=delay))
        add(
            f"execution_delay_{delay}",
            res.metrics["total_return"] > 0,
            total_return=res.metrics["total_return"],
        )

    # Liquidity: a random 30% of signals cannot be filled.
    sig_ok = rng.random(len(bars)) > 0.3
    ctx = Context(bars)
    from research.discovery.backtest import Simulator

    sim = Simulator(bars, spec, costs=costs, ctx=ctx)
    sim.long_sig = sim.long_sig & sig_ok
    sim.short_sig = sim.short_sig & sig_ok
    liq = sim.run()
    add(
        "liquidity_missed_fills_30pct",
        liq.metrics["total_return"] > 0,
        total_return=liq.metrics["total_return"],
        trades=liq.metrics["trades"],
    )

    # Volatility shock: triple the bar-to-bar moves in the last third.
    shock = len(bars) * 2 // 3
    lr = np.diff(np.log(bars.close), prepend=np.log(bars.close[0]))
    lr[shock:] *= 3.0
    new_close = bars.close[0] * np.exp(np.cumsum(lr) - lr[0])
    scale = new_close / bars.close
    shocked = _with_bars(
        bars, open=bars.open * scale, high=bars.high * scale, low=bars.low * scale, close=new_close
    )
    res = run_backtest(shocked, spec, costs=costs)
    add(
        "volatility_shock_x3",
        res.metrics["max_drawdown"] < 0.3,
        max_drawdown=res.metrics["max_drawdown"],
        total_return=res.metrics["total_return"],
    )

    # Data corruption: 1% of closes nudged by 0.5 ATR. A robust rule should not flip.
    noisy = bars.close.copy()
    pick = rng.choice(len(bars), size=max(1, len(bars) // 100), replace=False)
    noisy[pick] += rng.choice([-1, 1], size=len(pick)) * 0.5 * np.nan_to_num(a[pick], nan=unit)
    corrupted = _with_bars(
        bars, close=noisy, high=np.maximum(bars.high, noisy), low=np.minimum(bars.low, noisy)
    )
    res = run_backtest(corrupted, spec, costs=costs)
    add(
        "data_corruption_1pct",
        np.sign(res.metrics["total_return"]) == np.sign(base.metrics["total_return"]),
        total_return=res.metrics["total_return"],
        base_total_return=base.metrics["total_return"],
    )

    # Walk-forward: fixed rule scored on consecutive windows.
    windows = 5
    size = len(bars) // windows
    wf = []
    for w in range(windows):
        r = run_backtest(bars, spec, costs=costs, start=w * size, stop=(w + 1) * size)
        wf.append(
            {
                "window": w,
                "trades": r.metrics["trades"],
                "total_return": _r(r.metrics["total_return"]),
            }
        )
    positive = sum(1 for w in wf if w["total_return"] > 0)
    add("walk_forward", positive >= 3, windows=wf, positive_windows=positive)

    # Monte Carlo: reshuffle trade order to get a drawdown and losing-streak distribution.
    r_mult = np.array([t.r_multiple for t in base.trades])
    if len(r_mult) >= 5:
        dds, streaks = [], []
        for _ in range(monte_carlo_runs):
            seq = rng.permutation(r_mult)
            eq_mc = np.cumprod(1 + seq * base.risk_per_trade)
            dds.append(stats.max_drawdown(np.concatenate(([1.0], eq_mc))))
            run_ = best = 0
            for x in seq:
                run_ = run_ + 1 if x < 0 else 0
                best = max(best, run_)
            streaks.append(best)
        p95_dd = float(np.quantile(dds, 0.95))
        add(
            "monte_carlo_drawdown",
            p95_dd < 0.25,
            p95_max_drawdown=p95_dd,
            median_max_drawdown=float(np.median(dds)),
            p95_losing_streak=float(np.quantile(streaks, 0.95)),
            runs=monte_carlo_runs,
        )
    else:
        add("monte_carlo_drawdown", False, reason="fewer than 5 trades")
    add(
        "consecutive_losses",
        base.metrics["max_consecutive_losses"] <= 10,
        max_consecutive_losses=base.metrics["max_consecutive_losses"],
    )
    add(
        "drawdown_limit",
        base.metrics["max_drawdown"] < 0.2,
        max_drawdown=base.metrics["max_drawdown"],
    )

    # Sensitivity: change in total return per 10% change of each parameter.
    sens = {}
    for path in _numeric_paths(spec):
        v = _get(spec, path)
        nv = int(max(1, round(v * 1.1))) if path[-1] == "max_bars" else round(float(v) * 1.1, 6)
        try:
            res = run_backtest(bars, validate(_set(spec, path, nv)), costs=costs)
        except StrategyError:
            continue
        sens[".".join(str(p) for p in path)] = _r(
            res.metrics["total_return"] - base.metrics["total_return"]
        )
    worst = max((abs(v) for v in sens.values()), default=0.0)
    add(
        "sensitivity",
        worst < max(0.05, abs(base.metrics["total_return"])),
        per_parameter=sens,
        worst_abs_change=worst,
    )

    failed = [t["test"] for t in tests if not t["passed"]]
    report = {
        "strategy_fingerprint": fingerprint(spec),
        "dataset": base.dataset,
        "series": bars.series,
        "seed": seed,
        "costs": {k: v for k, v in costs.__dict__.items()},
        "base_metrics": {k: _r(v) for k, v in base.metrics.items()},
        "base_result_hash": base.result_hash,
        "tests": tests,
        "failed": failed,
        "verdict": "survived" if not failed else "broken",
    }
    report["report_hash"] = hashlib.sha256(
        json.dumps(report, sort_keys=True, default=str).encode()
    ).hexdigest()[:24]
    return report
