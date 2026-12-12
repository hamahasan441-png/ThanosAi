"""Instrument registry and explicit symbol mapping.

A canonical symbol (``XAUUSD``, ``BTCUSDT``) names an instrument inside
THANOS. Each provider has its own symbol, price resolution and side of the
book; nothing assumes they agree. A provider mapping records what that
provider actually serves, so a Dukascopy gold series (bid side, 0.001
resolution) and a broker's gold series are never silently treated as the
same data.

Contract sizes are broker-specific and are recorded only when a source for
them is named. The registry is versioned by a hash of its content so every
dataset can name the metadata it was built against.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

ASSET_CLASSES = ("forex", "precious_metal", "index", "commodity", "crypto", "equity")

# Market-hours conventions used by continuity checks. These are calendars
# of when a market is expected to print, not trading advice.
SESSIONS = {
    "fx_24x5": "Sunday ~17:00 to Friday ~17:00 America/New_York; weekend closed",
    "crypto_24x7": "continuous; a weekend gap is missing data, not a close",
}


class InstrumentError(ValueError):
    pass


@dataclass(frozen=True)
class ProviderSymbol:
    provider_id: str
    symbol: str
    # Smallest price increment in this provider's data (not the broker tick).
    price_increment: float
    price_side: str  # "bid", "trade", "mid" or "unknown"
    timeframes: tuple[str, ...]
    data_types: tuple[str, ...]
    source_note: str = ""


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    asset_class: str
    base: str
    quote: str
    price_precision: int
    tick_size: float
    session: str
    contract_size: float | None = None
    contract_note: str = "broker-specific; not recorded"
    providers: tuple[ProviderSymbol, ...] = field(default_factory=tuple)

    def provider(self, provider_id: str) -> ProviderSymbol | None:
        for p in self.providers:
            if p.provider_id == provider_id:
                return p
        return None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["providers"] = [asdict(p) for p in self.providers]
        timeframes = sorted({tf for p in self.providers for tf in p.timeframes})
        d["supported_timeframes"] = timeframes
        d["data_types"] = sorted({dt for p in self.providers for dt in p.data_types})
        return d


_DUKA_TF = ("M1",)
_DUKA_TYPES = ("ohlcv_candles",)
_BINANCE_TF = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
_BINANCE_TYPES = ("ohlcv_candles", "trade_count", "taker_buy_volume")
_MT5_TF = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
_MT5_TYPES = ("ohlcv_candles", "spread_observations")


def _duka(symbol: str, increment: float) -> ProviderSymbol:
    return ProviderSymbol(
        "dukascopy",
        symbol,
        increment,
        "bid",
        _DUKA_TF,
        _DUKA_TYPES,
        "BID_candles_min_1.bi5; volume is the archive's float tick volume",
    )


def _duka_ticks(symbol: str, increment: float) -> ProviderSymbol:
    return ProviderSymbol(
        "dukascopy_ticks",
        symbol,
        increment,
        "bid",
        ("M1",),
        ("ohlcv_candles", "bid_ask_observations", "spread_observations", "tick_data"),
        "{HH}h_ticks.bi5 quotes; BID bars, spread at each minute's first quote, "
        "volume is the quote count",
    )


def _mt5(symbol: str, increment: float) -> ProviderSymbol:
    return ProviderSymbol(
        "mt5_export",
        symbol,
        increment,
        "bid",
        _MT5_TF,
        _MT5_TYPES,
        "operator-exported MT5 history file; broker symbol suffixes vary (XAUUSD.r, XAUUSDm)",
    )


def _binance(symbol: str) -> ProviderSymbol:
    return ProviderSymbol(
        "binance",
        symbol,
        0.01,
        "trade",
        _BINANCE_TF,
        _BINANCE_TYPES,
        "spot klines; trade prices, no bid/ask; tick 0.01 from exchangeInfo (Dec 2026)",
    )


_KRAKEN_TF = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")


def _kraken(symbol: str, increment: float) -> ProviderSymbol:
    return ProviderSymbol(
        "kraken",
        symbol,
        increment,
        "trade",
        _KRAKEN_TF,
        ("ohlcv_candles", "trade_count"),
        "Kraken spot OHLC; trade prices, no bid/ask; only the last 720 bars per interval; "
        "pair and tick size from AssetPairs (Dec 2026)",
    )


def _fx(symbol: str, name: str, digits: int, providers: tuple[ProviderSymbol, ...]) -> Instrument:
    return Instrument(
        symbol, name, "forex", symbol[:3], symbol[3:], digits, 10.0**-digits, "fx_24x5",
        providers=providers,
    )


INSTRUMENTS: dict[str, Instrument] = {
    i.symbol: i
    for i in (
        Instrument(
            "XAUUSD",
            "Gold / US dollar",
            "precious_metal",
            "XAU",
            "USD",
            3,
            0.001,
            "fx_24x5",
            providers=(
                _duka("XAUUSD", 0.001),
                _duka_ticks("XAUUSD", 0.001),
                _mt5("XAUUSD", 0.01),
            ),
        ),
        Instrument(
            "XAGUSD",
            "Silver / US dollar",
            "precious_metal",
            "XAG",
            "USD",
            3,
            0.001,
            "fx_24x5",
            providers=(
                _duka("XAGUSD", 0.001),
                _duka_ticks("XAGUSD", 0.001),
                _mt5("XAGUSD", 0.001),
            ),
        ),
        Instrument(
            "EURUSD",
            "Euro / US dollar",
            "forex",
            "EUR",
            "USD",
            5,
            0.00001,
            "fx_24x5",
            providers=(
                _duka("EURUSD", 0.00001),
                _duka_ticks("EURUSD", 0.00001),
                _kraken("ZEURZUSD", 0.00001),
                _mt5("EURUSD", 0.00001),
            ),
        ),
        Instrument(
            "GBPUSD",
            "Pound / US dollar",
            "forex",
            "GBP",
            "USD",
            5,
            0.00001,
            "fx_24x5",
            providers=(
                _duka("GBPUSD", 0.00001),
                _duka_ticks("GBPUSD", 0.00001),
                _kraken("ZGBPZUSD", 0.00001),
                _mt5("GBPUSD", 0.00001),
            ),
        ),
        Instrument(
            "USDJPY",
            "US dollar / Yen",
            "forex",
            "USD",
            "JPY",
            3,
            0.001,
            "fx_24x5",
            providers=(
                _duka("USDJPY", 0.001),
                _duka_ticks("USDJPY", 0.001),
                # No Kraken mapping: on 2026-12-12 Kraken's ZUSDZJPY had no trade in 286 of
                # 701 H1 bars and sat a median 96 bp from the ECB reference (CHECKPOINTS
                # CP-041), so its bars do not describe the USDJPY market.
                _mt5("USDJPY", 0.001),
            ),
        ),
        _fx(
            "USDCHF",
            "US dollar / Swiss franc",
            5,
            (_kraken("USDCHF", 0.00001), _mt5("USDCHF", 0.00001)),
        ),
        _fx(
            "AUDUSD",
            "Australian dollar / US dollar",
            5,
            (_kraken("AUDUSD", 0.00001), _mt5("AUDUSD", 0.00001)),
        ),
        _fx(
            "USDCAD",
            "US dollar / Canadian dollar",
            5,
            (_kraken("ZUSDZCAD", 0.00001), _mt5("USDCAD", 0.00001)),
        ),
        Instrument(
            "BTCUSDT",
            "Bitcoin / Tether",
            "crypto",
            "BTC",
            "USDT",
            2,
            0.01,
            "crypto_24x7",
            contract_size=None,
            contract_note="spot; quantity step 0.00001 BTC (exchangeInfo)",
            providers=(_binance("BTCUSDT"),),
        ),
        Instrument(
            "ETHUSDT",
            "Ether / Tether",
            "crypto",
            "ETH",
            "USDT",
            2,
            0.01,
            "crypto_24x7",
            contract_size=None,
            contract_note="spot; quantity step 0.0001 ETH (exchangeInfo)",
            providers=(_binance("ETHUSDT"),),
        ),
    )
}


def metadata_version() -> str:
    body = json.dumps([i.to_dict() for i in INSTRUMENTS.values()], sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


_CLEAN = re.compile(r"[^A-Z0-9]")
# Broker suffixes seen on MT5 symbols; stripped only for mt5_export.
_MT5_SUFFIX = re.compile(r"(\.[A-Z0-9]{1,4}|[MCR]|PRO|ECN|RAW)$")


def normalize(raw: str, provider_id: str | None = None) -> str:
    """Map a provider or user symbol to a canonical symbol, or raise.

    Separators and case are removed (``xau/usd`` -> ``XAUUSD``,
    ``BTC-USDT`` -> ``BTCUSDT``). Broker suffixes are stripped only for
    ``mt5_export``. ``BTCUSD`` is not treated as ``BTCUSDT``: USD and USDT
    are different quote assets.
    """
    if not raw or len(raw) > 32:
        raise InstrumentError("symbol must be 1..32 characters")
    up = raw.strip().upper()
    if provider_id == "mt5_export":
        head = up.split(".")[0]
        candidates = [_CLEAN.sub("", up), _CLEAN.sub("", head)]
        trimmed = _MT5_SUFFIX.sub("", _CLEAN.sub("", head))
        candidates.append(trimmed)
    else:
        candidates = [_CLEAN.sub("", up)]
    for c in candidates:
        if c in INSTRUMENTS:
            return c
    raise InstrumentError(f"{raw!r} is not a registered instrument")


def get(symbol: str) -> Instrument:
    try:
        return INSTRUMENTS[normalize(symbol)]
    except InstrumentError:
        raise InstrumentError(f"unknown instrument {symbol!r}") from None


def provider_symbol(symbol: str, provider_id: str) -> ProviderSymbol:
    inst = get(symbol)
    mapping = inst.provider(provider_id)
    if mapping is None:
        raise InstrumentError(f"{inst.symbol} has no mapping for provider {provider_id}")
    return mapping


def listing() -> list[dict[str, Any]]:
    version = metadata_version()
    return [{**i.to_dict(), "metadata_version": version} for i in INSTRUMENTS.values()]
