"""ECB euro foreign exchange reference rates, for cross-checks only (M27).

The ECB publishes one reference rate per currency and working day, set at
about 14:15 Frankfurt time (``EXR/D.{CUR}.EUR.SP00.A``, keyless SDMX API).
One number per day has no open, high or low, so these rates are never
stored as bars or used as research data. They are used only to check that
another source's prices sit where the ECB saw the market that day.

A USD pair other than EURUSD is derived from two EUR fixings (for example
USDJPY = JPY per EUR / USD per EUR). That is labelled as derived; it adds
the rounding of both fixings (four or five significant digits).
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx

ECB_ORIGIN = "https://data-api.ecb.europa.eu"
ECB_HOST = "data-api.ecb.europa.eu"
CURRENCIES = ("USD", "JPY", "GBP", "CHF", "AUD", "CAD", "NZD")
FIXING_ZONE = "Europe/Berlin"
FIXING_MINUTE = 14 * 60 + 15
MAX_DAYS = 400

# symbol -> (numerator currency per EUR, denominator currency per EUR); the
# pair's price is numerator / denominator. "EUR" stands for 1.
_PAIRS = {
    "EURUSD": ("USD", "EUR"),
    "GBPUSD": ("USD", "GBP"),
    "AUDUSD": ("USD", "AUD"),
    "NZDUSD": ("USD", "NZD"),
    "USDJPY": ("JPY", "USD"),
    "USDCHF": ("CHF", "USD"),
    "USDCAD": ("CAD", "USD"),
}


class ReferenceRateError(ValueError):
    pass


def supported(symbol: str) -> bool:
    return symbol.upper() in _PAIRS


def url(currencies: tuple[str, ...], start: date, end: date) -> str:
    bad = [c for c in currencies if c not in CURRENCIES]
    if bad or not currencies:
        raise ReferenceRateError(f"unsupported ECB currencies: {bad or 'none'}")
    if end < start or (end - start).days > MAX_DAYS:
        raise ReferenceRateError(f"an ECB range is 0..{MAX_DAYS} days")
    return (
        f"{ECB_ORIGIN}/service/data/EXR/D.{'+'.join(currencies)}.EUR.SP00.A"
        f"?startPeriod={start.isoformat()}&endPeriod={end.isoformat()}&format=csvdata"
    )


def parse_csv(payload: bytes) -> dict[str, dict[str, float]]:
    """``{currency: {YYYY-MM-DD: units per EUR}}``. Rows without a value are skipped."""
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ReferenceRateError("ECB response is not UTF-8 text") from exc
    reader = csv.DictReader(io.StringIO(text))
    need = {"CURRENCY", "CURRENCY_DENOM", "TIME_PERIOD", "OBS_VALUE"}
    if reader.fieldnames is None or not need <= set(reader.fieldnames):
        raise ReferenceRateError("ECB response is not the SDMX CSV layout")
    out: dict[str, dict[str, float]] = {}
    for row in reader:
        if row["CURRENCY_DENOM"] != "EUR" or not row["OBS_VALUE"]:
            continue
        try:
            value = float(row["OBS_VALUE"])
            date.fromisoformat(row["TIME_PERIOD"])
        except ValueError:
            continue
        if value > 0:
            out.setdefault(row["CURRENCY"], {})[row["TIME_PERIOD"]] = value
    return out


def fetch(client: httpx.Client, currencies: tuple[str, ...], start: date, end: date) -> bytes:
    try:
        r = client.get(url(currencies, start, end))
    except httpx.HTTPError as exc:
        raise ReferenceRateError(f"ECB did not answer: {type(exc).__name__}") from exc
    if r.status_code == 404:
        return b""
    if r.status_code != 200:
        raise ReferenceRateError(f"ECB answered HTTP {r.status_code}")
    return r.content


def fixing_time(day: str) -> int:
    """Epoch seconds of 14:15 Frankfurt time on ``day`` (CET or CEST)."""
    d = date.fromisoformat(day)
    local = datetime(d.year, d.month, d.day, tzinfo=ZoneInfo(FIXING_ZONE)) + timedelta(
        minutes=FIXING_MINUTE
    )
    return int(local.astimezone(timezone.utc).timestamp())


def pair_rates(symbol: str, fixings: dict[str, dict[str, float]]) -> dict[str, Any]:
    """The ECB reference price of ``symbol`` per day, and how it was obtained."""
    sym = symbol.upper()
    if sym not in _PAIRS:
        raise ReferenceRateError(f"no ECB reference for {sym}")
    num, den = _PAIRS[sym]
    a = fixings.get(num, {})
    b = {d: 1.0 for d in a} if den == "EUR" else fixings.get(den, {})
    days = sorted(set(a) & set(b))
    method = (
        "ECB reference rate"
        if den == "EUR"
        else f"derived from two ECB fixings ({num} per EUR / {den} per EUR); check only"
    )
    return {
        "symbol": sym,
        "method": method,
        "currencies": [c for c in (num, den) if c != "EUR"],
        "rates": {d: a[d] / b[d] for d in days},
        "fixing": "14:15 Frankfurt time (CET/CEST)",
    }
