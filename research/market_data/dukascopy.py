"""Historical Dukascopy `.bi5` candle files.

The layout follows the public archive used by Foxtrader:
`/datafeed/{SYMBOL}/{YEAR}/{MONTH_0}/{DAY}/BID_candles_min_1.bi5`.

Completed files are LZMA-compressed 24-byte records. This module does not
call `jetta.dukascopy.com` (that host challenges non-browser clients) and it
does not invent candles when a download fails.
"""

from __future__ import annotations

import lzma
import struct
from dataclasses import dataclass
from datetime import date

import httpx

ARCHIVE_ORIGIN = "https://datafeed.dukascopy.com"
RECORD_SIZE = 24

INSTRUMENTS: dict[str, dict[str, int | str]] = {
    "EURUSD": {"path": "EURUSD", "point": 100_000, "digits": 5},
    "GBPUSD": {"path": "GBPUSD", "point": 100_000, "digits": 5},
    "USDJPY": {"path": "USDJPY", "point": 1_000, "digits": 3},
    "XAUUSD": {"path": "XAUUSD", "point": 1_000, "digits": 2},
    "XAGUSD": {"path": "XAGUSD", "point": 1_000, "digits": 3},
}


class DukascopyError(RuntimeError):
    """The archive did not return usable historical bytes."""


@dataclass(frozen=True)
class HistoricalCandle:
    time_sec: int
    open: float
    high: float
    low: float
    close: float
    source: str = "dukascopy"
    series: str = "historical"


def day_path(symbol: str, day: date) -> str:
    spec = INSTRUMENTS.get(symbol.upper())
    if spec is None:
        raise DukascopyError(f"{symbol} is not in the Dukascopy allowlist")
    month0 = day.month - 1
    return (
        f"/datafeed/{spec['path']}/{day.year}/{month0:02d}/{day.day:02d}/"
        "BID_candles_min_1.bi5"
    )


def decompress_bi5(payload: bytes) -> bytes:
    if not payload:
        raise DukascopyError("Dukascopy file was empty")
    try:
        return lzma.decompress(payload, format=lzma.FORMAT_ALONE)
    except lzma.LZMAError as exc:
        raise DukascopyError("Dukascopy file was not LZMA") from exc


def decode_bi5_candles(
    decompressed: bytes,
    start_sec: int,
    point: int,
    digits: int,
) -> list[HistoricalCandle]:
    if point <= 0:
        raise DukascopyError("point value must be positive")
    count = len(decompressed) // RECORD_SIZE
    candles: list[HistoricalCandle] = []
    for index in range(count):
        offset = index * RECORD_SIZE
        shift, open_raw, close_raw, low_raw, high_raw, _volume = struct.unpack_from(
            ">6i",
            decompressed,
            offset,
        )
        if shift < 0 or open_raw <= 0 or close_raw <= 0 or low_raw <= 0 or high_raw <= 0:
            continue
        if high_raw < low_raw:
            continue
        factor = 10**digits
        open_ = round(open_raw / point, digits)
        high = round(high_raw / point, digits)
        low = round(low_raw / point, digits)
        close = round(close_raw / point, digits)
        # Re-round via the factor so binary float noise does not leak.
        open_, high, low, close = (
            round(value * factor) / factor for value in (open_, high, low, close)
        )
        if high < low:
            continue
        candles.append(
            HistoricalCandle(
                time_sec=start_sec + shift,
                open=open_,
                high=high,
                low=low,
                close=close,
            )
        )
    return candles


async def fetch_day(
    symbol: str,
    day: date,
    client: httpx.AsyncClient,
) -> list[HistoricalCandle]:
    path = day_path(symbol, day)  # raises DukascopyError for a symbol outside the allowlist
    spec = INSTRUMENTS[symbol.upper()]
    try:
        response = await client.get(f"{ARCHIVE_ORIGIN}{path}")
    except httpx.HTTPError as exc:
        raise DukascopyError("Dukascopy archive did not answer") from exc
    if response.status_code == 404:
        return []
    if response.status_code != 200:
        raise DukascopyError(f"Dukascopy archive returned {response.status_code}")
    if not response.content:
        return []
    raw = decompress_bi5(response.content)
    return decode_bi5_candles(raw, _day_start(day), int(spec["point"]), int(spec["digits"]))


def _day_start(day: date) -> int:
    from datetime import datetime, timezone

    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())
