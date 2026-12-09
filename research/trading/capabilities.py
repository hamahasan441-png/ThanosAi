"""Data capability levels (Phase 13 section 5).

A dataset declares only what its source really delivered. Capabilities are
derived from the provider's declared data types and from the columns that
are actually present with finite values; nothing is promoted. A strategy
that needs a capability the data lacks is rejected, never approximated.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from research.discovery.bars import Bars

LEVELS = (
    "OHLC",
    "OHLCV",
    "TICK",
    "BID_ASK",
    "SPREAD",
    "BROKER_MARKET_DEPTH",
    "ORDER_FLOW",
)

# Phase 11 provider data types -> capability levels they can support.
_FROM_DATA_TYPE = {
    "ohlcv_candles": ("OHLC", "OHLCV"),
    "tick_data": ("TICK",),
    "bid_ask_observations": ("BID_ASK",),
    "spread_observations": ("SPREAD",),
}

NOTES = {
    "OHLCV": "volume is the source's volume field; MT5 and Dukascopy volume is tick "
    "volume, not centrally traded volume",
    "BROKER_MARKET_DEPTH": "one broker's displayed liquidity, not the whole market",
    "ORDER_FLOW": "never derived from candles; needs trade-level data with aggressor side",
}


def of_bars(bars: Bars, declared: tuple[str, ...] | list[str] | None = None) -> dict[str, Any]:
    """Capabilities of a bar series. ``declared`` are the provider's data
    types (Phase 11); without them only what the columns show is granted."""
    caps = {"OHLC"}
    reasons: dict[str, str] = {}
    vol = np.asarray(bars.volume, dtype=float)
    if len(vol) and np.isfinite(vol).all() and (vol > 0).mean() > 0.5:
        caps.add("OHLCV")
    else:
        reasons["OHLCV"] = "volume column missing, zero or not finite"
    spread = bars.spread
    if spread is not None and len(spread) and np.isfinite(spread).mean() > 0.95:
        if bars.series == "synthetic":
            reasons["SPREAD"] = "synthetic spread is generated, not observed"
        else:
            caps.add("SPREAD")
    else:
        reasons["SPREAD"] = "no observed spread column"
    if declared is not None:
        allowed = {c for dt in declared for c in _FROM_DATA_TYPE.get(dt, ())}
        # Columns can only confirm a declared type, never add one.
        dropped = caps - allowed - {"OHLC"}
        for c in dropped:
            reasons[c] = "not a declared data type of the source"
        caps &= allowed | {"OHLC"}
    for level in ("TICK", "BID_ASK", "BROKER_MARKET_DEPTH", "ORDER_FLOW"):
        reasons.setdefault(level, "bars carry no such data")
    return {
        "capabilities": [lv for lv in LEVELS if lv in caps],
        "missing": {lv: reasons[lv] for lv in LEVELS if lv not in caps and lv in reasons},
        "series": bars.series,
        "notes": {k: v for k, v in NOTES.items() if k in caps or k == "ORDER_FLOW"},
    }


def check(required: list[str], available: list[str]) -> list[str]:
    """Reasons a requirement is not met (empty when it is)."""
    bad = [r for r in required if r not in LEVELS]
    if bad:
        return [f"unknown capability {b}" for b in bad]
    return [f"requires {r}, the data has only {available}" for r in required if r not in available]
