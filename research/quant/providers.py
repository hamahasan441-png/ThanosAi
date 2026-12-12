"""Market data providers behind one interface.

A provider turns a request (instrument mapping, timeframe, UTC range) into
bounded chunks, fetches one chunk at a time, and parses the raw bytes. It
never fills, repairs or derives data: a missing day stays missing, a row
that cannot be parsed is counted, and bid/ask or ticks are never made up
from candles. Acquisition, storage and quality live elsewhere.

Implemented providers:

- ``dukascopy``: public ``.bi5`` archive, BID minute candles, FX and metals.
- ``dukascopy_ticks``: the same archive's hourly tick files (ask and bid
  quotes), aggregated to BID minute bars with the spread measured at each
  minute's first quote. The raw tick files are kept as acquired.
- ``binance``: public spot klines (``data-api.binance.vision``), trade OHLCV.
- ``kraken``: public OHLC of Kraken's spot FX pairs (``api.kraken.com``), trade
  OHLCV, only the most recent 720 bars of each interval (M27).
- ``mt5_export``: an operator-exported MetaTrader 5 history file read from
  ``THANOS_QUANT_IMPORT_PATH``. Times are broker server time, so the caller
  must give the UTC offset; nothing is guessed. There is no MT5 terminal or
  broker connection here.
"""

from __future__ import annotations

import csv
import io
import json
import lzma
import math
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from research.discovery.bars import timeframe_seconds
from research.discovery.datasets import decode_bi5_bars
from research.market_data.dukascopy import (
    ARCHIVE_ORIGIN,
    TICK_RECORD_SIZE,
    day_path,
    decode_bi5_ticks,
    tick_path,
)
from research.market_data.dukascopy import INSTRUMENTS as DUKA
from research.quant.instruments import ProviderSymbol

PARSER_VERSION = "11.1"
CAPABILITY_STATES = (
    "available",
    "partially_available",
    "unavailable",
    "not_configured",
    "rate_limited",
    "unverified",
)
DATA_TYPES = (
    "ohlcv_candles",
    "bid_ask_observations",
    "spread_observations",
    "tick_data",
    "trade_count",
    "taker_buy_volume",
    "instrument_metadata",
    "session_metadata",
)
MAX_FILE_BYTES = 256 * 1024 * 1024


class ProviderError(ValueError):
    pass


@dataclass(frozen=True)
class Chunk:
    seq: int
    start: int  # UTC epoch seconds, inclusive
    end: int  # exclusive
    key: str


@dataclass
class FetchResult:
    # ok | no_data | rate_limited | failed | invalid
    status: str
    payload: bytes = b""
    http_status: int | None = None
    reason: str = ""
    retry_after_s: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Parsed:
    t: list[int] = field(default_factory=list)
    open: list[float] = field(default_factory=list)
    high: list[float] = field(default_factory=list)
    low: list[float] = field(default_factory=list)
    close: list[float] = field(default_factory=list)
    volume: list[float] = field(default_factory=list)
    spread: list[float] | None = None
    # Taker-buy base volume (Binance kline field 9); None when the source has none.
    buy_volume: list[float] | None = None
    invalid: int = 0
    invalid_samples: list[str] = field(default_factory=list)
    out_of_range: int = 0
    notes: list[str] = field(default_factory=list)

    def bad(self, sample: str) -> None:
        self.invalid += 1
        if len(self.invalid_samples) < 5:
            self.invalid_samples.append(sample[:120])


@dataclass(frozen=True)
class RequestOptions:
    """Provider-specific inputs. Only ``mt5_export`` uses them."""

    file: str | None = None
    utc_offset_hours: float | None = None
    digits: int | None = None


class Provider(ABC):
    id = ""
    name = ""
    asset_classes: tuple[str, ...] = ()
    data_types: tuple[str, ...] = ()
    timeframes: tuple[str, ...] = ()
    authentication = "none"
    network_hosts: tuple[str, ...] = ()
    # Seconds between requests, retries per chunk, base backoff.
    pace_s = 1.0
    retries = 3
    backoff_s = 2.0
    max_days = 400
    coverage = ""
    rate_limit = ""
    notes = ""
    # Live feeds (M19). A followable provider fetches only ranges that end on
    # ``feed_align_s`` (0: the timeframe) at least ``feed_settle_s`` ago, so a
    # file or bar that is still being written is never read as final.
    followable = False
    feed_align_s = 0
    feed_settle_s = 60

    def configured(self) -> tuple[bool, str]:
        return True, ""

    def info(self) -> dict[str, Any]:
        ok, why = self.configured()
        return {
            "provider_id": self.id,
            "name": self.name,
            "asset_classes": list(self.asset_classes),
            "data_types": list(self.data_types),
            "timeframes": list(self.timeframes),
            "historical_coverage": self.coverage,
            "authentication": self.authentication,
            "rate_limit": self.rate_limit,
            "network_hosts": list(self.network_hosts),
            "configured": ok,
            "configuration_note": why,
            "parser_version": PARSER_VERSION,
            "notes": self.notes,
            "followable": self.followable,
        }

    @abstractmethod
    def chunks(
        self, mapping: ProviderSymbol, timeframe: str, start: int, end: int, opts: RequestOptions
    ) -> list[Chunk]: ...

    @abstractmethod
    def fetch(
        self,
        client: httpx.Client,
        mapping: ProviderSymbol,
        timeframe: str,
        chunk: Chunk,
        opts: RequestOptions,
    ) -> FetchResult: ...

    @abstractmethod
    def parse(
        self,
        payload: bytes,
        mapping: ProviderSymbol,
        timeframe: str,
        chunk: Chunk,
        opts: RequestOptions,
    ) -> Parsed: ...


def _http(client: httpx.Client, url: str) -> FetchResult:
    try:
        r = client.get(url)
    except httpx.TimeoutException as exc:
        return FetchResult("failed", reason=f"timeout: {type(exc).__name__}")
    except httpx.HTTPError as exc:
        return FetchResult("failed", reason=f"network: {type(exc).__name__}")
    meta = {
        k: r.headers[k]
        for k in ("content-type", "x-mbx-used-weight-1m", "retry-after", "content-length")
        if k in r.headers
    }
    if r.status_code in (429, 418):
        retry = r.headers.get("retry-after")
        try:
            after = float(retry) if retry else None
        except ValueError:
            after = None
        return FetchResult(
            "rate_limited",
            http_status=r.status_code,
            reason=f"HTTP {r.status_code}",
            retry_after_s=after,
            meta=meta,
        )
    if r.status_code == 404:
        return FetchResult("no_data", http_status=404, reason="not in archive", meta=meta)
    if r.status_code >= 500:
        return FetchResult(
            "failed", http_status=r.status_code, reason=f"HTTP {r.status_code}", meta=meta
        )
    if r.status_code != 200:
        return FetchResult(
            "invalid", http_status=r.status_code, reason=f"HTTP {r.status_code}", meta=meta
        )
    return FetchResult("ok", r.content, 200, meta=meta)


def _days(start: int, end: int) -> list[tuple[int, int, str]]:
    day = datetime.fromtimestamp(start, tz=timezone.utc).date()
    out = []
    while True:
        a = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())
        if a >= end:
            break
        out.append((max(a, start), min(a + 86400, end), day.isoformat()))
        day += timedelta(days=1)
    return out


class DukascopyProvider(Provider):
    id = "dukascopy"
    name = "Dukascopy historical archive"
    asset_classes = ("forex", "precious_metal")
    data_types = ("ohlcv_candles",)
    timeframes = ("M1",)
    network_hosts = ("datafeed.dukascopy.com",)
    pace_s = 1.0
    coverage = "multi-year minute history per allowlisted symbol; exact first day varies"
    rate_limit = (
        "undocumented; answers HTTP 429 and drops connections under load. One request per "
        "second by default."
    )
    notes = "BID side only. No ask, no spread, no ticks are acquired here."
    # Not followable (day files), but a bounded extension feed may read settled
    # history: a day file is final only once that UTC day has ended.
    feed_align_s = 86_400
    feed_settle_s = 86_400

    def chunks(self, mapping, timeframe, start, end, opts):  # type: ignore[no-untyped-def]
        if mapping.symbol not in DUKA:
            raise ProviderError(f"{mapping.symbol} is not in the Dukascopy allowlist")
        return [Chunk(i, a, b, key) for i, (a, b, key) in enumerate(_days(start, end))]

    def fetch(self, client, mapping, timeframe, chunk, opts):  # type: ignore[no-untyped-def]
        day = datetime.fromisoformat(chunk.key).date()
        res = _http(client, f"{ARCHIVE_ORIGIN}{day_path(mapping.symbol, day)}")
        if res.status == "ok" and not res.payload:
            return FetchResult("no_data", http_status=200, reason="empty file", meta=res.meta)
        return res

    def parse(self, payload, mapping, timeframe, chunk, opts):  # type: ignore[no-untyped-def]
        out = Parsed()
        day_start = chunk.start - chunk.start % 86400
        try:
            bars = decode_bi5_bars(
                payload,
                instrument=mapping.symbol,
                day_start=day_start,
                point=int(DUKA[mapping.symbol]["point"]),
            )
        except (lzma.LZMAError, ValueError, EOFError) as exc:
            raise ProviderError(f"undecodable .bi5: {type(exc).__name__}") from exc
        tail = len(lzma.decompress(payload, format=lzma.FORMAT_ALONE)) % 24
        if tail:
            out.bad(f"{tail} trailing bytes after the last 24-byte record")
        keep = (bars.t >= chunk.start) & (bars.t < chunk.end)
        out.out_of_range = int((~keep).sum())
        out.t = bars.t[keep].tolist()
        for name in ("open", "high", "low", "close", "volume"):
            setattr(out, name, getattr(bars, name)[keep].tolist())
        return out


def _hours(start: int, end: int) -> list[tuple[int, int, str]]:
    a = start - start % 3600
    out = []
    while a < end:
        key = datetime.fromtimestamp(a, tz=timezone.utc).strftime("%Y-%m-%dT%H:00Z")
        out.append((max(a, start), min(a + 3600, end), key))
        a += 3600
    return out


def ticks_to_minutes(ms: np.ndarray, ask: np.ndarray, bid: np.ndarray) -> dict[str, np.ndarray]:
    """BID minute bars from quotes in time order.

    open/high/low/close are the minute's first, highest, lowest and last bid;
    ``spread`` is ask minus bid at the minute's first quote (the quote a fill
    at the bar's open would meet); ``volume`` is the number of quotes. A minute
    without a quote has no bar.
    """
    if len(ms) == 0:
        empty = np.array([], dtype=np.float64)
        return {"t": np.array([], dtype=np.int64), "open": empty, "high": empty,
                "low": empty, "close": empty, "volume": empty, "spread": empty}
    order = np.argsort(ms, kind="stable")
    ms, ask, bid = ms[order], ask[order], bid[order]
    minute = ms // 60_000
    starts = np.flatnonzero(np.r_[True, minute[1:] != minute[:-1]])
    ends = np.r_[starts[1:], len(ms)]
    return {
        "t": (minute[starts] * 60).astype(np.int64),
        "open": bid[starts],
        "high": np.maximum.reduceat(bid, starts),
        "low": np.minimum.reduceat(bid, starts),
        "close": bid[ends - 1],
        "volume": (ends - starts).astype(np.float64),
        "spread": ask[starts] - bid[starts],
    }


class DukascopyTicksProvider(Provider):
    id = "dukascopy_ticks"
    name = "Dukascopy tick archive (bid and ask)"
    asset_classes = ("forex", "precious_metal")
    data_types = ("ohlcv_candles", "bid_ask_observations", "spread_observations", "tick_data")
    timeframes = ("M1",)
    network_hosts = ("datafeed.dukascopy.com",)
    pace_s = 1.0
    # 24 requests a day at one per second: a month is about 12 minutes of fetching.
    max_days = 31
    # One file per UTC hour. An hour is read one hour after it ends, so a file
    # the archive has not published yet is not recorded as an empty hour.
    followable = True
    feed_align_s = 3600
    feed_settle_s = 3600
    coverage = "multi-year tick history per allowlisted symbol; one file per UTC hour"
    rate_limit = (
        "undocumented; answers HTTP 429 or 503 under load. One request per second by default."
    )
    notes = (
        "Real ask and bid quotes. Bars are BID-side; spread is ask minus bid at each minute's "
        "first quote; volume is the number of quotes in the minute. An hour without quotes "
        "(weekends, holidays) is an empty file and produces no bars."
    )

    def chunks(self, mapping, timeframe, start, end, opts):  # type: ignore[no-untyped-def]
        if mapping.symbol not in DUKA:
            raise ProviderError(f"{mapping.symbol} is not in the Dukascopy allowlist")
        return [Chunk(i, a, b, key) for i, (a, b, key) in enumerate(_hours(start, end))]

    def fetch(self, client, mapping, timeframe, chunk, opts):  # type: ignore[no-untyped-def]
        hour = datetime.fromtimestamp(chunk.start - chunk.start % 3600, tz=timezone.utc)
        res = _http(client, f"{ARCHIVE_ORIGIN}{tick_path(mapping.symbol, hour)}")
        if res.status == "ok" and not res.payload:
            return FetchResult("no_data", http_status=200, reason="empty file", meta=res.meta)
        return res

    def parse(self, payload, mapping, timeframe, chunk, opts):  # type: ignore[no-untyped-def]
        out = Parsed()
        hour_start = chunk.start - chunk.start % 3600
        try:
            raw = lzma.decompress(payload, format=lzma.FORMAT_ALONE)
        except (lzma.LZMAError, EOFError) as exc:
            raise ProviderError(f"undecodable .bi5: {type(exc).__name__}") from exc
        ticks = decode_bi5_ticks(raw, hour_start, int(DUKA[mapping.symbol]["point"]))
        if ticks.trailing_bytes:
            out.bad(f"{ticks.trailing_bytes} trailing bytes after the last "
                    f"{TICK_RECORD_SIZE}-byte record")
        for _ in range(ticks.invalid):
            out.bad("tick outside the hour, non-positive price, or ask below bid")
        bars = ticks_to_minutes(ticks.ms, ticks.ask, ticks.bid)
        keep = (bars["t"] >= chunk.start) & (bars["t"] < chunk.end)
        out.out_of_range = int((~keep).sum())
        out.t = bars["t"][keep].tolist()
        digits = int(DUKA[mapping.symbol]["digits"])
        for name in ("open", "high", "low", "close", "spread"):
            # Prices are integer points; rounding removes binary float noise only.
            setattr(out, name, np.round(bars[name][keep], digits).tolist())
        out.volume = bars["volume"][keep].tolist()
        out.notes.append(f"{len(ticks.ms)} quotes")
        return out


_BINANCE_INTERVAL = {
    "M1": "1m",
    "M5": "5m",
    "M15": "15m",
    "M30": "30m",
    "H1": "1h",
    "H4": "4h",
    "D1": "1d",
}
BINANCE_ORIGIN = "https://data-api.binance.vision"


class BinanceProvider(Provider):
    id = "binance"
    name = "Binance public spot klines"
    asset_classes = ("crypto",)
    data_types = ("ohlcv_candles", "trade_count", "taker_buy_volume")
    timeframes = tuple(_BINANCE_INTERVAL)
    network_hosts = ("data-api.binance.vision",)
    pace_s = 0.3
    max_days = 3 * 366
    # A kline is final when its interval ends; the minute of settle time also
    # covers clock skew between this device and Binance.
    followable = True
    feed_settle_s = 60
    coverage = "from each symbol's listing (BTCUSDT and ETHUSDT: August 2017)"
    rate_limit = (
        "request weight per minute (header x-mbx-used-weight-1m); HTTP 429 with Retry-After, "
        "HTTP 418 after repeated violations"
    )
    notes = "Trade prices (last trade OHLC). No bid/ask, spread or tick data from this endpoint."
    PER_REQUEST = 1000

    def chunks(self, mapping, timeframe, start, end, opts):  # type: ignore[no-untyped-def]
        step = timeframe_seconds(timeframe)
        span = step * self.PER_REQUEST
        first = start - start % step
        out, a, i = [], first, 0
        while a < end:
            b = min(a + span, end)
            out.append(Chunk(i, a, b, f"{a}-{b}"))
            a, i = b, i + 1
        return out

    def fetch(self, client, mapping, timeframe, chunk, opts):  # type: ignore[no-untyped-def]
        url = (
            f"{BINANCE_ORIGIN}/api/v3/klines?symbol={mapping.symbol}"
            f"&interval={_BINANCE_INTERVAL[timeframe]}&startTime={chunk.start * 1000}"
            f"&endTime={chunk.end * 1000 - 1}&limit={self.PER_REQUEST}"
        )
        res = _http(client, url)
        if res.status == "ok" and res.payload.strip() == b"[]":
            return FetchResult(
                "no_data", http_status=200, reason="no klines in range", meta=res.meta
            )
        return res

    def parse(self, payload, mapping, timeframe, chunk, opts):  # type: ignore[no-untyped-def]
        out = Parsed()
        try:
            rows = json.loads(payload)
        except ValueError as exc:
            raise ProviderError("kline response is not JSON") from exc
        if not isinstance(rows, list):
            raise ProviderError("kline response is not a list")
        trades = 0
        buys: list[float] = []
        for row in rows:
            try:
                t = int(row[0]) // 1000
                vals = [float(row[k]) for k in (1, 2, 3, 4, 5)]
                trades += int(row[8])
            except (TypeError, ValueError, IndexError):
                out.bad(json.dumps(row)[:120])
                continue
            if not all(math.isfinite(v) for v in vals):
                out.bad(json.dumps(row)[:120])
                continue
            if not chunk.start <= t < chunk.end:
                out.out_of_range += 1
                continue
            out.t.append(t)
            for name, v in zip(("open", "high", "low", "close", "volume"), vals, strict=True):
                getattr(out, name).append(v)
            # Field 9 is the taker-buy base volume. A missing or unreadable value is
            # NaN (unobserved), never zero; quality flags values outside [0, volume].
            try:
                buy = float(row[9])
            except (TypeError, ValueError, IndexError):
                buy = float("nan")
            buys.append(buy if math.isfinite(buy) else float("nan"))
        out.buy_volume = buys
        out.notes.append(f"trades={trades}")
        return out


_KRAKEN_INTERVAL = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
KRAKEN_ORIGIN = "https://api.kraken.com"
# Kraken's OHLC endpoint returns at most this many of the most recent bars;
# older bars are not served at all, so no range before them can be acquired.
KRAKEN_WINDOW = 720


class KrakenProvider(Provider):
    id = "kraken"
    name = "Kraken public OHLC (spot FX pairs)"
    asset_classes = ("forex",)
    data_types = ("ohlcv_candles", "trade_count")
    timeframes = tuple(_KRAKEN_INTERVAL)
    network_hosts = ("api.kraken.com",)
    pace_s = 1.5
    followable = True
    feed_settle_s = 60
    coverage = (
        f"only the most recent {KRAKEN_WINDOW} bars of each interval (H1: about 30 days); "
        "older history is not served"
    )
    rate_limit = (
        "public endpoints, about one call per second; a rate limit answers HTTP 429 or an "
        "'EAPI:Rate limit exceeded' error body"
    )
    notes = (
        "Trade prices on Kraken spot (last-trade OHLC, base-currency volume, trade count). "
        "No bid/ask or spread. Bars with no trades and the uncommitted current bar are not "
        "stored. NZDUSD is not listed on Kraken."
    )

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock

    def oldest_start(self, timeframe: str) -> int:
        """The first bar open still inside Kraken's window (one bar of margin)."""
        step = timeframe_seconds(timeframe)
        now = int(self._clock())
        return now - now % step - (KRAKEN_WINDOW - 1) * step

    def chunks(self, mapping, timeframe, start, end, opts):  # type: ignore[no-untyped-def]
        if timeframe not in _KRAKEN_INTERVAL:
            raise ProviderError(f"Kraken has no {timeframe} interval")
        step = timeframe_seconds(timeframe)
        first = start - start % step
        oldest = self.oldest_start(timeframe)
        if first < oldest:
            when = datetime.fromtimestamp(oldest, tz=timezone.utc).isoformat()
            raise ProviderError(
                f"Kraken serves only the most recent {KRAKEN_WINDOW} {timeframe} bars "
                f"(from {when}); the requested start is older"
            )
        return [Chunk(0, first, end, f"{first}-{end}")]

    def fetch(self, client, mapping, timeframe, chunk, opts):  # type: ignore[no-untyped-def]
        url = (
            f"{KRAKEN_ORIGIN}/0/public/OHLC?pair={mapping.symbol}"
            f"&interval={_KRAKEN_INTERVAL[timeframe]}&since={chunk.start - 1}"
        )
        res = _http(client, url)
        if res.status != "ok":
            return res
        try:
            body = json.loads(res.payload)
        except ValueError:
            return FetchResult(
                "invalid", http_status=200, reason="response is not JSON", meta=res.meta
            )
        errors = body.get("error") if isinstance(body, dict) else None
        if errors:
            text = "; ".join(str(e) for e in errors)[:200]
            if any("Rate limit" in str(e) or "Too many requests" in str(e) for e in errors):
                return FetchResult("rate_limited", http_status=200, reason=text, meta=res.meta)
            if any(str(e).startswith("EService:") for e in errors):
                return FetchResult("failed", http_status=200, reason=text, meta=res.meta)
            return FetchResult("invalid", http_status=200, reason=text, meta=res.meta)
        rows = _kraken_rows(body)
        if rows is None:
            return FetchResult("invalid", http_status=200, reason="no OHLC result", meta=res.meta)
        if not any(chunk.start <= _row_time(r) < chunk.end for r in rows):
            return FetchResult("no_data", http_status=200, reason="no bars in range", meta=res.meta)
        return res

    def parse(self, payload, mapping, timeframe, chunk, opts):  # type: ignore[no-untyped-def]
        out = Parsed()
        try:
            body = json.loads(payload)
        except ValueError as exc:
            raise ProviderError("OHLC response is not JSON") from exc
        rows = _kraken_rows(body)
        if rows is None:
            raise ProviderError("OHLC response has no result")
        try:
            last = int(body["result"]["last"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("OHLC response has no 'last' cursor") from exc
        step = timeframe_seconds(timeframe)
        trades = no_trade = uncommitted = 0
        for row in rows:
            try:
                t = int(row[0])
                vals = [float(row[k]) for k in (1, 2, 3, 4, 6)]
                count = int(row[7])
            except (TypeError, ValueError, IndexError):
                out.bad(json.dumps(row)[:120])
                continue
            if t > last:
                # Kraken's newest entry is the current, not yet committed bar.
                uncommitted += 1
                continue
            if not all(math.isfinite(v) for v in vals) or t % step:
                out.bad(json.dumps(row)[:120])
                continue
            if not chunk.start <= t < chunk.end:
                out.out_of_range += 1
                continue
            if count == 0:
                # A bar with no trade repeats the last price; it is not an observation.
                no_trade += 1
                continue
            trades += count
            out.t.append(t)
            for name, v in zip(("open", "high", "low", "close", "volume"), vals, strict=True):
                getattr(out, name).append(v)
        out.notes.append(f"trades={trades}")
        out.notes.append(f"no_trade_bars_not_stored={no_trade}")
        out.notes.append(f"uncommitted_bars_not_stored={uncommitted}")
        return out


def _kraken_rows(body: Any) -> list[Any] | None:
    result = body.get("result") if isinstance(body, dict) else None
    if not isinstance(result, dict):
        return None
    keys = [k for k in result if k != "last"]
    if len(keys) != 1 or not isinstance(result[keys[0]], list):
        return None
    return result[keys[0]]


def _row_time(row: Any) -> int:
    try:
        return int(row[0])
    except (TypeError, ValueError, IndexError):
        return -1


class Mt5ExportProvider(Provider):
    id = "mt5_export"
    name = "MetaTrader 5 history export (file import)"
    asset_classes = ("forex", "precious_metal", "index", "commodity")
    data_types = ("ohlcv_candles", "spread_observations")
    timeframes = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
    authentication = "none; reads files an operator placed under THANOS_QUANT_IMPORT_PATH"
    pace_s = 0.0
    retries = 0
    max_days = 3660
    coverage = "whatever the exported file contains"
    rate_limit = "not applicable (local file)"
    notes = (
        "Tab-separated <DATE> <TIME> <OPEN> <HIGH> <LOW> <CLOSE> <TICKVOL> <VOL> <SPREAD> as "
        "written by the MT5 terminal. Times are broker server time and are shifted by the "
        "declared utc_offset_hours. Spread is the terminal's per-bar value in points. "
        "No terminal or broker connection exists in this build."
    )

    def __init__(self, root: str | None) -> None:
        self.root = Path(root).resolve() if root else None

    def configured(self) -> tuple[bool, str]:
        if self.root is None:
            return False, "THANOS_QUANT_IMPORT_PATH is not set"
        if not self.root.is_dir():
            return False, "THANOS_QUANT_IMPORT_PATH is not a directory"
        return True, ""

    def _path(self, name: str | None) -> Path:
        ok, why = self.configured()
        if not ok or self.root is None:
            raise ProviderError(why)
        if not name or "/" in name or "\\" in name or name.startswith("."):
            raise ProviderError("file must be a plain file name inside the import directory")
        path = (self.root / name).resolve()
        if path.parent != self.root or path.is_symlink() or not path.is_file():
            raise ProviderError(f"{name} is not a regular file in the import directory")
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ProviderError("file is larger than 256 MiB")
        return path

    def chunks(self, mapping, timeframe, start, end, opts):  # type: ignore[no-untyped-def]
        self._path(opts.file)
        if opts.utc_offset_hours is None or not -14 <= opts.utc_offset_hours <= 14:
            raise ProviderError("utc_offset_hours is required for MT5 exports (broker server time)")
        if opts.digits is None or not 0 <= opts.digits <= 8:
            raise ProviderError("digits (0..8) is required to convert the spread column")
        return [Chunk(0, start, end, f"file:{opts.file}")]

    def fetch(self, client, mapping, timeframe, chunk, opts):  # type: ignore[no-untyped-def]
        path = self._path(opts.file)
        data = path.read_bytes()
        return FetchResult("ok", data, None, meta={"file": path.name, "bytes": len(data)})

    def parse(self, payload, mapping, timeframe, chunk, opts):  # type: ignore[no-untyped-def]
        out = Parsed(spread=[])
        text = (
            payload.decode("utf-16")
            if payload[:2] in (b"\xff\xfe", b"\xfe\xff")
            else payload.decode("utf-8-sig")
        )
        reader = csv.reader(io.StringIO(text), delimiter="\t")
        header = [h.strip().upper() for h in next(reader, [])]
        need = ["<DATE>", "<OPEN>", "<HIGH>", "<LOW>", "<CLOSE>"]
        if not all(h in header for h in need):
            raise ProviderError(f"MT5 export header must contain {need}")
        col = {h: i for i, h in enumerate(header)}
        offset = int(round(float(opts.utc_offset_hours or 0) * 3600))
        point = 10.0 ** -(opts.digits or 0)
        for row in reader:
            if not row or not any(cell.strip() for cell in row):
                continue
            try:
                stamp = row[col["<DATE>"]].strip()
                clock = row[col["<TIME>"]].strip() if "<TIME>" in col else "00:00:00"
                local = datetime.strptime(f"{stamp} {clock}", "%Y.%m.%d %H:%M:%S")
                t = int(local.replace(tzinfo=timezone.utc).timestamp()) - offset
                vals = [float(row[col[k]]) for k in ("<OPEN>", "<HIGH>", "<LOW>", "<CLOSE>")]
                vol = float(row[col["<TICKVOL>"]]) if "<TICKVOL>" in col else 0.0
                spr = float(row[col["<SPREAD>"]]) * point if "<SPREAD>" in col else float("nan")
            except (ValueError, IndexError, KeyError):
                out.bad("\t".join(row))
                continue
            if not chunk.start <= t < chunk.end:
                out.out_of_range += 1
                continue
            out.t.append(t)
            for name, v in zip(("open", "high", "low", "close"), vals, strict=True):
                getattr(out, name).append(v)
            out.volume.append(vol)
            assert out.spread is not None
            out.spread.append(spr)
        if out.spread is not None and (not out.spread or all(np.isnan(out.spread))):
            out.spread = None
            out.notes.append("no <SPREAD> column; spread observations unavailable")
        out.notes.append(f"utc_offset_hours={opts.utc_offset_hours}; digits={opts.digits}")
        return out


def default_providers(import_root: str | None = None) -> dict[str, Provider]:
    return {
        p.id: p
        for p in (
            DukascopyProvider(),
            DukascopyTicksProvider(),
            BinanceProvider(),
            KrakenProvider(),
            Mt5ExportProvider(import_root),
        )
    }


def default_client() -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(30.0, connect=10.0),
        follow_redirects=False,
        headers={"User-Agent": "thanos-quant-research/0.11"},
    )


ClientFactory = Callable[[], httpx.Client]
