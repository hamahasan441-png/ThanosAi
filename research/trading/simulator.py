"""Deterministic execution simulator (Phase 13 section 7).

Two price sources, never mixed silently:

* **quotes** (bid/ask observations, e.g. MT5 ticks): a market order fills
  at the first quote at or after ``submit time + latency``: buys at the
  ask, sells at the bid, then adverse slippage.
* **bars** (OHLC): candles are BID prices (Dukascopy/MT5 convention). The
  ask is bid + spread, where the spread is the observed column or a
  declared assumption; with ``spread="observed"`` and no observed spread
  the order is rejected, never filled at an invented price. A signal at a
  bar's close fills at the next executable open (later if the latency
  spans whole bars).

Candle limitations, stated because they matter: the path inside a candle
is unknown, so if one candle touches both stop and target the stop is
assumed first; a gap through the stop fills at the open; there is no
queue position, no order book and no partial fill unless depth data is
supplied. Candle simulation is not order-book execution.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from research.discovery.bars import Bars
from research.trading.contracts import SymbolSpec, normalize_volume

CANDLE_LIMITATIONS = [
    "candle path unknown: stop assumed hit before target when both are touched",
    "gaps through a stop fill at the next open, not at the stop",
    "no order book: fills are whole unless depth data is supplied",
    "OHLC volume (tick volume for MT5/Dukascopy) is not traded volume",
]


@dataclass(frozen=True)
class ExecutionAssumptions:
    spread: str | float  # "observed" or a fixed price distance
    commission_per_lot: float  # account currency, per side
    slippage_points: float  # adverse, per market or stop fill
    latency_ms: int
    swap_per_lot_day: float | None = None
    reject_rate: float = 0.0  # seeded simulated broker rejections
    max_quote_age_ms: int = 5_000

    @classmethod
    def from_package(cls, costs: dict[str, Any]) -> ExecutionAssumptions:
        return cls(
            spread=costs["spread"],
            commission_per_lot=float(costs["commission_per_lot"]),
            slippage_points=float(costs["slippage_points"]),
            latency_ms=int(costs["latency_ms"]),
            swap_per_lot_day=costs.get("swap_per_lot_day"),
        )

    def scaled(self, k: float) -> ExecutionAssumptions:
        """Costs multiplied by ``k`` (cost-robustness test)."""
        sp = self.spread if self.spread == "observed" else float(self.spread) * k
        return ExecutionAssumptions(
            spread=sp,
            commission_per_lot=self.commission_per_lot * k,
            slippage_points=self.slippage_points * k,
            latency_ms=self.latency_ms,
            swap_per_lot_day=self.swap_per_lot_day,
            reject_rate=self.reject_rate,
            max_quote_age_ms=self.max_quote_age_ms,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def bar_spread(bars: Bars, i: int, asm: ExecutionAssumptions, scale: float = 1.0) -> float | None:
    if asm.spread != "observed":
        return float(asm.spread)
    if bars.spread is None:
        return None
    v = float(bars.spread[i])
    return v * scale if math.isfinite(v) and v >= 0 else None


def _slip(spec: SymbolSpec, asm: ExecutionAssumptions) -> float:
    return asm.slippage_points * (spec.point or 0.0)


def fill_bar(
    direction: int,
    volume: float,
    bars: Bars,
    signal_index: int,
    spec: SymbolSpec,
    asm: ExecutionAssumptions,
    rng: np.random.Generator,
    *,
    depth: list[tuple[float, float]] | None = None,
    spread_scale: float = 1.0,
) -> dict[str, Any]:
    """Market entry after a signal at ``signal_index``'s close."""
    step_ms = bars.step * 1000
    i = signal_index + 1 + int(asm.latency_ms // step_ms)
    base = {"direction": direction, "requested_volume": volume, "source": "bars"}
    if i >= len(bars):
        return base | {"status": "expired", "reason": "no later bar to fill on"}
    vol, why = normalize_volume(volume, spec)
    if why:
        return base | {"status": "rejected", "reason": why, "index": i}
    if asm.reject_rate and rng.random() < asm.reject_rate:
        return base | {"status": "rejected", "reason": "simulated broker rejection", "index": i}
    spread = bar_spread(bars, i, asm, spread_scale)
    if spread is None:
        return base | {
            "status": "rejected",
            "reason": "spread unavailable: the package needs observed spreads",
            "index": i,
        }
    bid = float(bars.open[i])
    price = (bid + spread + _slip(spec, asm)) if direction == 1 else (bid - _slip(spec, asm))
    filled = vol
    status = "filled"
    if depth is not None:
        avail = sum(v for _, v in depth)
        if avail <= 0:
            return base | {"status": "rejected", "reason": "unavailable liquidity", "index": i}
        if avail < vol:
            filled, _ = normalize_volume(avail, spec)
            if filled <= 0:
                return base | {"status": "rejected", "reason": "unavailable liquidity", "index": i}
            status = "partially_filled"
    return base | {
        "status": status,
        "index": i,
        "time": int(bars.t[i]),
        "price": float(price),
        "volume": float(filled),
        "spread": spread,
        "commission": float(filled * asm.commission_per_lot),
    }


def fill_quote(
    direction: int,
    volume: float,
    quotes: list[tuple[float, float, float]],
    submit_ms: float,
    spec: SymbolSpec,
    asm: ExecutionAssumptions,
) -> dict[str, Any]:
    """Market order against (time_ms, bid, ask) quotes sorted by time."""
    base = {"direction": direction, "requested_volume": volume, "source": "quotes"}
    vol, why = normalize_volume(volume, spec)
    if why:
        return base | {"status": "rejected", "reason": why}
    at = submit_ms + asm.latency_ms
    for t, bid, ask in quotes:
        if t < at:
            continue
        if t - at > asm.max_quote_age_ms:
            return base | {"status": "expired", "reason": "no quote within the allowed age"}
        if not (math.isfinite(bid) and math.isfinite(ask)) or ask < bid:
            return base | {"status": "rejected", "reason": "invalid quote"}
        price = ask + _slip(spec, asm) if direction == 1 else bid - _slip(spec, asm)
        return base | {
            "status": "filled",
            "time": t,
            "price": float(price),
            "volume": vol,
            "spread": float(ask - bid),
            "commission": float(vol * asm.commission_per_lot),
        }
    return base | {"status": "expired", "reason": "no quote after submit + latency"}


def check_exit(
    pos: dict[str, Any],
    bars: Bars,
    i: int,
    spec: SymbolSpec,
    asm: ExecutionAssumptions,
    *,
    spread_scale: float = 1.0,
) -> tuple[float, str] | None:
    """Exit on bar ``i`` if the stop, target or holding time says so.
    Long exits trade at the bid, short exits at the ask."""
    d = int(pos["direction"])
    spread = bar_spread(bars, i, asm, spread_scale)
    if spread is None:
        spread = float(pos.get("entry_spread", 0.0))  # last known; recorded in the trade
    adj = spread if d == -1 else 0.0
    op, hi, lo, cl = (
        float(bars.open[i]) + adj,
        float(bars.high[i]) + adj,
        float(bars.low[i]) + adj,
        float(bars.close[i]) + adj,
    )
    stop, target = float(pos["stop"]), pos.get("target")
    slip = _slip(spec, asm)
    if i > int(pos["entry_index"]):
        if (d == 1 and op <= stop) or (d == -1 and op >= stop):
            return op - d * slip, "stop_gap"
    if (d == 1 and lo <= stop) or (d == -1 and hi >= stop):
        return stop - d * slip, "stop"
    if target is not None and ((d == 1 and hi >= target) or (d == -1 and lo <= target)):
        return float(target), "target"
    if i - int(pos["entry_index"]) + 1 >= int(pos["max_bars"]):
        return cl - d * slip, "time"
    return None


def manage_after_close(pos: dict[str, Any], bars: Bars, i: int, atr: float | None) -> dict:
    """Trailing stop and break-even, decided at the close and effective from
    the next bar, so no intrabar ordering is assumed."""
    d = int(pos["direction"])
    cl = float(bars.close[i])
    changes: dict[str, Any] = {}
    risk = abs(float(pos["entry_price"]) - float(pos["initial_stop"]))
    be = pos.get("break_even_r")
    if be and risk > 0 and not pos.get("break_even_done"):
        if d * (cl - float(pos["entry_price"])) >= be * risk:
            new = float(pos["entry_price"])
            if d * (new - float(pos["stop"])) > 0:
                changes["stop"] = new
            changes["break_even_done"] = True
    tr = pos.get("trailing_atr")
    if tr and atr and math.isfinite(atr) and atr > 0:
        cand = cl - d * tr * atr
        cur = changes.get("stop", float(pos["stop"]))
        if d * (cand - cur) > 0:
            changes["stop"] = cand
    return changes


def pnl(direction: int, entry: float, exit_: float, volume: float, spec: SymbolSpec) -> float:
    assert spec.tick_size and spec.tick_value
    return direction * (exit_ - entry) / spec.tick_size * spec.tick_value * volume
