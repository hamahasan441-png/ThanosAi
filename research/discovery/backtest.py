"""Candle-by-candle backtest simulator.

Prices are treated as BID candles (Dukascopy convention): a long buys at the
ask (bid + spread) and sells at the bid; a short sells at the bid and buys
back at the ask. Execution rules, all deliberately conservative:

* A signal at bar i's close is filled at the open of bar i + delay (delay >= 1).
* Stop and target are fixed at entry from ATR at the signal bar.
* If one bar touches both stop and target, the stop is assumed first.
* A gap through the stop fills at the open, not at the stop.
* Stops pay slippage; targets are limit orders and do not.
* One position at a time; a long and short signal on the same bar is skipped.

``Simulator.step`` advances exactly one candle, so the visual replay and the
final result come from the same code path.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from research.discovery import stats
from research.discovery.bars import Bars, dataset_label
from research.discovery.features import atr
from research.discovery.strategy import Context, fingerprint, signals, validate


@dataclass
class Costs:
    spread: float | None = None  # price units; None uses the data's spread column
    slippage: float = 0.0  # price units per stop or market fill
    commission_rate: float = 0.0  # fraction of notional per side
    entry_delay: int = 1  # bars after the signal bar

    def __post_init__(self) -> None:
        if self.entry_delay < 1:
            raise ValueError("entry_delay must be >= 1: a signal cannot fill on its own bar")
        if (
            self.slippage < 0
            or self.commission_rate < 0
            or (self.spread is not None and self.spread < 0)
        ):
            raise ValueError("costs cannot be negative")


@dataclass
class Trade:
    trade_id: str
    direction: int
    signal_index: int
    entry_index: int
    entry_time: int
    entry_price: float
    stop: float
    target: float
    size: float
    exit_index: int = -1
    exit_time: int = 0
    exit_price: float = 0.0
    exit_reason: str = ""
    pnl: float = 0.0
    r_multiple: float = 0.0
    commission: float = 0.0
    mae_r: float = 0.0
    mfe_r: float = 0.0
    bars_held: int = 0
    # WP3: spread paid on the round trip, in account currency (0 when unavailable).
    spread_cost: float = 0.0
    # Slippage paid on entry and on stop/time exits, in account currency.
    slippage_cost: float = 0.0


@dataclass
class BacktestResult:
    strategy_fingerprint: str
    dataset: str
    series: str
    instrument: str
    timeframe: str
    costs: dict[str, Any]
    initial_equity: float
    risk_per_trade: float
    trades: list[Trade]
    equity: np.ndarray
    metrics: dict[str, float]
    skipped_conflicts: int
    result_hash: str = ""
    start_index: int = 0
    notes: list[str] = field(default_factory=list)

    def to_dict(self, include_equity: bool = True) -> dict[str, Any]:
        out = {k: v for k, v in asdict(self).items() if k != "equity"}
        if include_equity:
            out["equity"] = [round(float(x), 6) for x in self.equity]
        return out


class Simulator:
    def __init__(
        self,
        bars: Bars,
        spec: dict[str, Any],
        *,
        costs: Costs | None = None,
        initial_equity: float = 10_000.0,
        risk_per_trade: float = 0.01,
        start: int = 0,
        stop: int | None = None,
        ctx: Context | None = None,
    ) -> None:
        validate(spec)
        if not 0 < risk_per_trade <= 0.05:
            raise ValueError("risk_per_trade must be in (0, 0.05]")
        self.bars = bars
        self.spec = spec
        self.costs = costs or Costs()
        self.initial_equity = initial_equity
        self.risk = risk_per_trade
        self.start = start
        self.end = len(bars) if stop is None else min(stop, len(bars))
        self.long_sig, self.short_sig = signals(spec, bars, ctx)
        self.atr = atr(bars)
        ex = spec["exit"]
        self.stop_atr = float(ex["stop_atr"])
        self.target_atr = float(ex["target_atr"])
        self.max_bars = int(ex["max_bars"])
        self.cash = initial_equity
        self.equity = np.full(self.end - start, np.nan)
        self.trades: list[Trade] = []
        self.position: Trade | None = None
        self.pending: tuple[int, int, int] | None = None  # (fill index, direction, signal index)
        self.skipped = 0
        self.i = start

    def _spread(self, i: int) -> float:
        if self.costs.spread is not None:
            return self.costs.spread
        if self.bars.spread is not None and np.isfinite(self.bars.spread[i]):
            return float(self.bars.spread[i])
        return 0.0

    def _open(self, i: int, direction: int, signal: int) -> None:
        a = self.atr[signal]
        if not np.isfinite(a) or a <= 0:
            return
        spread = self._spread(i)
        o = self.bars.open[i]
        entry = o + spread + self.costs.slippage if direction == 1 else o - self.costs.slippage
        stop = entry - direction * self.stop_atr * a
        target = entry + direction * self.target_atr * a
        if not abs(entry - stop) > 0:
            # An ATR too small to move the price (e.g. after flat weekend bars)
            # gives no stop distance and no defined size: no trade.
            return
        equity = self.cash
        size = equity * self.risk / abs(entry - stop)
        commission = abs(entry * size) * self.costs.commission_rate
        spread_cost = spread * size
        slippage_cost = self.costs.slippage * size
        self.cash -= commission
        self.position = Trade(
            trade_id=f"T{len(self.trades) + 1:05d}",
            direction=direction,
            signal_index=signal,
            entry_index=i,
            entry_time=int(self.bars.t[i]),
            entry_price=float(entry),
            stop=float(stop),
            target=float(target),
            size=float(size),
            commission=float(commission),
            spread_cost=float(spread_cost),
            slippage_cost=float(slippage_cost),
        )

    def _close(self, i: int, price: float, reason: str, *, slip: float = 0.0) -> None:
        tr = self.position
        assert tr is not None
        commission = abs(price * tr.size) * self.costs.commission_rate
        pnl = tr.direction * (price - tr.entry_price) * tr.size - commission - tr.commission
        self.cash += tr.direction * (price - tr.entry_price) * tr.size - commission
        risk_cash = abs(tr.entry_price - tr.stop) * tr.size
        tr.exit_index = i
        tr.exit_time = int(self.bars.t[i])
        tr.exit_price = float(price)
        tr.exit_reason = reason
        tr.commission += commission
        tr.slippage_cost += float(slip * tr.size)
        tr.pnl = float(pnl)
        tr.r_multiple = float(pnl / risk_cash) if risk_cash else 0.0
        tr.bars_held = i - tr.entry_index + 1
        self.trades.append(tr)
        self.position = None

    def _manage(self, i: int) -> None:
        tr = self.position
        assert tr is not None
        b = self.bars
        spread = self._spread(i)
        slip = self.costs.slippage
        d = tr.direction
        # Long exits trade at the bid; short exits trade at the ask.
        lo = b.low[i] + (spread if d == -1 else 0.0)
        hi = b.high[i] + (spread if d == -1 else 0.0)
        op = b.open[i] + (spread if d == -1 else 0.0)
        cl = b.close[i] + (spread if d == -1 else 0.0)
        risk = abs(tr.entry_price - tr.stop) or 1.0
        adverse = (tr.entry_price - lo) if d == 1 else (hi - tr.entry_price)
        favour = (hi - tr.entry_price) if d == 1 else (tr.entry_price - lo)
        tr.mae_r = max(tr.mae_r, adverse / risk)
        tr.mfe_r = max(tr.mfe_r, favour / risk)
        if i > tr.entry_index:
            gapped = op <= tr.stop if d == 1 else op >= tr.stop
            if gapped:
                self._close(i, op - d * slip, "stop_gap", slip=slip)
                return
        stop_hit = lo <= tr.stop if d == 1 else hi >= tr.stop
        target_hit = hi >= tr.target if d == 1 else lo <= tr.target
        if stop_hit:
            self._close(i, tr.stop - d * slip, "stop", slip=slip)
        elif target_hit:
            self._close(i, tr.target, "target")
        elif i - tr.entry_index + 1 >= self.max_bars:
            self._close(i, cl - d * slip, "time", slip=slip)

    def mark(self, i: int) -> float:
        tr = self.position
        if tr is None:
            return self.cash
        price = self.bars.close[i] + (self._spread(i) if tr.direction == -1 else 0.0)
        return self.cash + tr.direction * (price - tr.entry_price) * tr.size

    def step(self) -> bool:
        """Process one candle. Returns False when the data is exhausted."""
        i = self.i
        if i >= self.end:
            return False
        if self.pending and self.pending[0] == i:
            _, direction, signal = self.pending
            self.pending = None
            self._open(i, direction, signal)
        if self.position is not None:
            self._manage(i)
        if i == self.end - 1 and self.position is not None:
            tr = self.position
            self._close(
                i,
                self.bars.close[i] + (self._spread(i) if tr.direction == -1 else 0.0),
                "end_of_data",
            )
        self.equity[i - self.start] = self.mark(i)
        if self.position is None and self.pending is None and i + self.costs.entry_delay < self.end:
            lg, sh = bool(self.long_sig[i]), bool(self.short_sig[i])
            if lg and sh:
                self.skipped += 1
            elif lg or sh:
                self.pending = (i + self.costs.entry_delay, 1 if lg else -1, i)
        self.i += 1
        return True

    def snapshot(self) -> dict[str, Any]:
        i = self.i - 1
        return {
            "index": i,
            "time": int(self.bars.t[i]) if i >= 0 else None,
            "equity": float(self.equity[i - self.start])
            if i >= self.start
            else self.initial_equity,
            "open_trade": asdict(self.position) if self.position else None,
            "pending_entry": None
            if self.pending is None
            else {"fill_index": self.pending[0], "direction": self.pending[1]},
            "closed_trades": [t.trade_id for t in self.trades],
        }

    def run(self) -> BacktestResult:
        while self.step():
            pass
        return self.result()

    def result(self) -> BacktestResult:
        dataset = dataset_label(self.bars)
        res = BacktestResult(
            strategy_fingerprint=fingerprint(self.spec),
            dataset=dataset,
            series=self.bars.series,
            instrument=self.bars.instrument,
            timeframe=self.bars.timeframe,
            costs=asdict(self.costs),
            initial_equity=self.initial_equity,
            risk_per_trade=self.risk,
            trades=self.trades,
            equity=self.equity,
            metrics=metrics(self.trades, self.equity, self.initial_equity, self.bars.step),
            skipped_conflicts=self.skipped,
            start_index=self.start,
        )
        if self.bars.series == "synthetic":
            res.notes.append("synthetic series: not market evidence")
        if self.costs.spread is None and (
            self.bars.spread is None
            or not bool(np.isfinite(self.bars.spread[self.start : self.end]).any())
        ):
            res.notes.append(
                "spread: unavailable in the data column and no fixed spread was given; "
                "0.0 was assumed for the simulated fills (spread_source=unavailable)"
            )
        res.result_hash = result_hash(res)
        return res


def run_backtest(bars: Bars, spec: dict[str, Any], **kwargs: Any) -> BacktestResult:
    return Simulator(bars, spec, **kwargs).run()


def result_hash(res: BacktestResult) -> str:
    payload = {
        "f": res.strategy_fingerprint,
        "d": res.dataset,
        "c": res.costs,
        "t": [
            (
                t.trade_id,
                t.entry_index,
                round(t.entry_price, 8),
                t.exit_index,
                round(t.exit_price, 8),
                t.exit_reason,
            )
            for t in res.trades
        ],
        "e": [round(float(x), 6) for x in res.equity[:: max(1, len(res.equity) // 500)]],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:24]


def metrics(
    trades: list[Trade],
    equity: np.ndarray,
    initial: float,
    step_seconds: int,
    *,
    periods_per_year: float | None = None,
) -> dict[str, float]:
    eq = equity[np.isfinite(equity)]
    if len(eq) == 0:
        eq = np.array([initial])
    rets = np.diff(eq) / eq[:-1] if len(eq) > 1 else np.array([0.0])
    # 24x5 markets: about 260 trading days a year. Unchanged by default so
    # stored result hashes stay reproducible; a caller may pass the market's
    # own count (365 for crypto 24x7).
    per_year = (
        float(periods_per_year)
        if periods_per_year is not None
        else 260 * 86400 / step_seconds
    )
    r = np.array([t.r_multiple for t in trades])
    pnl = np.array([t.pnl for t in trades])
    wins = pnl[pnl > 0].sum()
    losses = -pnl[pnl < 0].sum()
    streak = longest = 0
    win_streak = longest_win = 0
    for p in pnl:
        streak = streak + 1 if p < 0 else 0
        longest = max(longest, streak)
        win_streak = win_streak + 1 if p > 0 else 0
        longest_win = max(longest_win, win_streak)
    var95, cvar95 = stats.var_cvar(rets, 0.95)
    total_commission = float(sum(t.commission for t in trades))
    spread_cost = float(sum(t.spread_cost for t in trades))
    slippage_cost = float(sum(t.slippage_cost for t in trades))
    net_pnl = float(pnl.sum()) if len(pnl) else 0.0
    curve = np.concatenate(([initial], eq))
    peak = np.maximum.accumulate(curve)
    under = peak > 0
    drawdown = np.zeros_like(curve)
    drawdown[under] = 1.0 - curve[under] / peak[under]
    below = curve < peak - 1e-12
    longest_dd = run = 0
    for flag in below:
        run = run + 1 if flag else 0
        longest_dd = max(longest_dd, run)
    wins_r = pnl[pnl > 0]
    losses_r = pnl[pnl < 0]
    # Annualised return uses the market's periods per year and is capped at a
    # finite exponent so very short samples do not overflow. Calmar is that
    # annualised return over the maximum drawdown (0 when there is no drawdown
    # and no positive annualised return).
    final_ratio = float(eq[-1] / initial) if initial > 0 else 0.0
    if final_ratio <= 0:
        annualized = -1.0
    elif len(eq) > 1:
        exponent = (per_year / len(eq)) * math.log(final_ratio)
        annualized = float(math.expm1(max(-700.0, min(50.0, exponent))))
    else:
        annualized = 0.0
    max_dd = stats.max_drawdown(curve)
    calmar = (
        float(annualized / max_dd)
        if max_dd > 1e-12
        else (float("inf") if annualized > 0 else 0.0)
    )
    return {
        "trades": float(len(trades)),
        "total_return": float(eq[-1] / initial - 1),
        "sharpe": stats.sharpe(rets, per_year),
        "sortino": stats.sortino(rets, per_year),
        "max_drawdown": max_dd,
        "profit_factor": float(wins / losses)
        if losses > 0
        else (float("inf") if wins > 0 else 0.0),
        "win_rate": float(np.mean(pnl > 0)) if len(pnl) else 0.0,
        "expectancy_r": float(r.mean()) if len(r) else 0.0,
        "avg_bars_held": float(np.mean([t.bars_held for t in trades])) if trades else 0.0,
        "max_consecutive_losses": float(longest),
        "var95_per_bar": var95,
        "cvar95_per_bar": cvar95,
        "exposure": float(sum(t.bars_held for t in trades) / max(1, len(eq))),
        # Additive metrics (existing keys above are unchanged).
        "gross_pnl": float(net_pnl + total_commission + spread_cost + slippage_cost),
        "net_pnl": net_pnl,
        "total_commission": total_commission,
        "spread_cost": spread_cost,
        "slippage_cost": slippage_cost,
        "avg_trade": float(pnl.mean()) if len(pnl) else 0.0,
        "avg_win": float(wins_r.mean()) if len(wins_r) else 0.0,
        "avg_loss": float(losses_r.mean()) if len(losses_r) else 0.0,
        "max_drawdown_duration_bars": float(longest_dd),
        "time_in_market": float(sum(t.bars_held for t in trades) / max(1, len(eq))),
        "max_consecutive_wins": float(longest_win),
        "annualized_return": annualized,
        "calmar": calmar,
    }
