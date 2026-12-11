"""OHLCV container, timeframes, resampling and look-ahead-safe alignment.

Timestamps are UTC epoch seconds at the bar open. A bar is only known after
it closes, at ``t + step``; every alignment helper here respects that.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import numpy as np

TIMEFRAMES: dict[str, int] = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
    "W1": 604800,
}

# Bucket offset from the epoch. The epoch is a Thursday, so weekly bars are
# shifted to start on Sunday 00:00 UTC, before the FX week opens.
TIMEFRAME_OFFSET: dict[str, int] = {"W1": 3 * 86400}


class BarsError(ValueError):
    """Bars could not be built or transformed."""


def timeframe_seconds(timeframe: str) -> int:
    try:
        return TIMEFRAMES[timeframe.upper()]
    except KeyError as exc:
        raise BarsError(f"unsupported timeframe {timeframe!r}") from exc


@dataclass
class Bars:
    """Column-oriented candles for one instrument and timeframe."""

    instrument: str
    timeframe: str
    t: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    spread: np.ndarray | None = None
    source: str = "unknown"
    # "historical" for archived files, "synthetic" for generated test series.
    series: str = "historical"
    meta: dict[str, object] = field(default_factory=dict)
    # Taker-buy base volume per bar (signed order flow, M20). Only providers that
    # publish it fill it; NaN marks bars without an observation.
    buy_volume: np.ndarray | None = None

    def __post_init__(self) -> None:
        self.t = np.asarray(self.t, dtype=np.int64)
        for name in ("open", "high", "low", "close", "volume"):
            setattr(self, name, np.asarray(getattr(self, name), dtype=np.float64))
        if self.spread is not None:
            self.spread = np.asarray(self.spread, dtype=np.float64)
        if self.buy_volume is not None:
            self.buy_volume = np.asarray(self.buy_volume, dtype=np.float64)
        n = len(self.t)
        lengths = {len(self.open), len(self.high), len(self.low), len(self.close), len(self.volume)}
        if self.spread is not None:
            lengths.add(len(self.spread))
        if self.buy_volume is not None:
            lengths.add(len(self.buy_volume))
        if lengths != {n}:
            raise BarsError("all columns must have the same length")
        timeframe_seconds(self.timeframe)

    def __len__(self) -> int:
        return len(self.t)

    @property
    def step(self) -> int:
        return timeframe_seconds(self.timeframe)

    def slice(self, start: int, stop: int) -> Bars:
        return Bars(
            instrument=self.instrument,
            timeframe=self.timeframe,
            t=self.t[start:stop],
            open=self.open[start:stop],
            high=self.high[start:stop],
            low=self.low[start:stop],
            close=self.close[start:stop],
            volume=self.volume[start:stop],
            spread=None if self.spread is None else self.spread[start:stop],
            source=self.source,
            series=self.series,
            meta=dict(self.meta),
            buy_volume=None if self.buy_volume is None else self.buy_volume[start:stop],
        )

    def content_hash(self) -> str:
        digest = hashlib.sha256()
        digest.update(f"{self.instrument}|{self.timeframe}|{len(self)}".encode())
        for column in (self.t, self.open, self.high, self.low, self.close, self.volume):
            digest.update(np.ascontiguousarray(column).tobytes())
        if self.spread is not None:
            digest.update(np.ascontiguousarray(self.spread).tobytes())
        if self.buy_volume is not None:
            # Tagged, and only when present, so every earlier version keeps its hash.
            digest.update(b"|buy_volume|")
            digest.update(np.ascontiguousarray(self.buy_volume).tobytes())
        return digest.hexdigest()


def bucket_start(t: np.ndarray, timeframe: str) -> np.ndarray:
    """Open time of the ``timeframe`` bucket containing each timestamp."""
    step = timeframe_seconds(timeframe)
    offset = TIMEFRAME_OFFSET.get(timeframe.upper(), 0)
    t = np.asarray(t, dtype=np.int64)
    return t - (t - offset) % step


def resample(bars: Bars, timeframe: str) -> Bars:
    """Aggregate to a higher timeframe. Buckets are aligned to the epoch."""
    target = timeframe_seconds(timeframe)
    if target < bars.step or target % bars.step:
        raise BarsError(f"cannot resample {bars.timeframe} to {timeframe}")
    if len(bars) == 0:
        raise BarsError("no bars to resample")
    bucket = bucket_start(bars.t, timeframe)
    edges = np.flatnonzero(np.diff(bucket)) + 1
    starts = np.concatenate(([0], edges))
    ends = np.concatenate((edges, [len(bars)]))
    spread = None
    if bars.spread is not None:
        spread = np.array([bars.spread[s:e].mean() for s, e in zip(starts, ends, strict=True)])
    buy = None
    if bars.buy_volume is not None:
        # A bucket with any unobserved bar has no observed total: NaN, not a partial sum.
        buy = np.add.reduceat(bars.buy_volume, starts)
    return Bars(
        instrument=bars.instrument,
        timeframe=timeframe.upper(),
        t=bucket[starts],
        open=bars.open[starts],
        high=np.maximum.reduceat(bars.high, starts),
        low=np.minimum.reduceat(bars.low, starts),
        close=bars.close[ends - 1],
        volume=np.add.reduceat(bars.volume, starts),
        spread=spread,
        source=bars.source,
        series=bars.series,
        meta={**bars.meta, "resampled_from": bars.timeframe},
        buy_volume=buy,
    )


def align_closed(htf: Bars, ltf: Bars) -> np.ndarray:
    """For each lower-timeframe bar, the index of the last *closed* higher bar.

    A higher bar opening at T with step S is usable only from the lower bar
    whose close time (t + s) is at or after T + S. -1 means none is closed yet.
    """
    ltf_close = ltf.t + ltf.step
    htf_close = htf.t + htf.step
    return np.searchsorted(htf_close, ltf_close, side="right") - 1


def synthetic_walk(
    n: int,
    *,
    seed: int,
    instrument: str = "SYNTH",
    timeframe: str = "H1",
    start: int = 1_704_067_200,
    price: float = 100.0,
    vol: float = 0.002,
    drift: float = 0.0,
) -> Bars:
    """A geometric random walk. Labelled ``series="synthetic"`` everywhere.

    Used by tests and offline demos. It is not market data and the engine
    tags every result computed on it with the series label.
    """
    rng = np.random.default_rng(seed)
    step = timeframe_seconds(timeframe)
    rets = rng.normal(drift, vol, n)
    close = price * np.exp(np.cumsum(rets))
    open_ = np.concatenate(([price], close[:-1]))
    wiggle = np.abs(rng.normal(0, vol / 2, n)) * close
    high = np.maximum(open_, close) + wiggle
    low = np.minimum(open_, close) - np.abs(rng.normal(0, vol / 2, n)) * close
    volume = rng.gamma(2.0, 500.0, n)
    return Bars(
        instrument=instrument,
        timeframe=timeframe,
        t=start + step * np.arange(n),
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=volume,
        spread=np.full(n, close.mean() * 0.0001),
        source="synthetic_generator",
        series="synthetic",
        meta={"seed": seed, "generator": "synthetic_walk"},
    )


def dataset_label(bars: Bars) -> str:
    """``dataset_id@version`` for stored data, ``adhoc@<content hash>`` otherwise."""
    dataset_id = bars.meta.get("dataset_id", "adhoc")
    version = bars.meta.get("dataset_version") or bars.content_hash()[:20]
    return f"{dataset_id}@{version}"
