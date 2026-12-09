"""Paper trading engine (Phase 13 section 6).

Separate from the Phase 08 backtester: it consumes bars one at a time in
time order, keeps its own virtual account, and sends every order through
the risk engine and the trade lifecycle before the execution simulator.
It never creates a broker order; there is no code path that could.

Determinism: for a fixed feed, package, risk profile, symbol spec and
seed, the same bars give the same trades. Simulated rejections draw from
``default_rng([seed, bar index])``, so splitting the run into different
batches does not change the result.

Signals are evaluated with the Phase 08 rule engine on the bars up to the
last bar of the current batch only; the engine never receives later bars.
A signal at a bar's close fills at a later open through the simulator.

Recovery: every transition is an idempotent, append-only trade event, and
the account state is saved after each bar that produced one. After a
crash the next step starts again from the last saved state and replays
the same bars; because the run is deterministic it reaches the same
transitions, and those already recorded are skipped.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable
from typing import Any

import numpy as np

from research.discovery.bars import Bars
from research.discovery.features import atr as atr_fn
from research.discovery.strategy import signals
from research.trading import risk, simulator
from research.trading.contracts import SymbolSpec
from research.trading.store import TradingError, TradingStore, sha

MAX_BATCH = 5_000
DAILY_KEEP = 400


def initial_state(balance: float, start_index: int) -> dict[str, Any]:
    return {
        "cursor": int(start_index),
        "balance": balance,
        "equity": balance,
        "initial_balance": balance,
        "peak_equity": balance,
        "max_drawdown": 0.0,
        "day": None,
        "day_start_equity": balance,
        "week": None,
        "week_start_equity": balance,
        "consecutive_losses": 0,
        "execution_failures": 0,
        "open": [],
        "pending": [],
        "closed": 0,
        "risk_rejections": 0,
        "halted_reason": None,
        "daily": {},
        "last_bar_time": None,
        "first_bar_time": None,
    }


class PaperEngine:
    def __init__(self, store: TradingStore, load_feed: Callable[[dict[str, Any]], Bars]) -> None:
        self.store = store
        self.load_feed = load_feed

    # ------------------------------------------------------------ events
    def _event(
        self, acct: str, trade_id: str, state: str, payload: dict[str, Any], hist: dict
    ) -> None:
        done = hist.setdefault(trade_id, [h["state"] for h in self.store.trade_history(trade_id)])
        if state in done:
            return  # already recorded before a restart
        self.store.trade_event(acct, trade_id, state, payload)
        done.append(state)

    # -------------------------------------------------------------- step
    def step(self, account_id: str, max_bars: int = MAX_BATCH) -> dict[str, Any]:
        """Advance one batch. Safe to call again after a crash."""
        a = self.store.account(account_id)
        if a is None:
            raise TradingError(f"unknown paper account {account_id}")
        if a["status"] != "running" and not a["stop_requested"]:
            return a
        pkg = self.store.package(a["package_version"])
        prof = self.store.risk_profile(a["risk_profile"])
        if pkg is None or prof is None:
            raise TradingError("package or risk profile missing")
        body = pkg["body"]
        spec = SymbolSpec.from_dict(a["symbol_spec"])
        asm = simulator.ExecutionAssumptions.from_package(body["costs"])
        bars_all = self.load_feed(a["feed"])
        st = a["state"]
        hist: dict[str, list[str]] = {}
        start = int(st["cursor"])
        if a["stop_requested"]:
            last = min(start, len(bars_all)) - 1
            if last >= 0:
                self._flatten(account_id, st, bars_all, last, spec, asm, hist, "stopped")
            self.store.journal("paper.stopped", account_id, {"cursor": start}, "paper_engine")
            return self.store.update_account(
                account_id, state=st, status="stopped", stop_requested=False
            )
        if a["pause_requested"]:
            self.store.journal("paper.paused", account_id, {"cursor": start}, "paper_engine")
            return self.store.update_account(account_id, status="paused", pause_requested=False)
        stop = min(len(bars_all), start + max(1, min(max_bars, MAX_BATCH)))
        if start < stop:
            bars = bars_all.slice(0, stop)  # nothing later than this batch is visible
            long_sig, short_sig = signals(body["rule"], bars)
            bad = _not_causal(body["rule"], bars, long_sig, short_sig, start)
            if bad is not None:
                st["halted_reason"] = f"rule signals changed when later bars arrived (bar {bad})"
                self.store.journal(
                    "paper.halted", account_id, {"reason": st["halted_reason"]}, "paper_engine"
                )
                return self.store.update_account(account_id, state=st, status="halted")
            atr = atr_fn(bars)
            for i in range(start, stop):
                changed = self._bar(
                    a, st, body, pkg, prof["limits"], spec, asm, bars, i,
                    long_sig, short_sig, atr, body.get("sessions"), hist,
                )  # fmt: skip
                st["cursor"] = i + 1
                st["last_bar_time"] = int(bars.t[i])
                if changed:
                    self.store.update_account(account_id, state=st)
                if st["halted_reason"]:
                    break
                if i % 250 == 0:
                    cur = self.store.account(account_id)
                    if cur and (cur["pause_requested"] or cur["stop_requested"]):
                        break
        status = "running"
        if st["halted_reason"]:
            status = "halted"
        elif st["cursor"] >= len(bars_all) and a["feed"].get("type") == "dataset":
            last = len(bars_all) - 1
            if last >= 0:
                self._flatten(account_id, st, bars_all, last, spec, asm, hist, "end_of_data")
            status = "completed"
            self.store.journal(
                "paper.completed", account_id, {"cursor": st["cursor"]}, "paper_engine"
            )
        return self.store.update_account(account_id, state=st, status=status)

    # ------------------------------------------------------------- close
    def _close(
        self,
        acct: str,
        st: dict[str, Any],
        pos: dict[str, Any],
        price: float,
        reason: str,
        bars: Bars,
        i: int,
        spec: SymbolSpec,
        asm: simulator.ExecutionAssumptions,
        hist: dict[str, list[str]],
    ) -> None:
        t = int(bars.t[i])
        tid = pos["trade_id"]
        self._event(acct, tid, "exit_requested", {"reason": reason, "index": i}, hist)
        exit_comm = pos["volume"] * asm.commission_per_lot
        gross = simulator.pnl(pos["direction"], pos["entry_price"], price, pos["volume"], spec)
        days = max(0.0, (t - pos["entry_time"]) / 86400)
        swap = (asm.swap_per_lot_day or 0.0) * pos["volume"] * math.floor(days)
        net = gross - exit_comm - pos["commission"] + swap
        st["balance"] += gross - exit_comm + swap
        st["consecutive_losses"] = st["consecutive_losses"] + 1 if net < 0 else 0
        st["closed"] += 1
        day = st["daily"].setdefault(st["day"], {"start": st["equity"], "trades": 0, "pnl": 0.0})
        day["trades"] += 1
        day["pnl"] += net
        st["open"].remove(pos)
        self._event(
            acct,
            tid,
            "closed",
            {
                "exit_price": price,
                "exit_reason": reason,
                "exit_index": i,
                "exit_time": t,
                "pnl": net,
                "swap": swap,
                "r_multiple": net / pos["risk_cash"] if pos["risk_cash"] else 0.0,
                "bars_held": i - pos["entry_index"] + 1,
            },
            hist,
        )

    def _flatten(
        self,
        acct: str,
        st: dict[str, Any],
        bars: Bars,
        i: int,
        spec: SymbolSpec,
        asm: simulator.ExecutionAssumptions,
        hist: dict[str, list[str]],
        reason: str = "halt",
    ) -> bool:
        """Close every simulated position at this bar's close (long at the
        bid, short at the ask plus slippage) and cancel pending entries."""
        changed = False
        for pos in list(st["open"]):
            d = int(pos["direction"])
            sp = simulator.bar_spread(bars, i, asm)
            adj = (sp if sp is not None else pos["entry_spread"]) if d == -1 else 0.0
            px = float(bars.close[i]) + adj - d * asm.slippage_points * (spec.point or 0.0)
            self._close(acct, st, pos, px, reason, bars, i, spec, asm, hist)
            changed = True
        for order in list(st["pending"]):
            self._event(acct, order["trade_id"], "cancelled", {"reason": reason}, hist)
            st["pending"].remove(order)
            changed = True
        if changed:
            st["equity"] = st["balance"]
        return changed

    # --------------------------------------------------------------- bar
    def _bar(
        self,
        a: dict[str, Any],
        st: dict[str, Any],
        body: dict[str, Any],
        pkg: dict[str, Any],
        limits: dict[str, Any],
        spec: SymbolSpec,
        asm: simulator.ExecutionAssumptions,
        bars: Bars,
        i: int,
        long_sig: np.ndarray,
        short_sig: np.ndarray,
        atr: np.ndarray,
        ses: dict[str, Any] | None,
        hist: dict[str, list[str]],
    ) -> bool:
        acct = a["account_id"]
        if st.get("first_bar_time") is None:
            st["first_bar_time"] = int(bars.t[i])
        ex = body["rule"]["exit"]
        mg = body.get("management") or {}
        fc = body["failure_conditions"]
        spread_hist = bars.spread
        changed = False
        t = int(bars.t[i])
        day = dt.datetime.fromtimestamp(t, dt.UTC).date()
        if st["day"] != day.isoformat():
            st["day"] = day.isoformat()
            st["day_start_equity"] = st["equity"]
            iso = day.isocalendar()
            wk = f"{iso[0]}-W{iso[1]:02d}"
            if st["week"] != wk:
                st["week"], st["week_start_equity"] = wk, st["equity"]
        daily = st["daily"].setdefault(st["day"], {"start": st["equity"], "trades": 0, "pnl": 0.0})

        # 1. entries due on this bar
        for order in [o for o in st["pending"] if o["fill_index"] <= i]:
            st["pending"].remove(order)
            changed = True
            rng = np.random.default_rng([int(a["seed"]), i])
            if order["fill_index"] == i:
                fill = simulator.fill_bar(
                    order["direction"], order["volume"], bars, order["signal_index"], spec, asm, rng
                )
            else:
                fill = {"status": "expired", "reason": "the fill bar was missed"}
            tid = order["trade_id"]
            self._event(acct, tid, "submitted_to_simulator", {"fill_index": i}, hist)
            if fill["status"] in ("filled", "partially_filled"):
                self._event(acct, tid, "accepted", {}, hist)
                if fill["status"] == "partially_filled":
                    self._event(acct, tid, "partially_filled", {"volume": fill["volume"]}, hist)
                else:
                    self._event(acct, tid, "filled", {"fill": fill}, hist)
                d = order["direction"]
                dist = order["stop_distance"]
                entry = fill["price"]
                pos = {
                    "trade_id": tid,
                    "symbol": bars.instrument,
                    "direction": d,
                    "volume": fill["volume"],
                    "entry_index": i,
                    "entry_time": t,
                    "entry_price": entry,
                    "entry_spread": fill["spread"],
                    "stop": entry - d * dist,
                    "initial_stop": entry - d * dist,
                    "target": entry + d * order["target_distance"],
                    "max_bars": int(ex["max_bars"]),
                    "commission": fill["commission"],
                    "trailing_atr": mg.get("trailing_atr"),
                    "break_even_r": mg.get("break_even_r"),
                    "risk_cash": order["risk_cash"],
                    "notional": fill["volume"] * (risk.value_per_lot(entry, spec) or 0.0),
                    "currency_base": spec.currency_base,
                    "currency_profit": spec.currency_profit,
                    "asset_class": spec.asset_class,
                }
                st["balance"] -= fill["commission"]
                st["open"].append(pos)
                self._event(acct, tid, "position_open", {"position": pos}, hist)
            else:
                st["execution_failures"] += 1
                state = "expired" if fill["status"] == "expired" else "rejected"
                self._event(acct, tid, state, {"reason": fill.get("reason")}, hist)

        # 2. exits on this bar
        for pos in list(st["open"]):
            hit = simulator.check_exit(pos, bars, i, spec, asm)
            if hit is not None:
                self._close(acct, st, pos, hit[0], hit[1], bars, i, spec, asm, hist)
                changed = True

        # 3. mark to market at the close
        unreal = 0.0
        for pos in st["open"]:
            sp = simulator.bar_spread(bars, i, asm)
            mark = float(bars.close[i]) + (
                (sp or pos["entry_spread"]) if pos["direction"] == -1 else 0
            )
            unreal += simulator.pnl(pos["direction"], pos["entry_price"], mark, pos["volume"], spec)
        st["equity"] = st["balance"] + unreal
        st["peak_equity"] = max(st["peak_equity"], st["equity"])
        dd = (st["peak_equity"] - st["equity"]) / st["peak_equity"] if st["peak_equity"] else 0.0
        st["max_drawdown"] = max(st["max_drawdown"], dd)
        daily["end"] = st["equity"]
        if len(st["daily"]) > DAILY_KEEP:
            for k in sorted(st["daily"])[:-DAILY_KEEP]:
                del st["daily"][k]
        if not st["halted_reason"]:
            if "max_drawdown" in fc and dd >= float(fc["max_drawdown"]):
                st["halted_reason"] = f"drawdown {dd:.4f} reached the failure condition"
            elif "max_consecutive_losses" in fc and st["consecutive_losses"] >= int(
                fc["max_consecutive_losses"]
            ):
                st["halted_reason"] = f"{st['consecutive_losses']} consecutive losses"
            if st["halted_reason"]:
                changed = True
                self.store.journal(
                    "paper.halted", acct, {"reason": st["halted_reason"], "bar": t}, "paper_engine"
                )

        # 4. trailing stop and break-even, effective next bar
        for pos in st["open"]:
            upd = simulator.manage_after_close(pos, bars, i, float(atr[i]))
            if upd:
                pos.update(upd)
                changed = True

        if st["halted_reason"]:
            return self._flatten(acct, st, bars, i, spec, asm, hist) or changed

        # 5. a new signal at this close
        lg, sh = bool(long_sig[i]), bool(short_sig[i])
        if lg == sh or st["open"] or st["pending"]:
            return changed  # none, conflicting, or already in a position
        now = t + bars.step  # the decision is made when this bar has closed
        if ses:
            when = dt.datetime.fromtimestamp(now, dt.UTC)
            if when.hour not in ses["utc_hours"] or (
                "weekdays" in ses and when.weekday() not in ses["weekdays"]
            ):
                return changed  # outside the package's sessions: no signal
        direction = 1 if lg else -1
        changed = True
        tid = "pt_" + sha({"a": acct, "t": t, "d": direction})[:24]
        sp = simulator.bar_spread(bars, i, asm)
        bid = float(bars.close[i])
        ask = bid + sp if sp is not None else None
        a_i = float(atr[i])
        entry_est = (ask if direction == 1 else bid) if ask is not None else bid
        stop_dist = float(ex["stop_atr"]) * a_i if math.isfinite(a_i) else 0.0
        if body["sizing"]["mode"] == "volatility":
            stop_dist = float(body["sizing"]["target_vol_atr"]) * a_i
        target_dist = float(ex["target_atr"]) * a_i if math.isfinite(a_i) else 0.0
        stop = entry_est - direction * stop_dist
        sized = risk.size(
            body["sizing"], equity=st["equity"], entry=entry_est, stop=stop, atr=a_i, spec=spec
        )
        self._event(
            acct,
            tid,
            "created",
            {"signal_index": i, "signal_time": t, "direction": direction},
            hist,
        )
        self._event(acct, tid, "risk_check", {"sizing": sized}, hist)
        typical = None
        if asm.spread != "observed":
            typical = float(asm.spread)
        elif spread_hist is not None:
            win = spread_hist[max(0, i - 500) : i + 1]
            win = win[np.isfinite(win)]
            typical = float(np.median(win)) if len(win) else None
        intent = risk.OrderIntent(
            symbol=bars.instrument,
            direction=direction,
            entry=entry_est,
            stop=stop,
            target=entry_est + direction * target_dist,
            volume=float(sized["volume"]),
            strategy_version=pkg["version"],
            account_id=acct,
        )
        margin = None
        if spec.margin_per_lot is not None:
            margin = sum(p["volume"] * spec.margin_per_lot for p in st["open"])
        ctx = risk.RiskContext(
            now=now,
            account=risk.AccountState(
                equity=st["equity"],
                balance=st["balance"],
                margin_used=margin,
                free_margin=None if margin is None else st["equity"] - margin,
                as_of=now,
                day_start_equity=st["day_start_equity"],
                week_start_equity=st["week_start_equity"],
                peak_equity=st["peak_equity"],
                consecutive_losses=st["consecutive_losses"],
                execution_failures=st["execution_failures"],
            ),
            positions=list(st["open"]),
            market=risk.MarketState(
                bid=bid, ask=ask, as_of=now, market_open=True, typical_spread=typical
            ),
            spec=spec,
            kill=self.store.engaged(account_id=acct, strategy_id=pkg["strategy_id"]),
            strategy_limits=body["risk_limits"],
        )
        decision = risk.evaluate(limits, intent, ctx)
        if not decision["approved"] or sized["volume"] <= 0:
            st["risk_rejections"] += 1
            self._event(acct, tid, "rejected", {"risk": decision, "sizing": sized}, hist)
            return changed
        order = {
            "trade_id": tid,
            "direction": direction,
            "signal_index": i,
            "volume": float(sized["volume"]),
            "fill_index": i + 1 + int(asm.latency_ms // (bars.step * 1000)),
            "stop_distance": stop_dist,
            "target_distance": target_dist,
            "risk_cash": float(sized["risk_cash"]),
        }
        st["pending"].append(order)
        self._event(acct, tid, "risk_approved", {"risk": decision, "order": order}, hist)
        return changed


def _not_causal(
    rule: dict[str, Any], bars: Bars, long_sig: np.ndarray, short_sig: np.ndarray, start: int
) -> int | None:
    """Recompute the signals on prefixes ending inside the batch. A rule
    whose value at a bar changes once later bars exist would look ahead;
    such a run is halted, never traded."""
    n = len(bars)
    for k in sorted({start, (start + n - 1) // 2, n - 1}):
        if k < 0 or k >= n - 1:
            continue
        lg, sh = signals(rule, bars.slice(0, k + 1))
        if bool(lg[k]) != bool(long_sig[k]) or bool(sh[k]) != bool(short_sig[k]):
            return k
    return None


def report(account: dict[str, Any], trades: list[dict[str, Any]]) -> dict[str, Any]:
    st = account["state"]
    closed = [t for t in trades if t["state"] == "closed"]
    rs = np.array([float(t["detail"].get("r_multiple", 0.0)) for t in closed])
    pnl = np.array([float(t["detail"].get("pnl", 0.0)) for t in closed])
    return {
        "mode": "paper",
        "account_id": account["account_id"],
        "status": account["status"],
        "balance": st["balance"],
        "equity": st["equity"],
        "return": st["equity"] / st["initial_balance"] - 1 if st["initial_balance"] else None,
        "max_drawdown": st["max_drawdown"],
        "closed_trades": int(len(closed)),
        "open_positions": len(st["open"]),
        "win_rate": float(np.mean(pnl > 0)) if len(pnl) else None,
        "expectancy_r": float(rs.mean()) if len(rs) else None,
        "risk_rejections": st["risk_rejections"],
        "execution_failures": st["execution_failures"],
        "halted_reason": st["halted_reason"],
        "daily": [{"day": k, **v} for k, v in sorted(st["daily"].items())][-60:],
        "note": "simulated paper results; no broker order was sent",
    }


def trades_hash(trades: list[dict[str, Any]]) -> str:
    rows = sorted(
        (
            int(t["detail"].get("signal_time", 0)),
            int(t["detail"].get("direction", 0)),
            t["state"],
            round(float(t["detail"].get("pnl", 0.0)), 6),
            t["detail"].get("exit_reason"),
        )
        for t in trades
    )
    return sha(rows)
