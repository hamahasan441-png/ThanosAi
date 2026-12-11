"""M19a: Dukascopy hourly tick files as a provider with a measured spread.

The network is an injected httpx MockTransport carrying synthetic tick files
built with the documented record layout, so nothing here is a live test.
The real-file check is recorded in CHECKPOINTS.md, not asserted here.
"""

from __future__ import annotations

import lzma
import struct
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

from research.discovery.datasets import DatasetStore
from research.market_data.dukascopy import (
    TICK_RECORD_SIZE,
    DukascopyError,
    decode_bi5_ticks,
    tick_path,
)
from research.quant import instruments
from research.quant.acquisition import AcquisitionError, AcquisitionService, provider_state
from research.quant.providers import (
    DukascopyTicksProvider,
    ProviderError,
    _hours,
    default_providers,
    ticks_to_minutes,
)
from research.quant.store import QuantStore

H0 = int(datetime(2024, 1, 2, 10, tzinfo=timezone.utc).timestamp())  # a Tuesday
POINT = 100_000  # EURUSD


def rec(ms: int, ask: float, bid: float, av: float = 1.0, bv: float = 1.0) -> bytes:
    return struct.pack(">3I2f", ms, round(ask * POINT), round(bid * POINT), av, bv)


def bi5(records: list[bytes], tail: bytes = b"") -> bytes:
    return lzma.compress(b"".join(records) + tail, format=lzma.FORMAT_ALONE)


def hour_quotes(hour: int) -> list[bytes]:
    """Two quotes in each of the first three minutes; minute 3 is left empty."""
    base = 1.1 + hour * 0.001
    out = []
    for m in range(3):
        b = base + m * 0.0001
        out.append(rec(m * 60_000 + 500, b + 0.00002 + m * 0.00001, b))
        out.append(rec(m * 60_000 + 30_000, b + 0.00004, b + 0.00003))
    out.append(rec(4 * 60_000, base + 0.0011, base + 0.001))
    return out


# ------------------------------------------------------------------ decoder
def test_decode_ticks_drops_and_counts_impossible_records() -> None:
    raw = b"".join(
        [
            rec(1_000, 1.10002, 1.10000),
            rec(3_600_000, 1.1, 1.1),  # outside the hour
            rec(2_000, 1.09990, 1.10000),  # ask below bid
            struct.pack(">3I2f", 3_000, 0, 110_000, 1.0, 1.0),  # zero ask
            rec(4_000, 1.10010, 1.10005, 2.5, 3.5),
        ]
    ) + b"\x00\x01\x02"
    t = decode_bi5_ticks(raw, H0, POINT)
    assert t.invalid == 3 and t.trailing_bytes == 3
    assert t.ms.tolist() == [H0 * 1000 + 1_000, H0 * 1000 + 4_000]
    assert np.allclose(t.ask, [1.10002, 1.10010]) and np.allclose(t.bid, [1.1, 1.10005])
    assert t.ask_volume.tolist() == [1.0, 2.5] and t.bid_volume.tolist() == [1.0, 3.5]
    assert TICK_RECORD_SIZE == 20
    with pytest.raises(DukascopyError):
        decode_bi5_ticks(raw, H0, 0)


def test_tick_path_uses_zero_based_month_and_allowlist() -> None:
    hour = datetime(2026, 10, 2, 10, tzinfo=timezone.utc)
    assert tick_path("eurusd", hour) == "/datafeed/EURUSD/2026/09/02/10h_ticks.bi5"
    assert tick_path("XAUUSD", datetime(2024, 1, 31, 0, tzinfo=timezone.utc)).endswith(
        "/2024/00/31/00h_ticks.bi5"
    )
    with pytest.raises(DukascopyError):
        tick_path("BTCUSDT", hour)


def test_minute_bars_from_quotes() -> None:
    ms = np.array([65_000, 1_000, 30_000, 61_000, 179_000], dtype=np.int64) + H0 * 1000
    bid = np.array([1.5, 1.0, 1.2, 1.4, 2.0])
    ask = bid + np.array([0.3, 0.1, 0.2, 0.4, 0.5])
    bars = ticks_to_minutes(ms, ask, bid)
    # Minute 0: quotes at 1s and 30s. Minute 1: 61s and 65s. Minute 2: 179s.
    assert bars["t"].tolist() == [H0, H0 + 60, H0 + 120]
    assert bars["open"].tolist() == [1.0, 1.4, 2.0]
    assert bars["high"].tolist() == [1.2, 1.5, 2.0]
    assert bars["low"].tolist() == [1.0, 1.4, 2.0]
    assert bars["close"].tolist() == [1.2, 1.5, 2.0]
    assert bars["volume"].tolist() == [2.0, 2.0, 1.0]
    assert np.allclose(bars["spread"], [0.1, 0.4, 0.5])  # at each minute's first quote
    empty = ticks_to_minutes(np.array([], dtype=np.int64), np.array([]), np.array([]))
    assert all(len(v) == 0 for v in empty.values())


def test_hour_chunks_cover_partial_hours() -> None:
    chunks = _hours(H0 + 1800, H0 + 2 * 3600 + 600)
    assert [(a - H0, b - H0) for a, b, _ in chunks] == [(1800, 3600), (3600, 7200), (7200, 7800)]
    assert chunks[0][2] == "2024-01-02T10:00Z"


def test_parse_keeps_only_the_chunk_range_and_rejects_garbage() -> None:
    p = DukascopyTicksProvider()
    mapping = instruments.provider_symbol("EURUSD", "dukascopy_ticks")
    from research.quant.providers import Chunk, RequestOptions

    full = p.parse(
        bi5(hour_quotes(0)), mapping, "M1", Chunk(0, H0, H0 + 3600, "k"), RequestOptions()
    )
    assert full.t == [H0, H0 + 60, H0 + 120, H0 + 240]
    assert full.spread == [0.00002, 0.00003, 0.00004, 0.0001]
    assert full.volume == [2.0, 2.0, 2.0, 1.0] and full.notes == ["7 quotes"]
    part = p.parse(bi5(hour_quotes(0)), mapping, "M1", Chunk(0, H0 + 60, H0 + 180, "k"),
                   RequestOptions())
    assert part.t == [H0 + 60, H0 + 120] and part.out_of_range == 2
    trailing = p.parse(bi5(hour_quotes(0), b"\x01"), mapping, "M1",
                       Chunk(0, H0, H0 + 3600, "k"), RequestOptions())
    assert trailing.invalid == 1 and "trailing" in trailing.invalid_samples[0]
    with pytest.raises(ProviderError):
        p.parse(b"not lzma at all", mapping, "M1", Chunk(0, H0, H0 + 3600, "k"), RequestOptions())


# --------------------------------------------------------------- registry
def test_provider_and_instrument_mapping() -> None:
    providers = default_providers(None)
    p = providers["dukascopy_ticks"]
    info = p.info()
    assert "tick_data" in info["data_types"] and "spread_observations" in info["data_types"]
    assert info["timeframes"] == ["M1"] and info["authentication"] == "none"
    assert provider_state(p, {}, 0.0) == "unverified"
    for sym in ("XAUUSD", "XAGUSD", "EURUSD", "GBPUSD", "USDJPY"):
        m = instruments.provider_symbol(sym, "dukascopy_ticks")
        assert m.price_side == "bid" and m.timeframes == ("M1",)
        assert "spread_observations" in m.data_types
    with pytest.raises(instruments.InstrumentError):
        instruments.provider_symbol("BTCUSDT", "dukascopy_ticks")
    # The candle provider is still there and still has no spread.
    candles = instruments.provider_symbol("EURUSD", "dukascopy")
    assert "spread_observations" not in candles.data_types


# ------------------------------------------------------------ acquisition
def service(tmp_path: Path, handler: Any) -> AcquisitionService:
    return AcquisitionService(
        QuantStore(f"sqlite:///{tmp_path / 'q.db'}"),
        DatasetStore(tmp_path / "datasets"),
        tmp_path / "quant",
        default_providers(None),
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda s: None,
    )


def test_acquisition_end_to_end_with_measured_spread(tmp_path: Path) -> None:
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.path)
        hour = int(req.url.path.rsplit("/", 1)[1][:2]) - 10
        if hour == 2:
            return httpx.Response(200, content=b"")  # a quiet hour: an empty file
        return httpx.Response(200, content=bi5(hour_quotes(hour)))

    svc = service(tmp_path, handler)
    acq, created = svc.create(
        provider_id="dukascopy_ticks", instrument="EUR/USD", timeframe="m1",
        start=H0, end=H0 + 3 * 3600,
    )
    assert created and acq["chunks_total"] == 3
    out = svc.step(acq["acquisition_id"], budget_s=60)
    assert out["done"] and out["status"] == "completed", out.get("report")
    assert seen == [f"/datafeed/EURUSD/2024/00/02/{h}h_ticks.bi5" for h in ("10", "11", "12")]
    chunks = {c["seq"]: c for c in svc.store.chunks(acq["acquisition_id"])}
    assert chunks[2]["status"] == "no_data" and chunks[0]["rows"] == 4
    bars = svc.datasets.load(out["dataset_id"], out["dataset_version"], allow_rejected=True)
    assert len(bars.t) == 8 and int(bars.t[0]) == H0 and int(bars.t[4]) == H0 + 3600
    assert bars.spread is not None
    assert np.allclose(bars.spread, [0.00002, 0.00003, 0.00004, 0.0001] * 2)
    assert np.allclose(bars.open[4], 1.101)
    qa = svc.store.latest_assessment(out["dataset_id"], out["dataset_version"])
    spread_ok = qa["eligibility"]["spread_sensitive_research"]
    assert "no verified spread observations from the provider" not in spread_ok["reasons"]
    assert qa["eligibility"]["tick_execution_research"]["eligible"] is False
    semantics = qa["eligibility"]["volume_research"]["volume_semantics"]
    assert semantics.startswith("number of Dukascopy quotes") and "not traded size" in semantics
    summary = svc.store.provider_summary("dukascopy_ticks")
    assert summary["live_tested"] is False  # a mocked transport is never a live test


def test_rate_limit_and_bad_files_are_recorded_not_filled(tmp_path: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        hour = int(req.url.path.rsplit("/", 1)[1][:2]) - 10
        if hour == 1:
            return httpx.Response(200, content=b"\x00garbage")
        if hour == 2:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, content=bi5(hour_quotes(hour)))

    svc = service(tmp_path, handler)
    acq, _ = svc.create(
        provider_id="dukascopy_ticks", instrument="EURUSD", timeframe="M1",
        start=H0, end=H0 + 4 * 3600,
    )
    out = svc.step(acq["acquisition_id"], budget_s=60)
    chunks = {c["seq"]: c for c in svc.store.chunks(acq["acquisition_id"])}
    assert chunks[1]["status"] == "invalid" and "undecodable" in chunks[1]["reason"]
    assert chunks[2]["status"] == "rate_limited" and chunks[3]["status"] == "pending"
    assert out["status"] != "completed"


def test_ticks_provider_refuses_other_timeframes_and_long_ranges(tmp_path: Path) -> None:
    svc = service(tmp_path, lambda req: httpx.Response(500))
    with pytest.raises(AcquisitionError) as err:
        svc.create(provider_id="dukascopy_ticks", instrument="EURUSD", timeframe="M5",
                   start=H0, end=H0 + 3600)
    assert err.value.code == "unsupported_timeframe"
    with pytest.raises(AcquisitionError) as err:
        svc.create(provider_id="dukascopy_ticks", instrument="EURUSD", timeframe="M1",
                   start=H0, end=H0 + 40 * 86400)
    assert err.value.code == "range_too_large"
    with pytest.raises(AcquisitionError) as err:
        svc.create(provider_id="dukascopy_ticks", instrument="BTCUSDT", timeframe="M1",
                   start=H0, end=H0 + 3600)
    assert err.value.code == "unsupported_instrument"
