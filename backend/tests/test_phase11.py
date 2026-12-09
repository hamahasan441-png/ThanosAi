"""Phase 11 quantitative research lab: providers, acquisition, quality,
lineage, experiments, analytics, multi-market, workflow tasks and API.

Network providers are exercised through an injected httpx MockTransport, so
these tests never mark a provider live-tested and never reach the internet.
"""

from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from ai.workflows.adapters import Capabilities, build_registry
from ai.workflows.worker import Worker
from app.config.settings import Settings
from app.main import create_app
from research.discovery.bars import Bars
from research.discovery.datasets import DatasetStore
from research.quant import analytics, compare, instruments, multimarket, quality
from research.quant.acquisition import AcquisitionError, AcquisitionService, provider_state
from research.quant.experiments import ExperimentError, ExperimentService, config_hash
from research.quant.providers import Mt5ExportProvider, default_providers
from research.quant.store import QuantStore, QuantStoreError

T0 = 1704067200  # 2024-01-01 00:00 UTC, a Monday
LOCAL = ("127.0.0.1", 50000)
REMOTE = ("203.0.113.5", 50000)
STRATEGY = {
    "name": "rsi_band",
    "spec": {
        "long_when": [{"feature": "rsi14", "op": "<", "value": 40}],
        "short_when": [{"feature": "rsi14", "op": ">", "value": 60}],
        "exit": {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": 12},
    },
}
STEPS = {"1m": 60, "5m": 300, "1h": 3600}


def klines(req: httpx.Request, *, gap: tuple[int, int] | None = None, dup: bool = False) -> bytes:
    q = dict(req.url.params)
    a, b = int(q["startTime"]) // 1000, (int(q["endTime"]) + 1) // 1000
    step = STEPS[q["interval"]]
    salt = 7 if q["symbol"] == "ETHUSDT" else 0
    rows = []
    for t in range(a, b, step):
        if gap and gap[0] <= t < gap[1]:
            continue
        k = t // step
        rng = np.random.default_rng(k + salt)
        p = 100 * math.exp(0.002 * math.sin(k / 50))
        o, c = p * (1 + rng.normal(0, 0.001)), p * (1 + rng.normal(0, 0.001))
        h = max(o, c) * (1 + abs(rng.normal(0, 0.0008)))
        lo = min(o, c) * (1 - abs(rng.normal(0, 0.0008)))
        row = [
            t * 1000,
            f"{o:.2f}",
            f"{h:.2f}",
            f"{lo:.2f}",
            f"{c:.2f}",
            f"{1 + rng.random():.3f}",
            t * 1000 + step * 1000 - 1,
            "1",
            3,
            "0",
            "0",
            "0",
        ]
        rows.append(row)
        if dup and len(rows) == 3:
            rows.append(list(row))
    return json.dumps(rows).encode()


def transport(fn: Any) -> Any:
    return lambda: httpx.Client(transport=httpx.MockTransport(fn))


def ok_handler(req: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=klines(req))


def service(tmp_path: Path, handler: Any = ok_handler, **kw: Any) -> AcquisitionService:
    store = QuantStore(f"sqlite:///{tmp_path / 'q.db'}")
    return AcquisitionService(
        store,
        DatasetStore(tmp_path / "datasets"),
        tmp_path / "quant",
        default_providers(kw.pop("import_root", None)),
        client_factory=transport(handler),
        sleep=lambda s: None,
        **kw,
    )


def acquire(
    svc: AcquisitionService, symbol: str = "BTCUSDT", tf: str = "M5", days: int = 30, **kw: Any
) -> dict[str, Any]:
    acq, _ = svc.create(
        provider_id=kw.pop("provider_id", "binance"),
        instrument=symbol,
        timeframe=tf,
        start=T0,
        end=T0 + days * 86400,
        **kw,
    )
    out = svc.step(acq["acquisition_id"], budget_s=120)
    assert out["done"]
    return out


# ------------------------------------------------------------ instruments
def test_instrument_registry_and_symbol_normalisation() -> None:
    symbols = {i["symbol"] for i in instruments.listing()}
    assert {"XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "BTCUSDT", "ETHUSDT"} <= symbols
    assert not any(i["asset_class"] == "equities" for i in instruments.listing())
    assert instruments.normalize("btc/usdt") == "BTCUSDT"
    assert instruments.normalize("XAUUSD.m", "mt5_export") == "XAUUSD"
    with pytest.raises(instruments.InstrumentError):
        instruments.get("BTCUSD")  # not BTCUSDT: different quote asset
    gold = instruments.get("xauusd")
    assert gold.provider("dukascopy").price_side == "bid"
    assert instruments.metadata_version() == instruments.metadata_version()
    btc = instruments.get("BTCUSDT").to_dict()
    assert "spread_observations" not in btc["providers"][0]["data_types"]


# ------------------------------------------------------------- providers
def test_provider_states_are_explicit(tmp_path: Path) -> None:
    svc = service(tmp_path)
    p = svc.providers
    assert provider_state(p["mt5_export"], {}, time.time()) == "not_configured"
    assert provider_state(p["binance"], svc.store.provider_summary("binance"), time.time()) == (
        "unverified"
    )
    acquire(svc, days=3)
    summary = svc.store.provider_summary("binance")
    # A mocked transport is not a live test, however well it went.
    assert summary["last_success_at"] and summary["live_tested"] is False
    assert provider_state(p["binance"], summary, time.time()) == "unverified"
    info = p["binance"].info()
    assert "No bid/ask" in info["notes"] and info["authentication"] == "none"


# ------------------------------------------------------------ acquisition
def test_acquisition_completes_registers_lineage_and_is_idempotent(tmp_path: Path) -> None:
    svc = service(tmp_path)
    out = acquire(svc, days=10)
    assert out["status"] == "completed" and out["dataset_version"]
    again, created = svc.create(
        provider_id="binance", instrument="BTC-USDT", timeframe="m5", start=T0, end=T0 + 10 * 86400
    )
    assert created is False and again["acquisition_id"] == out["acquisition_id"]
    rep = out["report"]
    for key in (
        "requested_range",
        "actual_range",
        "record_count",
        "missing_intervals",
        "duplicates",
        "invalid_records",
        "raw_data_hash",
        "normalized_data_hash",
        "provider_response_metadata",
        "completion_state",
    ):
        assert key in rep
    assert rep["record_count"] == 10 * 288
    prov = svc.store.provenance(out["dataset_id"], out["dataset_version"])
    assert prov["raw_hash"] == rep["raw_data_hash"] and prov["validation_version"]
    assert prov["normalized_hash"] == rep["normalized_data_hash"]
    from research.quant.store import ProvenanceRow

    with pytest.raises(QuantStoreError), svc.store.tx() as s:
        row = s.get(ProvenanceRow, prov["dataset"])
        row.raw_hash = "0" * 64
        s.flush()


def test_raw_objects_are_content_addressed_and_checked(tmp_path: Path) -> None:
    svc = service(tmp_path)
    out = acquire(svc, days=2)
    chunk = svc.store.chunks(out["acquisition_id"])[0]
    path = svc._raw_path("binance", chunk["raw_sha256"])
    assert path.exists()
    path.write_bytes(b"tampered")
    with pytest.raises(AcquisitionError) as err:
        svc._read_raw("binance", chunk["raw_sha256"])
    assert err.value.code == "raw_corrupt"


def test_gaps_and_duplicates_are_reported_not_hidden(tmp_path: Path) -> None:
    gap = (T0 + 3 * 86400, T0 + 3 * 86400 + 3600)
    svc = service(tmp_path, lambda r: httpx.Response(200, content=klines(r, gap=gap, dup=True)))
    out = acquire(svc, days=5)
    rep = out["report"]
    assert rep["duplicates"]["duplicate_identical_removed"] >= 1
    assert rep["missing_bars"] == 12
    qa = svc.store.latest_assessment(out["dataset_id"], out["dataset_version"])
    rules = {f["rule_id"] for f in qa["findings"]}
    assert "Q.missing_intervals" in rules
    # A crypto gap is a data gap: there is no weekend closure for BTCUSDT.
    assert qa["coverage"]["closed_bars_excluded"] == 0


def test_rate_limit_leaves_partial_data_unregistered_until_resumed(tmp_path: Path) -> None:
    state = {"limited": True}

    def handler(req: httpx.Request) -> httpx.Response:
        start = int(dict(req.url.params)["startTime"]) // 1000
        if state["limited"] and start >= T0 + 2 * 86400:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, content=klines(req))

    svc = service(tmp_path, handler)
    acq, _ = svc.create(
        provider_id="binance", instrument="ETHUSDT", timeframe="M1", start=T0, end=T0 + 3 * 86400
    )
    out = svc.step(acq["acquisition_id"], budget_s=120)
    assert out["status"] == "partial" and out["dataset_id"] is None
    assert out["report"]["completion_state"] == "partial"
    assert out["report"]["chunk_status"].get("rate_limited") == 1
    assert (
        provider_state(svc.providers["binance"], svc.store.provider_summary("binance"), time.time())
        == "rate_limited"
    )
    state["limited"] = False
    svc.resume(acq["acquisition_id"])
    done = svc.step(acq["acquisition_id"], budget_s=120)
    assert done["status"] == "completed" and done["rows"] == 3 * 1440


def test_small_budget_progresses_and_cancel_is_honoured(tmp_path: Path) -> None:
    svc = service(tmp_path)
    acq, _ = svc.create(
        provider_id="binance", instrument="BTCUSDT", timeframe="M1", start=T0, end=T0 + 3 * 86400
    )
    first = svc.step(acq["acquisition_id"], budget_s=0)
    assert first["done"] is False and first["chunks_done"] == 1
    svc.cancel(acq["acquisition_id"])
    out = svc.step(acq["acquisition_id"], budget_s=0)
    assert out["status"] == "cancelled" and out["dataset_id"] is None
    queued, _ = svc.create(
        provider_id="binance", instrument="BTCUSDT", timeframe="M1", start=T0, end=T0 + 86400
    )
    assert svc.cancel(queued["acquisition_id"])["status"] == "cancelled"


def test_acquisition_validation(tmp_path: Path) -> None:
    svc = service(tmp_path)
    cases = [
        (
            {
                "provider_id": "binance",
                "instrument": "BTCUSDT",
                "timeframe": "M5",
                "start": time.time() - 3600,
                "end": time.time() + 86400,
            },
            "invalid_range",
        ),
        (
            {
                "provider_id": "binance",
                "instrument": "BTCUSDT",
                "timeframe": "M1",
                "start": T0 - 4 * 366 * 86400,
                "end": T0,
            },
            "range_too_large",
        ),
        (
            {
                "provider_id": "dukascopy",
                "instrument": "EURUSD",
                "timeframe": "H1",
                "start": T0,
                "end": T0 + 86400,
            },
            "unsupported_timeframe",
        ),
        (
            {
                "provider_id": "binance",
                "instrument": "EURUSD",
                "timeframe": "M5",
                "start": T0,
                "end": T0 + 86400,
            },
            "unsupported_instrument",
        ),
        (
            {
                "provider_id": "mt5_export",
                "instrument": "XAUUSD",
                "timeframe": "M5",
                "start": T0,
                "end": T0 + 86400,
            },
            "provider_not_configured",
        ),
        (
            {
                "provider_id": "nope",
                "instrument": "XAUUSD",
                "timeframe": "M5",
                "start": T0,
                "end": T0 + 86400,
            },
            "unknown_provider",
        ),
    ]
    for kw, code in cases:
        with pytest.raises(AcquisitionError) as err:
            svc.create(**kw)
        assert err.value.code == code, kw


def _mt5_file(root: Path, name: str = "XAUUSD_M5.csv", bars: int = 600) -> None:
    lines = ["<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>"]
    rng = np.random.default_rng(3)
    p = 2050.0
    for i in range(bars):
        t = time.gmtime(T0 + 2 * 3600 + i * 300)  # broker clock UTC+2
        o = p
        p = p + rng.normal(0, 0.5)
        lines.append(
            f"{time.strftime('%Y.%m.%d', t)}\t{time.strftime('%H:%M:%S', t)}\t{o:.2f}\t"
            f"{max(o, p) + 0.3:.2f}\t{min(o, p) - 0.3:.2f}\t{p:.2f}\t{100 + i % 7}\t0\t{20 + i % 5}"
        )
    (root / name).write_text("\n".join(lines) + "\n")


def test_mt5_export_import_with_real_spread_column(tmp_path: Path) -> None:
    imports = tmp_path / "imports"
    imports.mkdir()
    _mt5_file(imports)
    svc = service(tmp_path, import_root=str(imports))
    with pytest.raises(AcquisitionError) as err:
        svc.create(
            provider_id="mt5_export",
            instrument="XAUUSD",
            timeframe="M5",
            start=T0,
            end=T0 + 2 * 86400,
            options={"file": "../q.db", "utc_offset_hours": 2, "digits": 2},
        )
    assert err.value.code == "invalid_request"
    with pytest.raises(AcquisitionError):
        svc.create(
            provider_id="mt5_export",
            instrument="XAUUSD",
            timeframe="M5",
            start=T0,
            end=T0 + 2 * 86400,
            options={"file": "XAUUSD_M5.csv"},
        )  # offset required
    out = acquire(
        svc,
        "XAUUSD",
        "M5",
        2,
        provider_id="mt5_export",
        options={"file": "XAUUSD_M5.csv", "utc_offset_hours": 2, "digits": 2},
    )
    assert out["status"] == "completed", out["report"]
    bars = svc.datasets.load(out["dataset_id"], out["dataset_version"], allow_rejected=True)
    assert int(bars.t[0]) == T0  # broker clock shifted to UTC
    assert bars.spread is not None and abs(float(bars.spread[0]) - 0.20) < 1e-9
    qa = svc.store.latest_assessment(out["dataset_id"], out["dataset_version"])
    assert qa["eligibility"]["spread_sensitive_research"]["eligible"] is (
        qa["state"] in ("accepted", "accepted_with_warnings")
    )
    assert qa["eligibility"]["tick_execution_research"]["eligible"] is False
    assert isinstance(Mt5ExportProvider(None).configured()[1], str)


# --------------------------------------------------------------- quality
def _bars(
    n: int = 2000,
    symbol: str = "BTCUSDT",
    step: int = 300,
    series: str = "historical",
    spike: int | None = None,
) -> Bars:
    rng = np.random.default_rng(1)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.001, n)))
    if spike is not None:
        c[spike] *= 1.5
    o = np.concatenate(([c[0]], c[:-1]))
    return Bars(
        symbol,
        "M5",
        T0 + np.arange(n) * step,
        o,
        np.maximum(o, c) * 1.0005,
        np.minimum(o, c) * 0.9995,
        c,
        np.ones(n),
        source="binance",
        series=series,
    )


def test_quality_keeps_anomalies_and_states_eligibility() -> None:
    inst = instruments.get("BTCUSDT")
    mapping = inst.provider("binance")
    bars = _bars(spike=1000)
    a = quality.assess(bars, instrument=inst, mapping=mapping, requested=(T0, T0 + 2000 * 300))
    assert a.rows == 2000  # nothing deleted
    rules = {f.rule_id for f in a.findings}
    assert "Q.extreme_return" in rules or "Q.price_discontinuity" in rules
    for f in a.findings:
        assert f.research_impact and f.suggested_investigation and f.method
    assert set(a.dimensions) == set(quality.DIMENSIONS)
    assert a.eligibility["spread_sensitive_research"]["eligible"] is False
    assert a.eligibility["tick_execution_research"]["eligible"] is False
    syn = quality.assess(_bars(series="synthetic"), instrument=inst, mapping=mapping)
    assert syn.eligibility["candle_research"]["eligible"] is False
    incomplete = quality.assess(
        bars, instrument=inst, mapping=mapping, acquisition={"failed_chunks": 1}
    )
    assert incomplete.state == "incomplete" and incomplete.critical_failures


# ----------------------------------------------------------- experiments
@pytest.fixture()
def lab(tmp_path: Path) -> tuple[AcquisitionService, ExperimentService, list[dict[str, str]]]:
    svc = service(tmp_path)
    ds = []
    for sym in ("BTCUSDT", "ETHUSDT"):
        out = acquire(svc, sym, "M5", 30)
        ds.append({"dataset_id": out["dataset_id"], "version": out["dataset_version"]})
    return svc, ExperimentService(svc.store, svc.datasets), ds


def _run(ex: ExperimentService, raw: dict[str, Any]) -> dict[str, Any]:
    exp = ex.create(raw)
    run = ex.start_run(exp["experiment_id"])
    for _ in range(200):
        out = ex.step(run["run_id"], budget_s=0)
        if out["done"]:
            break
    assert out["status"] == "completed", out.get("error")
    return {"experiment": exp, "run": out, "result": ex.results(exp["experiment_id"])[0]}


def test_experiment_kinds_reproducibility_and_repeats(lab: Any) -> None:
    _, ex, ds = lab
    base = {"datasets": ds[:1], "strategies": [STRATEGY], "execution": {"spread": 0.02}, "seed": 3}
    first = _run(ex, {**base, "kind": "single"})
    rec = first["result"]["record"]
    unit = rec["units"][0]
    for k in (
        "net_return",
        "gross_return",
        "max_drawdown",
        "profit_factor",
        "win_rate",
        "expectancy",
        "sharpe",
        "sortino",
        "trades_per_30_days",
        "exposure",
        "average_holding_bars",
    ):
        assert k in unit["performance"]
    assert unit["performance"]["cagr"] is None  # 30 days is not annualised
    assert "expected_shortfall95_per_bar" in unit["risk"]["tail"]
    assert rec["evaluation"]["tradability"] == "not_assessed"
    assert rec["reproducibility"]["status"] == "first_run"
    assert first["result"]["environment"]["numpy"] == np.__version__
    trials_before = ex.store.distinct_configs()
    second = _run(ex, {**base, "kind": "single"})
    assert second["experiment"]["repeat_of"] == first["experiment"]["experiment_id"]
    assert second["result"]["record"]["reproducibility"]["status"] == "reproduced"
    assert ex.store.distinct_configs() == trials_before  # a repeat is not a new trial
    rep = ex.reproducibility(second["experiment"]["experiment_id"])
    assert rep["status"] == "reproduced" and rep["independent_evidence"] is False
    other = _run(ex, {**base, "kind": "single", "seed": 4})
    assert other["experiment"]["repeat_of"] is None
    for kind, extra, units in [
        ("out_of_sample", {}, 3),
        ("walk_forward", {"walk_forward_windows": 4}, 4),
        ("multi_instrument", {"datasets": ds}, 2),
        ("strategy_comparison", {"strategies": [STRATEGY, {**STRATEGY, "name": "b"}]}, 2),
        ("parameter_sensitivity", {"parameter_grid": {"exit.stop_atr": [1.0, 2.0]}}, 2),
        ("robustness", {"monte_carlo_runs": 50}, 2),
        ("portfolio", {"datasets": ds}, 3),
    ]:
        r = _run(ex, {**base, "kind": kind, **extra})
        assert r["run"]["units_total"] == units, kind
        assert r["result"]["hash_verified"], kind


def test_experiment_gate_and_validation(lab: Any, tmp_path: Path) -> None:
    _, ex, ds = lab
    with pytest.raises(ExperimentError) as err:
        ex.create({"datasets": ds[:1], "strategies": [STRATEGY]})  # spread from data: none
    assert err.value.code == "dataset_gate_failed"
    assert "spread" in err.value.details[0]["reason"]
    bad = [
        ({"kind": "nope"}, "invalid_kind"),
        ({"kind": "multi_instrument"}, "invalid_datasets"),
        ({"strategies": [{"spec": {"exit": {}}}]}, "invalid_strategy"),
        ({"execution": {"spread": 0.0, "leverage": 100}}, "invalid_execution"),
        (
            {"kind": "parameter_sensitivity", "parameter_grid": {"exit.nope": [1]}},
            "invalid_parameter",
        ),
        ({"datasets": [{"dataset_id": "x", "version": "y"}]}, "unknown_dataset"),
    ]
    for extra, code in bad:
        raw = {"datasets": ds[:1], "strategies": [STRATEGY], "execution": {"spread": 0.0}, **extra}
        with pytest.raises(ExperimentError) as err:
            ex.create(raw)
        assert err.value.code == code, extra
    syn = ex.datasets.save("synthetic_walk", _bars(series="synthetic"))
    with pytest.raises(ExperimentError) as err:
        ex.create(
            {
                "datasets": [{"dataset_id": "synthetic_walk", "version": syn.version}],
                "strategies": [STRATEGY],
                "execution": {"spread": 0.0},
            }
        )
    assert err.value.code == "dataset_gate_failed"


def test_config_hash_covers_inputs(lab: Any) -> None:
    _, ex, ds = lab
    from research.quant.experiments import ExperimentLimits, normalise_spec

    spec = normalise_spec(
        {"datasets": ds[:1], "strategies": [STRATEGY], "execution": {"spread": 0.0}},
        ExperimentLimits(),
    )
    resolved = ex.gate(spec)
    h = config_hash(spec, resolved, "abc")
    assert h == config_hash(spec, resolved, "abc")
    assert h != config_hash(spec, resolved, "def")
    assert h != config_hash({**spec, "seed": 9}, resolved, "abc")
    changed = [{**resolved[0], "content_hash": "0" * 64}]
    assert h != config_hash(spec, changed, "abc")


def test_comparison_flags_incompatible_inputs_and_report_fields(lab: Any) -> None:
    _, ex, ds = lab
    a = _run(ex, {"datasets": ds[:1], "strategies": [STRATEGY], "execution": {"spread": 0.02}})
    b = _run(ex, {"datasets": ds[:1], "strategies": [STRATEGY], "execution": {"spread": 0.05}})
    c = _run(
        ex,
        {
            "datasets": ds[:1],
            "strategies": [
                {
                    **STRATEGY,
                    "name": "other",
                    "spec": {
                        **STRATEGY["spec"],
                        "exit": {"stop_atr": 2, "target_atr": 3, "max_bars": 6},
                    },
                }
            ],
            "execution": {"spread": 0.02},
        },
    )
    ids = [x["experiment"]["experiment_id"] for x in (a, b, c)]
    bad = compare.compare(ex.store, ids[:2])
    assert bad["compatible"] is False
    assert bad["issues"][0]["field"] == "execution_assumptions"
    good = compare.compare(ex.store, [ids[0], ids[2]])
    assert good["compatible"] is True and len(good["rows"]) == 2
    rep = compare.report(ex.store, {}, ids[0])
    src = rep["sources"][0]
    assert src["dataset_hash"] and src["provider"] == "binance" and src["raw_hash"]
    assert rep["config_hash"] and rep["code_version"] and rep["parameters"]["execution"]
    assert rep["result"]["statistics"]["tradability"] == "not_assessed"
    assert any("Binance klines" in s for s in rep["limitations"])


def test_evidence_labels() -> None:
    lab = analytics.evidence_label
    assert lab(trades=5, q_value=0.001, dsr=0.99)["label"] == "insufficient_evidence"
    assert lab(trades=50, q_value=0.2, dsr=0.99)["label"] == "exploratory"
    assert lab(trades=50, q_value=0.01, dsr=0.99)["label"] == "statistically_supported"
    assert lab(trades=50, q_value=0.01, dsr=0.99, oos={"passed": True})["label"] == (
        "out_of_sample_validated"
    )
    robust = lab(
        trades=50, q_value=0.01, dsr=0.99, oos={"passed": True}, adversarial={"verdict": "survived"}
    )
    assert robust["label"] == "robust_under_adversarial_testing"
    assert robust["tradability"] == "not_assessed"
    assert lab(trades=500, q_value=0.0, dsr=1.0, synthetic=True)["label"] == "exploratory"
    assert analytics.periods_per_year("crypto_24x7", 86400) == 365
    assert analytics.periods_per_year("fx_24x5", 86400) == 260


# ---------------------------------------------------------- multi-market
def test_multimarket_alignment_and_explicit_conversion(lab: Any) -> None:
    svc, _, ds = lab
    a = svc.datasets.load(ds[0]["dataset_id"], ds[0]["version"])
    b = svc.datasets.load(ds[1]["dataset_id"], ds[1]["version"])
    b = b.slice(0, len(b) - 3)  # last H1 bucket of b is incomplete
    out = multimarket.analyze([a, b], "H1")
    conv = {c["instrument"]: c for c in out["conversions"]}
    assert conv["ETHUSDT"]["dropped_incomplete_last_bucket"] is True
    assert conv["BTCUSDT"]["bars"] == 720 and conv["ETHUSDT"]["bars"] == 719
    pair = out["pairs"][0]
    assert pair["aligned_bars"] == 719 and pair["dropped"]["BTCUSDT"] == 1
    assert pair["correlation"]["n"] > 0 and "no causal claim" in out["statement"]
    with pytest.raises(multimarket.MultiMarketError):
        multimarket.analyze([a, b], "M1")


# --------------------------------------------------------- workflow tasks
def test_quant_tasks_register_with_declared_permissions(tmp_path: Path) -> None:
    reg = build_registry(Capabilities())
    for tid in ("market_data.acquire", "market_data.validate", "quant.experiment.run"):
        spec = reg.get(tid)
        assert spec is not None and reg.configured(tid) is False
        assert spec.timeout_s > 0 and spec.idempotent and spec.permissions
        assert set(spec.permissions) <= {"network_read", "research_compute"}
    assert reg.get("market_data.acquire").poll is not None  # type: ignore[union-attr]


# -------------------------------------------------------------------- API
def _app(tmp_path: Path, workflows: bool = True, **kw: Any) -> Any:
    extra = {"workflow_url": f"sqlite:///{tmp_path / 'wf.db'}"} if workflows else {}
    app = create_app(Settings(research_data_path=str(tmp_path / "research"), **extra, **kw))
    rt = app.state.quant
    rt.acquisitions.client_factory = transport(ok_handler)
    rt.acquisitions.live = False
    rt.acquisitions.sleep = lambda s: None
    return app


def _drain(app: Any, done: Any) -> None:
    w = Worker(app.state.workflows.engine, None, worker_id="quant-test", reconcile_every_s=0.2)
    for _ in range(100):
        w.tick(block_ms=0)
        w.drain(10)
        if done():
            return
        time.sleep(0.1)
    raise AssertionError("work did not finish")


def test_api_not_configured(tmp_path: Path) -> None:
    client = TestClient(create_app(Settings()), client=LOCAL)
    assert client.get("/api/v1/quant/status").json()["status"] == "not_configured"
    assert client.get("/api/v1/quant/providers").status_code == 503
    # Instrument metadata is static and readable without a data path.
    assert client.get("/api/v1/quant/instruments/EURUSD").status_code == 200
    noworkflow = TestClient(_app(tmp_path, workflows=False), client=LOCAL)
    res = noworkflow.post(
        "/api/v1/quant/acquisitions",
        json={
            "provider_id": "binance",
            "instrument": "BTCUSDT",
            "timeframe": "M5",
            "start": "2024-01-01",
            "end": "2024-01-02",
        },
    )
    assert res.status_code == 503 and res.json()["error"]["code"] == "workflows_not_configured"


def test_api_acquisition_experiment_flow(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    remote = TestClient(app, client=REMOTE)
    body = {
        "provider_id": "binance",
        "instrument": "BTCUSDT",
        "timeframe": "M5",
        "start": "2024-01-01",
        "end": "2024-01-31",
    }
    assert remote.post("/api/v1/quant/acquisitions", json=body).status_code == 403
    st = client.get("/api/v1/quant/status").json()
    assert st["status"] == "configured" and st["mt5_import"] == "not_configured"
    res = client.post("/api/v1/quant/acquisitions", json=body)
    assert res.status_code == 202, res.text
    acq = res.json()["acquisition"]
    assert acq["workflow_run_id"] and res.json()["created"] is True
    aid = acq["acquisition_id"]
    app.state.quant.batch_seconds = 0.0  # one chunk per call: exercises Pending/poll
    engine = app.state.workflows.engine
    _drain(
        app,
        lambda: engine.execution(acq["workflow_run_id"])["status"]
        in ("completed", "failed", "timed_out", "cancelled"),
    )
    got = client.get(f"/api/v1/quant/acquisitions/{aid}").json()
    assert got["status"] == "completed" and got["progress"] == 1.0
    ex = app.state.workflows.engine.execution(got["workflow_run_id"])
    assert ex["status"] == "completed"
    dsid, ver = got["dataset_id"], got["dataset_version"]
    listing = client.get("/api/v1/quant/datasets", params={"instrument": "btcusdt"}).json()
    assert listing["datasets"][0]["has_provenance"] is True
    q = client.get(f"/api/v1/quant/datasets/{dsid}/{ver}/quality").json()
    assert q["state"] in ("accepted", "accepted_with_warnings")
    lin = client.get(f"/api/v1/quant/datasets/{dsid}/{ver}/lineage").json()
    assert lin["provenance"]["acquisition_id"] == aid
    cov = client.get(f"/api/v1/quant/datasets/{dsid}/{ver}/coverage").json()
    assert cov["coverage"]["expected_open_bars"] == 30 * 288
    assert client.get("/api/v1/quant/instruments/BTCUSDT/coverage").json()["datasets"]
    prov = client.get("/api/v1/quant/providers/binance").json()
    assert prov["state"] == "unverified" and prov["live_tested"] is False
    assert client.get("/api/v1/quant/providers/binance/health").json()["history"]

    exp_body = {
        "name": "rsi",
        "hypothesis": "mean reversion",
        "datasets": [{"dataset_id": dsid, "version": ver}],
        "strategies": [STRATEGY],
        "execution": {"spread": 0.02},
    }
    gate = client.post("/api/v1/quant/experiments", json={**exp_body, "execution": {}})
    assert gate.status_code == 422 and gate.json()["error"]["code"] == "dataset_gate_failed"
    exp = client.post("/api/v1/quant/experiments", json=exp_body)
    assert exp.status_code == 201, exp.text
    eid = exp.json()["experiment_id"]
    assert remote.post(f"/api/v1/quant/experiments/{eid}/run").status_code == 403
    run = client.post(f"/api/v1/quant/experiments/{eid}/run").json()
    _drain(
        app,
        lambda: engine.execution(run["workflow_run_id"])["status"]
        in ("completed", "failed", "timed_out", "cancelled"),
    )
    finished = client.get(f"/api/v1/quant/runs/{run['run_id']}").json()
    assert finished["status"] == "completed" and finished["result"]["hash_verified"]
    assert client.get(f"/api/v1/quant/experiments/{eid}/results").json()["results"]
    assert client.get(f"/api/v1/quant/experiments/{eid}/reproducibility").json()["status"] == (
        "single_run"
    )
    report = client.get(f"/api/v1/quant/experiments/{eid}/report").json()
    assert report["sources"][0]["manifest"]["content_hash"]
    # The tasks' events are stored, not dropped as unknown types.
    registered = engine.list_events(event_type="quant.dataset.registered")
    assert [e["payload"]["dataset_version"] for e in registered] == [ver]
    done = engine.list_events(event_type="quant.experiment.completed")
    assert done and done[0]["payload"]["experiment_id"] == eid
    exp2 = client.post(
        "/api/v1/quant/experiments", json={**exp_body, "execution": {"spread": 0.1}}
    ).json()
    cmp_ = client.post(
        "/api/v1/quant/comparisons", json={"experiment_ids": [eid, exp2["experiment_id"]]}
    )
    assert cmp_.status_code == 201 and cmp_.json()["compatible"] is False
    assert client.get(f"/api/v1/quant/comparisons/{cmp_.json()['comparison_id']}").status_code == (
        200
    )
    resume = client.post(f"/api/v1/quant/acquisitions/{aid}/resume")
    assert resume.status_code == 409


@pytest.mark.skipif(
    not os.environ.get("THANOS_TEST_POSTGRES_URL", "").strip(),
    reason="THANOS_TEST_POSTGRES_URL is not set",
)
def test_postgres_migration_0006(monkeypatch: Any, tmp_path: Path) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    url = os.environ["THANOS_TEST_POSTGRES_URL"].strip()
    backend = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("THANOS_DATABASE_URL", url)
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    tables = set(inspect(create_engine(url)).get_table_names())
    assert {
        "quant_acquisitions",
        "quant_acquisition_chunks",
        "quant_dataset_provenance",
        "quant_experiments",
        "quant_results",
    } <= tables
    store = QuantStore(url, create=False)
    svc = AcquisitionService(
        store,
        DatasetStore(tmp_path / "ds"),
        tmp_path / "q",
        default_providers(None),
        client_factory=transport(ok_handler),
        sleep=lambda s: None,
    )
    out = acquire(svc, days=2)
    assert out["status"] == "completed"
    assert store.provenance(out["dataset_id"], out["dataset_version"])["raw_hash"]
