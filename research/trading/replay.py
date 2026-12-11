"""Tick replay of a Phase 08 rule on stored Dukascopy quotes (M24). Paper only.

Everything comes from what the quant lab already stored; nothing is
downloaded. A ``dukascopy_ticks`` dataset version names its acquisition in
its provenance (a feed snapshot names the acquisitions of its segments and
its parent). The acquisition ledger names one raw ``.bi5`` object per UTC
hour, and the content-addressed raw store returns its bytes after a SHA-256
check. The hourly files are decoded into bid and ask quotes.

**Rebuild check.** Before any replay, the quotes are turned back into
minute bars with the same function that built the dataset
(``providers.ticks_to_minutes``, rounded to the instrument's digits). Every
bar of the replay window must match field for field, so the replay reads
exactly the quotes the stored bars came from. A mismatch is refused.

**Replay.** The rule's signals are the Phase 08 ones (``strategy.signals``)
at each bar's close, computed on the bars up to the window's end only.
Sizing, stops and targets follow the Phase 08 backtester: the ATR of the
signal bar, ``risk_per_trade`` of equity per stop distance, one position at
a time, both sides at once skipped. What changes is the execution:

* the entry is :func:`research.trading.simulator.fill_quote` at the first
  quote at or after the bar's close plus the latency: buys at the ask,
  sells at the bid, then adverse slippage;
* the stop, the target and the time exit are read quote by quote: a long
  exits at the bid, a short at the ask. A stop fills at the quote that
  crossed it (a gap fills worse than the stop); a target is a limit and
  fills at its price; the time exit is the first quote at or after the close
  of the ``max_bars``-th bar.

So there is no intrabar ordering assumption. What remains: no order book,
no queue position, no partial fills, and no broker rejections. The result
is deterministic and carries a hash over the configuration, the data and
the trades.

The same rule is also run through the Phase 08 bar backtester on the same
window, so the difference between bar fills and quote fills is reported per
trade. A replay of a few days is a description of execution, not evidence
that a rule works: no statistic is computed and nothing is promoted.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from research.discovery.backtest import Costs, run_backtest
from research.discovery.bars import Bars
from research.discovery.features import atr as atr_fn
from research.discovery.strategy import fingerprint, signals, validate
from research.market_data.dukascopy import INSTRUMENTS as DUKA
from research.market_data.dukascopy import decode_bi5_ticks, decompress_bi5
from research.quant import instruments
from research.quant.providers import ticks_to_minutes
from research.trading.contracts import SymbolSpec
from research.trading.simulator import ExecutionAssumptions, fill_quote

VERSION = "replay-1"
PROVIDER = "dukascopy_ticks"
MAX_REPLAY_BARS = 50_000  # about five weeks of minute bars
MAX_QUOTES = 4_000_000
MAX_PAGE_FRAMES = 2_000
MAX_PAGE_SPAN_MS = 7 * 86_400_000
LATENCIES_MS = (0, 100, 250, 500, 1000)
ID_PATTERN = re.compile(r"^rp_[0-9a-f]{24}$")

RawReader = Callable[[str], bytes]


class ReplayError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


# ------------------------------------------------------------------ quotes
@dataclass(frozen=True)
class Quotes:
    """Bid and ask quotes in time order; ``ms`` since the UTC epoch."""

    ms: np.ndarray
    bid: np.ndarray
    ask: np.ndarray

    def __len__(self) -> int:
        return int(self.ms.size)

    def window(self, a_ms: int, b_ms: int) -> Quotes:
        i = int(np.searchsorted(self.ms, a_ms, "left"))
        j = int(np.searchsorted(self.ms, b_ms, "left"))
        return Quotes(self.ms[i:j], self.bid[i:j], self.ask[i:j])

    def digest(self) -> str:
        h = hashlib.sha256()
        for a in (self.ms.astype("<i8"), self.bid.astype("<f8"), self.ask.astype("<f8")):
            h.update(a.tobytes())
        return h.hexdigest()


def tick_acquisitions(store: Any, dataset_id: str, version: str) -> list[str]:
    """The acquisitions whose raw hourly files made this dataset version."""
    prov = store.provenance(dataset_id, version)
    if prov is None:
        raise ReplayError("no_provenance", f"{dataset_id}@{version} has no provenance record: "
                          "tick replay reads only datasets the quant lab acquired", 409)
    if prov["provider_id"] != PROVIDER:
        raise ReplayError("not_tick_data", f"{dataset_id}@{version} came from "
                          f"{prov['provider_id']}; tick replay needs a {PROVIDER} dataset, "
                          "whose raw hourly files hold bid and ask quotes", 409)
    out: list[str] = []
    seen: set[str] = set()
    p: dict[str, Any] | None = prov
    while p is not None and p["dataset"] not in seen and p["provider_id"] == PROVIDER:
        seen.add(p["dataset"])
        out.extend((p.get("parameters") or {}).get("acquisitions") or [])
        if p.get("acquisition_id"):
            out.append(p["acquisition_id"])
            break  # an acquisition made the whole version
        parent = p.get("parent")
        p = store.provenance(*parent.split("@", 1)) if parent and "@" in parent else None
    ids = list(dict.fromkeys(a for a in out if a))
    if not ids:
        raise ReplayError("no_raw_files", f"{dataset_id}@{version} names no acquisition, so "
                          "its raw files cannot be found", 409)
    return ids


def load_quotes(store: Any, read_raw: RawReader, dataset_id: str, version: str,
                instrument: str, start_s: int, end_s: int,
                max_quotes: int = MAX_QUOTES) -> tuple[Quotes, dict[str, Any]]:
    """Quotes in ``[start_s, end_s)`` from the stored raw hourly files."""
    acquisitions = tick_acquisitions(store, dataset_id, version)
    symbol = instruments.provider_symbol(instrument, PROVIDER).symbol
    point = int(DUKA[symbol]["point"])
    chunks: dict[int, dict[str, Any]] = {}
    for aid in acquisitions:
        for c in store.chunks(aid):
            if c["end"] <= start_s or c["start"] >= end_s:
                continue
            prev = chunks.get(c["start"])
            if prev is None or (prev["status"] != "done" and c["status"] == "done"):
                chunks[c["start"]] = c
    parts: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    shas: list[str] = []
    empty = invalid = total = 0
    missing: list[str] = []
    for key in sorted(chunks):
        c = chunks[key]
        if c["status"] == "no_data":
            empty += 1
            continue
        if c["status"] != "done" or not c.get("raw_sha256"):
            missing.append(c["key"])
            continue
        hour = c["start"] - c["start"] % 3600
        ticks = decode_bi5_ticks(decompress_bi5(read_raw(c["raw_sha256"])), hour, point)
        invalid += ticks.invalid
        lo, hi = max(start_s, c["start"]) * 1000, min(end_s, c["end"]) * 1000
        keep = (ticks.ms >= lo) & (ticks.ms < hi)
        total += int(keep.sum())
        if total > max_quotes:
            raise ReplayError("too_many_quotes", f"the window holds more than {max_quotes:,} "
                              "quotes; choose a shorter one", 413)
        parts.append((ticks.ms[keep], ticks.bid[keep], ticks.ask[keep]))
        shas.append(c["raw_sha256"])
    if parts:
        ms = np.concatenate([p[0] for p in parts]).astype(np.int64)
        bid = np.concatenate([p[1] for p in parts])
        ask = np.concatenate([p[2] for p in parts])
        order = np.argsort(ms, kind="stable")
        q = Quotes(ms[order], bid[order], ask[order])
    else:
        z = np.array([], dtype=np.float64)
        q = Quotes(np.array([], dtype=np.int64), z, z)
    info = {
        "hours": len(chunks), "empty_hours": empty, "missing_hours": missing,
        "raw_objects": len(shas),
        "raw_set_hash": hashlib.sha256("".join(sorted(shas)).encode()).hexdigest(),
        "quotes": len(q), "invalid_records": invalid, "point": 1.0 / point,
        "digits": int(DUKA[symbol]["digits"]), "provider_symbol": symbol,
    }
    return q, info


def rebuild_check(quotes: Quotes, bars: Bars, digits: int) -> dict[str, Any]:
    """Whether the quotes rebuild ``bars`` exactly (same function, same rounding)."""
    m = ticks_to_minutes(quotes.ms, quotes.ask, quotes.bid)
    out: dict[str, Any] = {"rows": len(bars), "rebuilt_rows": int(m["t"].size),
                           "matched": False, "first_mismatch": None, "field": None}
    if m["t"].size != len(bars) or not np.array_equal(m["t"], np.asarray(bars.t, np.int64)):
        n = min(m["t"].size, len(bars))
        diff = np.flatnonzero(m["t"][:n] != np.asarray(bars.t[:n], np.int64))
        idx = int(diff[0]) if diff.size else n
        out.update(field="t", first_mismatch=int(bars.t[idx]) if idx < len(bars) else None)
        return out
    stored = {"open": bars.open, "high": bars.high, "low": bars.low, "close": bars.close,
              "volume": bars.volume, "spread": bars.spread}
    for name, have in stored.items():
        if have is None:
            out.update(field=name, first_mismatch=int(bars.t[0]) if len(bars) else None)
            return out
        want = m[name] if name == "volume" else np.round(m[name], digits)
        bad = np.flatnonzero(np.asarray(have, np.float64) != want)
        if bad.size:
            out.update(field=name, first_mismatch=int(bars.t[int(bad[0])]))
            return out
    out["matched"] = True
    return out


# ------------------------------------------------------------------ replay
@dataclass(frozen=True)
class ReplayConfig:
    latency_ms: int = 250
    slippage_points: float = 0.0
    commission_rate: float = 0.0  # fraction of notional per side, as in Phase 08
    risk_per_trade: float = 0.01
    initial_equity: float = 10_000.0
    max_quote_age_ms: int = 5_000

    def check(self) -> ReplayConfig:
        if not 0 <= self.latency_ms <= 10_000:
            raise ReplayError("invalid_config", "latency_ms must be in [0, 10000]")
        if not 0 <= self.slippage_points <= 1_000:
            raise ReplayError("invalid_config", "slippage_points must be in [0, 1000]")
        if not 0 <= self.commission_rate <= 0.01:
            raise ReplayError("invalid_config", "commission_rate must be in [0, 0.01]")
        if not 0 < self.risk_per_trade <= 0.05:
            raise ReplayError("invalid_config", "risk_per_trade must be in (0, 0.05]")
        if not 100 <= self.initial_equity <= 1e9:
            raise ReplayError("invalid_config", "initial_equity must be in [100, 1e9]")
        if not 100 <= self.max_quote_age_ms <= 600_000:
            raise ReplayError("invalid_config", "max_quote_age_ms must be in [100, 600000]")
        return self

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _units(symbol: str, point: float, digits: int) -> SymbolSpec:
    # Phase 08 sizes in price units, not lots; the volume limits only let
    # fill_quote accept any positive size.
    return SymbolSpec(symbol=symbol, source="research_units", as_of=0.0, digits=digits,
                      point=point, tick_size=point, volume_min=1e-8, volume_max=1e15,
                      volume_step=1e-8)


def _r(x: Any, nd: int = 10) -> Any:
    if isinstance(x, (float, np.floating)):
        v = float(x)
        return round(v, nd) if math.isfinite(v) else None
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, dict):
        return {k: _r(v, nd) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_r(v, nd) for v in x]
    return x


def _first(mask: np.ndarray) -> int | None:
    if not mask.size:
        return None
    i = int(np.argmax(mask))
    return i if mask[i] else None


def run(spec: dict[str, Any], bars: Bars, quotes: Quotes, *, start: int, end: int,
        point: float, digits: int, cfg: ReplayConfig | None = None) -> dict[str, Any]:
    """Replay ``spec`` on bars ``[start, end)`` with fills from ``quotes``.

    ``bars`` must hold the rows before ``end`` (earlier rows warm up the
    indicators); ``quotes`` must cover the window and nothing after it."""
    cfg = (cfg or ReplayConfig()).check()
    validate(spec)
    if not 0 <= start < end <= len(bars):
        raise ReplayError("invalid_range", "the window must satisfy 0 <= start < end <= rows")
    bars = bars.slice(0, end)
    long_sig, short_sig = signals(spec, bars)
    atr = atr_fn(bars)
    ex = spec["exit"]
    stop_atr, target_atr, max_bars = (float(ex["stop_atr"]), float(ex["target_atr"]),
                                      int(ex["max_bars"]))
    step_ms = int(bars.step) * 1000
    close_ms = (np.asarray(bars.t, np.int64) * 1000) + step_ms
    qms, bid, ask = quotes.ms, quotes.bid, quotes.ask
    n = len(quotes)
    sym = _units(bars.instrument, point, digits)
    asm = ExecutionAssumptions(spread="observed", commission_per_lot=0.0,
                               slippage_points=cfg.slippage_points, latency_ms=cfg.latency_ms,
                               max_quote_age_ms=cfg.max_quote_age_ms)
    slip = cfg.slippage_points * point
    cash = cfg.initial_equity
    trades: list[dict[str, Any]] = []
    equity: list[list[float]] = [[float(close_ms[start] - step_ms), cash]]
    orders = {"filled": 0, "expired": 0, "rejected": 0}
    skipped = {"both_sides": 0, "no_atr": 0, "no_stop_distance": 0}
    free_from = -1  # ms after which a new entry may be considered
    for i in range(start, end - 1):
        if close_ms[i] < free_from:
            continue
        lg, sh = bool(long_sig[i]), bool(short_sig[i])
        if not (lg or sh):
            continue
        if lg and sh:
            skipped["both_sides"] += 1
            continue
        a = float(atr[i])
        if not math.isfinite(a) or a <= 0:
            skipped["no_atr"] += 1
            continue
        d = 1 if lg else -1
        submit = int(close_ms[i])
        j = int(np.searchsorted(qms, submit + cfg.latency_ms, "left"))
        if j >= n:
            orders["expired"] += 1
            continue
        fill = fill_quote(d, 1.0, [(float(qms[j]), float(bid[j]), float(ask[j]))], submit,
                          sym, asm)
        if fill["status"] != "filled":
            orders["expired" if fill["status"] == "expired" else "rejected"] += 1
            continue
        entry = float(fill["price"])
        stop = entry - d * stop_atr * a
        target = entry + d * target_atr * a
        if not abs(entry - stop) > 0:
            skipped["no_stop_distance"] += 1
            continue
        orders["filled"] += 1
        size = cash * cfg.risk_per_trade / abs(entry - stop)
        commission_in = abs(entry * size) * cfg.commission_rate
        # Time exit: the first quote at or after the close of the max_bars-th
        # bar counted from the bar the fill fell in (Phase 08 counts bars).
        fill_bar = int(np.searchsorted(close_ms, qms[j], "right"))
        last_bar = fill_bar + max_bars - 1
        deadline = int(close_ms[last_bar]) if last_bar < end else None
        dl = int(np.searchsorted(qms, deadline, "left")) if deadline is not None else n
        lo, hi = j + 1, min(dl, n - 1)
        side = bid if d == 1 else ask
        k: int
        if lo <= hi:
            px = side[lo:hi + 1]
            fs = _first(px <= stop) if d == 1 else _first(px >= stop)
            ft = _first(px >= target) if d == 1 else _first(px <= target)
            if fs is not None and (ft is None or fs <= ft):
                k, price, reason = lo + fs, float(px[fs]) - d * slip, "stop"
            elif ft is not None:
                k, price, reason = lo + ft, target, "target"
            elif dl < n:
                k, price, reason = dl, float(side[dl]) - d * slip, "time"
            else:
                k, price, reason = n - 1, float(side[n - 1]) - d * slip, "end_of_data"
        else:  # the fill was the last quote of the window
            k, price, reason = j, float(side[j]) - d * slip, "end_of_data"
        commission_out = abs(price * size) * cfg.commission_rate
        gross = d * (price - entry) * size
        pnl = gross - commission_in - commission_out
        cash += gross - commission_in - commission_out
        risk_cash = abs(entry - stop) * size
        before = int(np.searchsorted(qms, submit, "right")) - 1
        mid_submit = (float(bid[before]) + float(ask[before])) / 2 if before >= 0 else None
        mid_fill = (float(bid[j]) + float(ask[j])) / 2
        trades.append({
            "trade_id": f"R{len(trades) + 1:05d}", "direction": d, "signal_index": i,
            "signal_close_ms": submit, "entry_ms": int(qms[j]), "entry_price": entry,
            "entry_bid": float(bid[j]), "entry_ask": float(ask[j]),
            "entry_spread_points": (float(ask[j]) - float(bid[j])) / point,
            "latency_drift_points": None if mid_submit is None
            else d * (mid_fill - mid_submit) / point,
            "stop": stop, "target": target, "size": size, "exit_ms": int(qms[k]),
            "exit_price": price, "exit_reason": reason,
            "exit_spread_points": (float(ask[k]) - float(bid[k])) / point,
            "stop_overshoot_points": (d * (stop - price)) / point if reason == "stop" else None,
            "commission": commission_in + commission_out, "pnl": pnl,
            "r_multiple": pnl / risk_cash if risk_cash else 0.0,
            "pnl_points": d * (price - entry) / point,
        })
        equity.append([float(qms[k]), cash])
        free_from = int(qms[k])
    comparison = _compare(spec, bars, start, end, cfg, slip, trades, point)
    summary = _summary(trades, cfg.initial_equity, cash)
    data = {"rows": end - start, "start_index": start, "end_index": end,
            "first_bar": int(bars.t[start]), "last_bar": int(bars.t[end - 1]),
            "data_hash": bars.slice(start, end).content_hash(), "quotes": n,
            "quotes_hash": quotes.digest()}
    body = {"version": VERSION, "config": cfg.as_dict(), "strategy": spec,
            "strategy_fingerprint": fingerprint(spec), "data": data,
            "trades": _r(trades), "orders": orders, "skipped": skipped}
    result_hash = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                            default=float).encode()).hexdigest()
    return {**body, "summary": _r(summary), "equity": _r(equity), "comparison": _r(comparison),
            "result_hash": result_hash, "limitations": LIMITATIONS}


LIMITATIONS = [
    "paper replay on stored quotes: no order book, no queue position, no partial fills, "
    "no broker rejections",
    "Dukascopy quotes are one broker's feed; another broker's spread and fills differ",
    "slippage beyond the quoted price is the configured slippage_points, not measured",
    "a replay of days or weeks describes execution; it is not evidence that the rule works",
    "nothing here sends an order: live trading is disabled",
]


def _summary(trades: list[dict[str, Any]], initial: float, final: float) -> dict[str, Any]:
    r = np.array([t["r_multiple"] for t in trades], dtype=float)
    reasons: dict[str, int] = {}
    for t in trades:
        reasons[t["exit_reason"]] = reasons.get(t["exit_reason"], 0) + 1
    med = {k: [t[k] for t in trades if t[k] is not None] for k in (
        "entry_spread_points", "latency_drift_points", "stop_overshoot_points")}
    return {
        "trades": len(trades), "wins": int((r > 0).sum()),
        "win_rate": float((r > 0).mean()) if r.size else None,
        "mean_r": float(r.mean()) if r.size else None,
        "total_pnl": final - initial, "final_equity": final, "exit_reasons": reasons,
        **{f"median_{k}": float(np.median(v)) if v else None for k, v in med.items()},
    }


def _compare(spec: dict[str, Any], bars: Bars, start: int, end: int, cfg: ReplayConfig,
             slip: float, trades: list[dict[str, Any]], point: float) -> dict[str, Any]:
    """The same rule through the Phase 08 bar backtester on the same window."""
    res = run_backtest(bars, spec, costs=Costs(spread=None, slippage=slip,
                                                commission_rate=cfg.commission_rate),
                       initial_equity=cfg.initial_equity, risk_per_trade=cfg.risk_per_trade,
                       start=start, stop=end)
    by_signal = {t.signal_index: t for t in res.trades}
    matched, entry_diff, same_reason = 0, [], 0
    for t in trades:
        b = by_signal.get(t["signal_index"])
        if b is None:
            continue
        matched += 1
        entry_diff.append(t["direction"] * (t["entry_price"] - b.entry_price) / point)
        same_reason += int(b.exit_reason == t["exit_reason"]
                           or (b.exit_reason == "stop_gap" and t["exit_reason"] == "stop"))
    return {
        "method": "Phase 08 bar backtester: fills at the next bar's open plus its spread "
                  "column, exits from bar high and low with the stop assumed first",
        "bar_trades": len(res.trades), "tick_trades": len(trades), "matched_by_signal": matched,
        "median_entry_difference_points": float(np.median(entry_diff)) if entry_diff else None,
        "same_exit_reason": same_reason,
        "bar_total_pnl": float(sum(t.pnl for t in res.trades)),
        "bar_mean_r": float(np.mean([t.r_multiple for t in res.trades])) if res.trades
        else None,
        "note": "a positive entry difference means the quote fill was worse than the bar fill",
    }


# ------------------------------------------------------------------ frames
def frames(quotes: Quotes, trades: list[dict[str, Any]], from_ms: int, span_ms: int,
           max_frames: int = 600) -> dict[str, Any]:
    """One page of the quote stream, thinned to at most ``max_frames`` frames
    of ``[t_ms, bid, ask, low_bid, high_ask, quotes]`` (each frame is the last
    quote of its time slice and the slice's extremes), and the trade events in
    the page."""
    if not 1 <= span_ms <= MAX_PAGE_SPAN_MS:
        raise ReplayError("invalid_page", f"span_ms must be in [1, {MAX_PAGE_SPAN_MS}]")
    if not 1 <= max_frames <= MAX_PAGE_FRAMES:
        raise ReplayError("invalid_page", f"max_frames must be in [1, {MAX_PAGE_FRAMES}]")
    to_ms = from_ms + span_ms
    w = quotes.window(from_ms, to_ms)
    out_frames: list[list[float]] = []
    if len(w):
        slot = np.minimum(((w.ms - from_ms) * max_frames) // span_ms, max_frames - 1)
        starts = np.flatnonzero(np.r_[True, slot[1:] != slot[:-1]])
        ends = np.r_[starts[1:], len(w)]
        lows = np.minimum.reduceat(w.bid, starts)
        highs = np.maximum.reduceat(w.ask, starts)
        for s, e, lo_, hi_ in zip(starts, ends, lows, highs, strict=True):
            out_frames.append([int(w.ms[e - 1]), float(w.bid[e - 1]), float(w.ask[e - 1]),
                               float(lo_), float(hi_), int(e - s)])
    events = []
    open_at_start = None
    for t in trades:
        if t["entry_ms"] < from_ms <= t["exit_ms"]:
            open_at_start = t["trade_id"]
        for kind, ms_key, price_key in (("entry", "entry_ms", "entry_price"),
                                        ("exit", "exit_ms", "exit_price")):
            if from_ms <= t[ms_key] < to_ms:
                events.append({"t": t[ms_key], "kind": kind, "trade_id": t["trade_id"],
                               "direction": t["direction"], "price": t[price_key],
                               "reason": t["exit_reason"] if kind == "exit" else None,
                               "stop": t["stop"], "target": t["target"]})
    events.sort(key=lambda e: (e["t"], e["kind"] != "exit"))
    first = int(quotes.ms[0]) if len(quotes) else None
    last = int(quotes.ms[-1]) if len(quotes) else None
    return {"from_ms": from_ms, "to_ms": to_ms, "quotes": len(w), "frames": out_frames,
            "frame_fields": ["t_ms", "bid", "ask", "low_bid", "high_ask", "quotes"],
            "events": _r(events), "open_at_start": open_at_start,
            "first_quote_ms": first, "last_quote_ms": last,
            "next_from_ms": to_ms if last is not None and to_ms <= last else None,
            "prev_from_ms": max(first, from_ms - span_ms)
            if first is not None and from_ms > first else None}


# ------------------------------------------------------------------- costs
def _stats(v: np.ndarray) -> dict[str, Any]:
    v = v[np.isfinite(v)]
    if not v.size:
        return {"n": 0}
    # Rounded: prices are integer points, so the rest is binary float noise.
    return {"n": int(v.size), **{k: round(float(f(v)), 8) for k, f in (
        ("mean", np.mean), ("median", np.median), ("p90", lambda a: np.quantile(a, 0.9)),
        ("p99", lambda a: np.quantile(a, 0.99)))}}


def measured_costs(quotes: Quotes, bars: Bars, point: float,
                   latencies: tuple[int, ...] = LATENCIES_MS,
                   max_age_ms: int = 5_000) -> dict[str, Any]:
    """What trading this instrument cost in the stored quotes: the quoted
    spread (all quotes, and by UTC hour), and how far the mid moved during an
    order's latency after each bar's close. The second is price movement
    while an order travels, not a broker's slippage."""
    if len(quotes) < 2:
        raise ReplayError("no_quotes", "the window holds fewer than two quotes")
    sp = quotes.ask - quotes.bid
    mid = (quotes.ask + quotes.bid) / 2
    hours = (quotes.ms // 3_600_000) % 24
    by_hour = []
    for h in range(24):
        sel = sp[hours == h]
        by_hour.append(round(float(np.median(sel)) / point, 8) if sel.size else None)
    close_ms = np.asarray(bars.t, np.int64) * 1000 + int(bars.step) * 1000
    j0 = np.searchsorted(quotes.ms, close_ms, "right") - 1
    drift: dict[str, Any] = {}
    for lat in latencies:
        j1 = np.searchsorted(quotes.ms, close_ms + lat, "left")
        ok = (j0 >= 0) & (j1 < len(quotes))
        ok[ok] &= (quotes.ms[j1[ok]] - (close_ms[ok] + lat)) <= max_age_ms
        d = mid[j1[ok]] - mid[j0[ok]]
        drift[str(lat)] = {"samples": int(ok.sum()),
                           "abs_points": _stats(np.abs(d) / point),
                           "mean_points": float(d.mean() / point) if d.size else None}
    return {
        "source": "stored quotes", "quotes": len(quotes),
        "first_ms": int(quotes.ms[0]), "last_ms": int(quotes.ms[-1]),
        "spread_points": _stats(sp / point), "spread_relative": _stats(sp / mid),
        "spread_points_by_utc_hour_median": by_hour,
        "latency_drift": drift, "latency_ms": list(latencies),
        "notes": [
            "the spread is ask minus bid in Dukascopy's feed; another broker's spread differs",
            "latency drift is how far the mid moved between a bar's close and the first quote "
            "after the latency; it is not broker slippage, which these data cannot show",
            "no commission is in these data",
        ],
    }


def bar_costs(bars: Bars, point: float | None = None) -> dict[str, Any]:
    """Costs from a bar dataset's spread column, when it has one."""
    if bars.spread is None:
        raise ReplayError("no_measured_spread", "these bars carry no measured spread, so their "
                          "costs cannot be measured; only Dukascopy tick datasets carry one")
    sp = np.asarray(bars.spread, dtype=float)
    close = np.asarray(bars.close, dtype=float)
    out = {"source": "bar spread column (each minute's first quote)", "rows": len(bars),
           "spread_price": _stats(sp), "spread_relative": _stats(sp / close),
           "latency_drift": None,
           "notes": ["latency drift needs quotes; these are bars"]}
    if point:
        out["spread_points"] = _stats(sp / point)
    return out


# ------------------------------------------------------------------- store
class ReplayStore:
    """Immutable replay results, one JSON file each, named by result hash."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _path(self, replay_id: str) -> Path:
        if not ID_PATTERN.match(replay_id):
            raise ReplayError("unknown_replay", "unknown replay", 404)
        return self.root / f"{replay_id}.json"

    def save(self, result: dict[str, Any], meta: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        rid = "rp_" + result["result_hash"][:24]
        path = self._path(rid)
        if path.exists():
            return json.loads(path.read_text()), False
        doc = {"replay_id": rid, "created_at": time.time(), **meta, **result}
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, sort_keys=True, default=float))
        tmp.replace(path)
        return doc, True

    def get(self, replay_id: str) -> dict[str, Any]:
        path = self._path(replay_id)
        if not path.exists():
            raise ReplayError("unknown_replay", "unknown replay", 404)
        return json.loads(path.read_text())

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        if not self.root.exists():
            return []
        docs = []
        for p in self.root.glob("rp_*.json"):
            try:
                d = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            docs.append({k: d.get(k) for k in (
                "replay_id", "created_at", "dataset", "instrument", "timeframe",
                "strategy_fingerprint", "result_hash")} | {"summary": d.get("summary"),
                                                            "data": d.get("data")})
        docs.sort(key=lambda d: (-(d["created_at"] or 0), d["replay_id"]))
        return docs[:limit]
