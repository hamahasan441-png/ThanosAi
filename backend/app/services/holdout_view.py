"""Research rows of a dataset for descriptive reads (M23).

A route that computes over stored bars for display (the regime timeline,
microstructure measures) reads only the rows before the earliest active
Infinity holdout on the same instrument and timeframe, as the M21 physics
profile does. Without an Infinity runtime no holdout can be registered, so
every row is research."""

from __future__ import annotations

from typing import Any

import numpy as np

from research.discovery.bars import Bars
from research.infinity.holdout import HoldoutRegistry


def research_rows(app_state: Any, bars: Bars) -> tuple[Bars, int | None]:
    inf = getattr(app_state, "infinity", None)
    if inf is None:
        return bars, None
    cut = HoldoutRegistry(inf.store).active_cut(bars.instrument, bars.timeframe)
    if cut is None:
        return bars, None
    return bars.slice(0, int(np.searchsorted(bars.t, cut))), int(cut)
