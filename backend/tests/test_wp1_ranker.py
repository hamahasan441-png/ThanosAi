"""Master plan v1 WP1: source ranker and acquire-best for any registry instrument.

Pure ranker table tests, the extended MarketDataEngine.resolve and the
POST /quant/acquire-best routes (with a mocked provider transport).
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.main import create_app
from research.discovery.datasets import DatasetStore
from research.quant import instruments, ranker
from research.quant.engine import EngineError as DataEngineError
from research.quant.engine import MarketDataEngine
from research.quant.providers import KrakenProvider, default_providers
from research.quant.ranker import RankerError
from research.quant.store import QuantStore

NOW = 1_800_000_000  # 500000 * 3600, a whole hour
H1 = 3600
M5 = 300
T0 = 1704067200  # 2024-01-01 00:00 UTC, a Monday
LOCAL = ("127.0.0.1", 50000)
STEPS = {"1m": 60, "5m": 300}


def _providers() -> dict[str, Any]:
    ps = default_providers()
    ps["kraken"] = KrakenProvider(clock=lambda: NOW)
    return ps


def _hour_end() -> int:
    return NOW - NOW % H1


def _day_end() -> int:
    return NOW - NOW % 86400


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _rank(symbol: str, tf: str, days: float, needs: list[str] | None = None) -> ranker.Plan:
    end = _day_end() if instruments.get(symbol).asset_class in ("forex", "precious_metal") \
        else _hour_end()
    start = end - int(days * 86400)
    return ranker.rank(
        symbol, tf, start, end, needs or [], _providers(), {}, clock=lambda: NOW
    )


# ------------------------------------------------------------------ ranker
def test_ranker_table_policy() -> None:
    # XAUUSD M5 1y: Dukascopy M1 resampled to M5, no measured spread, tick sample offered.
    gold = _rank("XAUUSD", "M5", 365)
    assert gold.chosen == "dukascopy"
    assert gold.native_timeframe == "M1" and gold.resample_to == "M5"
    assert "spread_unavailable" in gold.labels and "tick_sample" in gold.labels
    primary = [a for a in gold.acquisitions if a["role"] == "primary"]
    sample = [a for a in gold.acquisitions if a["role"] == "tick_sample"]
    assert primary and primary[0]["provider_id"] == "dukascopy"
    assert primary[0]["resample_to"] == "M5" and primary[0]["timeframe"] == "M1"
    assert sample and sample[0]["provider_id"] == "dukascopy_ticks"
    assert sample[0]["timeframe"] == "M1" and sample[0]["resample_to"] == "M5"
    assert sample[0]["end"] - sample[0]["start"] <= 31 * 86400
    assert gold.tick_sample is True

    # EURUSD M5 7d with spread: Dukascopy ticks (native M1, resampled).
    eur_tick = _rank("EURUSD", "M5", 7, ["spread"])
    assert eur_tick.chosen == "dukascopy_ticks"
    assert eur_tick.native_timeframe == "M1" and eur_tick.resample_to == "M5"
    assert "spread_unavailable" not in eur_tick.labels
    assert all(a["provider_id"] == "dukascopy_ticks" for a in eur_tick.acquisitions)

    # BTCUSDT M5 1y: Binance and single_source true.
    btc = _rank("BTCUSDT", "M5", 365)
    assert btc.chosen == "binance"
    assert btc.single_source is True and btc.single_source_reason
    assert btc.native_timeframe == "M5" and btc.resample_to is None
    assert len(btc.acquisitions) == 1 and btc.acquisitions[0]["provider_id"] == "binance"
    assert "spread_unavailable" in btc.labels

    # USDCHF H1 1y: Kraken refused for the window, first bar named, clear refusal.
    chf = _rank("USDCHF", "H1", 365)
    assert chf.chosen is None
    oldest = _iso(NOW - NOW % H1 - 719 * H1)
    assert oldest in chf.reason and "first bar" in chf.reason
    kraken_alt = next(a for a in chf.alternatives if a["provider_id"] == "kraken")
    assert "first bar" in kraken_alt["why_not"] and oldest in kraken_alt["why_not"]
    assert chf.alternatives and chf.acquisitions == []

    # USDCHF H1 20d: inside Kraken's window -> chosen, labelled window_limited.
    chf_ok = _rank("USDCHF", "H1", 20)
    assert chf_ok.chosen == "kraken"
    assert "window_limited" in chf_ok.labels and chf_ok.first_bar == oldest
    assert oldest in chf_ok.reason

    # EURUSD: crosscheck with a second source or ECB; ECB is never a price source.
    eur = _rank("EURUSD", "H1", 20)
    assert eur.chosen == "dukascopy"
    assert "ecb" in eur.crosscheck_with
    assert any(s in eur.crosscheck_with for s in ("kraken", "ecb"))
    ecb_alt = next(a for a in eur.alternatives if a["provider_id"] == "ecb")
    assert ecb_alt["role"] == "crosscheck_only"
    assert "never a price source" in ecb_alt["why_not"]
    assert eur.chosen != "ecb"
    assert eur.single_source is False


def test_ranker_refuses_unknown_symbol_and_bad_needs() -> None:
    end = _hour_end()
    with pytest.raises(instruments.InstrumentError):
        ranker.rank("NOPE", "M5", end - 86400, end, [], _providers(), {}, clock=lambda: NOW)
    with pytest.raises(RankerError) as exc:
        ranker.rank("BTCUSDT", "M5", end - 86400, end, ["magic"], _providers(), {},
                    clock=lambda: NOW)
    assert exc.value.status_code == 400 and "unknown needs" in str(exc.value)
    with pytest.raises(RankerError):
        ranker.parse_window("2y", asset_class="crypto", now=NOW)


def test_ranker_windows_and_split() -> None:
    n = _hour_end()
    for key, days in (("1y", 365), ("6m", 182), ("30d", 30)):
        start, end = ranker.parse_window(key, asset_class="crypto", now=NOW)
        assert end == n and end - start == days * 86400
    start, end = ranker.parse_window(
        {"from": T0, "to": T0 + 7 * 86400}, asset_class="fx_24x5", now=NOW
    )
    assert (start, end) == (T0, T0 + 7 * 86400)
    # A window longer than a provider's max_days is split into contiguous acquisitions.
    plan = ranker.rank(
        "BTCUSDT",
        "M5",
        _hour_end() - 1200 * 86400,
        _hour_end(),
        [],
        {"binance": {"installed": True, "configured": True, "followable": True,
                     "max_days": 400}},
        {},
        clock=lambda: NOW,
    )
    spans = [(a["start"], a["end"]) for a in plan.acquisitions]
    assert len(spans) == 3
    assert spans[0][0] == _hour_end() - 1200 * 86400 and spans[-1][1] == _hour_end()
    assert all(b - a <= 400 * 86400 for a, b in spans)


# ------------------------------------------------------------- engine.resolve
def test_engine_resolve_uses_ranker_and_keeps_existing_keys(tmp_path: Path) -> None:
    store = QuantStore(f"sqlite:///{tmp_path / 'q.db'}")
    eng = MarketDataEngine(store, DatasetStore(tmp_path / "datasets"), _providers())
    r = eng.resolve("BTCUSDT", "M5", ["flow"], T0, T0 + 3 * 86400)
    assert r["chosen"] == "binance" and r["single_source"] is True
    assert r["plan"]["chosen"] == "binance" and r["plan"]["reason"]
    assert {"instrument", "timeframe", "needs", "range", "chosen", "reason",
            "candidates", "stored_versions_covering"} <= set(r)
    assert eng.resolve("EURUSD", "M1", ["spread"])["chosen"] in (
        "dukascopy_ticks", "mt5_export"
    )
    # Without a window the default is a short window, so ticks can follow.
    assert eng.resolve("EURUSD", "M1", ["spread", "follow"])["chosen"] == "dukascopy_ticks"
    none = eng.resolve("EURUSD", "M1", ["flow"])
    assert none["chosen"] is None and "taker-buy volume" in none["reason"]
    with pytest.raises(DataEngineError):
        eng.resolve("EURUSD", "M1", ["magic"])
    with pytest.raises(DataEngineError) as exc:
        eng.resolve("NOPE", "M1")
    assert exc.value.status_code == 404


# ----------------------------------------------------------------- routes
def klines(req: httpx.Request) -> bytes:
    q = dict(req.url.params)
    a, b = int(q["startTime"]) // 1000, (int(q["endTime"]) + 1) // 1000
    step = STEPS[q["interval"]]
    rows = []
    for t in range(a, b, step):
        k = t // step
        rng = np.random.default_rng(k)
        p = 100 * math.exp(0.002 * math.sin(k / 50))
        o, c = p * (1 + rng.normal(0, 0.001)), p * (1 + rng.normal(0, 0.001))
        h = max(o, c) * (1 + abs(rng.normal(0, 0.0008)))
        lo = min(o, c) * (1 - abs(rng.normal(0, 0.0008)))
        rows.append([
            t * 1000, f"{o:.2f}", f"{h:.2f}", f"{lo:.2f}", f"{c:.2f}",
            f"{1 + rng.random():.3f}", t * 1000 + step * 1000 - 1, "1", 3,
            "0", "0", "0",
        ])
    return json.dumps(rows).encode()


def _app(tmp_path: Path) -> Any:
    return create_app(
        Settings(
            research_data_path=str(tmp_path / "research"),
            workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
        )
    )


def _inject(app: Any, handler: Any) -> dict[str, Any]:
    acq = app.state.quant.acquisitions
    acq.client_factory = lambda: httpx.Client(transport=httpx.MockTransport(handler))
    acq.live = False
    acq.sleep = lambda s: None
    return {"calls": 0, "fail_after": 1, "failing": True}


def test_acquire_best_partial_never_registers_then_resumes_to_complete(
    tmp_path: Path,
) -> None:
    app = _app(tmp_path)
    state = {"calls": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if state["calls"] > 1:
            return httpx.Response(503, text="down")
        return httpx.Response(200, content=klines(req))

    _inject(app, handler)
    client = TestClient(app, client=LOCAL)
    api = "/api/v1"
    body = {
        "instrument": "BTCUSDT",
        "timeframe": "M1",
        "window": {"from": T0, "to": T0 + 2 * 86400},
    }
    r = client.post(f"{api}/quant/acquire-best", json=body)
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["plan"]["chosen"] == "binance"
    assert len(out["acquisitions"]) == 1
    assert out["acquisitions"][0]["created"] is True
    aid = out["acquisitions"][0]["acquisition_id"]
    assert out["workflow_run_ids"] == [out["acquisitions"][0]["workflow_run_id"]]

    q = app.state.quant
    step = q.acquisitions.step(aid, budget_s=120)
    assert step["done"] is True and step["status"] == "partial"
    assert not step.get("dataset_version")
    assert not any(d["dataset_id"] == "binance_btcusdt_m1" for d in q.datasets.list())
    assert q.acquisitions.get(aid)["status"] == "partial"

    st = client.get(f"{api}/quant/acquire-best/status", params={"ids": aid})
    assert st.status_code == 200, st.text
    body_st = st.json()
    assert body_st["state"] == "partial" and body_st["complete"] is False
    assert body_st["failed_chunks"], body_st
    assert all(c["acquisition_id"] == aid for c in body_st["failed_chunks"])
    assert body_st["resume"]["available"] is True and aid in body_st["resume"]["ids"]
    assert body_st["acquisitions"][0]["registered"] is False

    # Resume with a working transport: all chunks complete and register one dataset.
    state["calls"] = -10_000  # every call now answers 200
    resumed = client.post(f"{api}/quant/acquisitions/{aid}/resume")
    assert resumed.status_code == 202, resumed.text
    done = q.acquisitions.step(aid, budget_s=120)
    assert done["done"] is True and done["status"] == "completed"
    assert done.get("dataset_version")
    st2 = client.get(f"{api}/quant/acquire-best/status", params={"ids": aid}).json()
    assert st2["state"] == "complete" and st2["complete"] is True
    assert st2["failed_chunks"] == [] and st2["resume"]["available"] is False
    assert st2["acquisitions"][0]["registered"] is True


def test_acquire_best_is_idempotent_and_obeys_focus(tmp_path: Path) -> None:
    app = _app(tmp_path)
    _inject(app, lambda req: httpx.Response(200, content=klines(req)))
    client = TestClient(app, client=LOCAL)
    api = "/api/v1"
    body = {
        "instrument": "BTCUSDT",
        "timeframe": "M5",
        "window": {"from": T0, "to": T0 + 86400},
    }
    first = client.post(f"{api}/quant/acquire-best", json=body)
    assert first.status_code == 202, first.text
    second = client.post(f"{api}/quant/acquire-best", json=body)
    assert second.status_code == 202
    assert second.json()["acquisitions"][0]["acquisition_id"] == (
        first.json()["acquisitions"][0]["acquisition_id"]
    )
    assert second.json()["acquisitions"][0]["created"] is False

    # A focus refuses work outside it, exactly like other explicit requests.
    put = client.put(
        f"{api}/quant/focus",
        json={"targets": [{"instrument": "EURUSD", "timeframe": "H1"}]},
    )
    assert put.status_code == 200, put.text
    refused = client.post(f"{api}/quant/acquire-best", json=body)
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "outside_research_focus"
    allowed = client.post(
        f"{api}/quant/acquire-best",
        json={
            "instrument": "EURUSD",
            "timeframe": "H1",
            "window": {"from": T0, "to": T0 + 5 * 86400},
        },
    )
    assert allowed.status_code == 202, allowed.text
    assert allowed.json()["plan"]["chosen"] == "dukascopy"


def test_acquire_best_refuses_a_clear_no_source_and_bad_window(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    api = "/api/v1"
    refused = client.post(
        f"{api}/quant/acquire-best",
        json={
            "instrument": "USDCHF",
            "timeframe": "H1",
            "window": {"from": T0, "to": T0 + 365 * 86400},
        },
    )
    assert refused.status_code == 409
    err = refused.json()["error"]
    assert err["code"] == "no_source" and "first bar" in err["message"]
    assert err["details"]["plan"]["chosen"] is None
    bad = client.post(
        f"{api}/quant/acquire-best",
        json={"instrument": "EURUSD", "timeframe": "M5", "window": "2y"},
    )
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_window"


def test_wp1_routes_are_in_the_policy() -> None:
    from app.security.route_policy import POLICY

    for key, expected in {
        ("POST", "/quant/acquire-best"): ("data:acquire", "write", True),
        ("GET", "/quant/acquire-best/status"): ("research:read", "read", False),
    }.items():
        r = POLICY[key]
        assert (r.auth, r.permission, r.mutation, r.audit) == (
            "authenticated", *expected
        )
