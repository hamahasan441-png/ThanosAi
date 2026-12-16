"""THANOS Infinity M27: Kraken, the ECB reference, cross-source checks, the research focus.

Kraken and ECB bodies are unedited captures from 2026-12-12 (fixtures/m27). The
cross-check is tested on hand-built series with a known answer and on the real
captures, including the USDJPY case where Kraken's thin market sat far from the
ECB fixing. The research focus is tested in its rules and through every route
that now enforces it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

from research.discovery.bars import Bars
from research.intelligence import orchestrator as orch
from research.quant import crosscheck as cc
from research.quant import focus as qf
from research.quant import instruments, reference
from research.quant.providers import (
    KRAKEN_WINDOW,
    Chunk,
    KrakenProvider,
    ProviderError,
    RequestOptions,
    default_providers,
)

sys.path.insert(0, str(Path(__file__).parent))

FIX = Path(__file__).parent / "fixtures" / "m27"
LOCAL = ("127.0.0.1", 50000)
H1 = 3600


def _raw(name: str) -> bytes:
    return (FIX / name).read_bytes()


def _kraken_body(name: str) -> dict[str, Any]:
    return json.loads(_raw(name))


def _mapping(symbol: str) -> instruments.ProviderSymbol:
    m = instruments.get(symbol).provider("kraken")
    assert m is not None
    return m


def _kraken_bars(name: str, symbol: str) -> Bars:
    body = _kraken_body(name)
    rows = next(v for k, v in body["result"].items() if k != "last")
    first = int(rows[0][0])
    p = KrakenProvider(clock=lambda: first + KRAKEN_WINDOW * H1)
    parsed = p.parse(_raw(name), _mapping("EURUSD"), "H1",
                     Chunk(0, first, first + 10_000 * H1, "all"), RequestOptions())
    a = np.asarray
    return Bars(symbol, "H1", a(parsed.t, dtype=np.int64), a(parsed.open), a(parsed.high),
                a(parsed.low), a(parsed.close), a(parsed.volume), source="kraken")


# ------------------------------------------------------------------ Kraken
def test_kraken_parse_keeps_committed_traded_bars_only():
    body = _kraken_body("kraken_ohlc_eurusd_h1.json")
    rows = body["result"]["ZEURZUSD"]
    last = int(body["result"]["last"])
    first = int(rows[0][0])
    p = KrakenProvider(clock=lambda: first + KRAKEN_WINDOW * H1)
    out = p.parse(_raw("kraken_ohlc_eurusd_h1.json"), _mapping("EURUSD"), "H1",
                  Chunk(0, first, first + 10_000 * H1, "k"), RequestOptions())
    committed = [r for r in rows if int(r[0]) <= last]
    traded = [r for r in committed if int(r[7]) > 0]
    assert len(out.t) == len(traded) > 600
    assert all(t % H1 == 0 for t in out.t) and out.t == sorted(out.t)
    assert out.close[0] == float(traded[0][4]) and out.volume[0] == float(traded[0][6])
    notes = dict(n.split("=") for n in out.notes)
    assert int(notes["uncommitted_bars_not_stored"]) == len(rows) - len(committed) >= 1
    assert int(notes["no_trade_bars_not_stored"]) == len(committed) - len(traded)
    assert int(notes["trades"]) == sum(int(r[7]) for r in traded)


def _transport(body: bytes, status: int = 200) -> httpx.Client:
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(str(req.url))
        return httpx.Response(status, content=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    client.seen = seen  # type: ignore[attr-defined]
    return client


def test_kraken_fetch_maps_error_bodies_and_asks_for_the_right_interval():
    rows = _kraken_body("kraken_ohlc_eurusd_h1.json")["result"]["ZEURZUSD"]
    first = int(rows[0][0])
    p = KrakenProvider(clock=lambda: first + KRAKEN_WINDOW * H1)
    chunk = Chunk(0, first, first + 100 * H1, "k")
    ok = _transport(_raw("kraken_ohlc_eurusd_h1.json"))
    assert p.fetch(ok, _mapping("EURUSD"), "H1", chunk, RequestOptions()).status == "ok"
    assert ok.seen == [  # type: ignore[attr-defined]
        f"https://api.kraken.com/0/public/OHLC?pair=ZEURZUSD&interval=60&since={first - 1}"]
    nz = p.fetch(_transport(_raw("kraken_ohlc_nzdusd_error.json")), _mapping("EURUSD"), "H1",
                 chunk, RequestOptions())
    assert nz.status == "invalid" and "Unknown asset pair" in nz.reason
    rl = p.fetch(_transport(b'{"error":["EAPI:Rate limit exceeded"]}'), _mapping("EURUSD"),
                 "H1", chunk, RequestOptions())
    assert rl.status == "rate_limited"
    down = p.fetch(_transport(b'{"error":["EService:Unavailable"]}'), _mapping("EURUSD"),
                   "H1", chunk, RequestOptions())
    assert down.status == "failed"
    late = Chunk(0, first + 10_000 * H1, first + 10_100 * H1, "k")
    empty = p.fetch(_transport(_raw("kraken_ohlc_eurusd_h1.json")), _mapping("EURUSD"), "H1",
                    late, RequestOptions())
    assert empty.status == "no_data"


def test_kraken_refuses_a_start_older_than_its_window():
    now = 1_800_000_000
    p = KrakenProvider(clock=lambda: now)
    oldest = p.oldest_start("H1")
    assert oldest == now - now % H1 - (KRAKEN_WINDOW - 1) * H1
    assert len(p.chunks(_mapping("EURUSD"), "H1", oldest, now, RequestOptions())) == 1
    with pytest.raises(ProviderError, match="most recent 720 H1 bars"):
        p.chunks(_mapping("EURUSD"), "H1", oldest - H1, now, RequestOptions())
    with pytest.raises(ProviderError, match="no W1 interval"):
        p.chunks(_mapping("EURUSD"), "W1", oldest, now, RequestOptions())


def test_kraken_mappings_follow_the_measured_evidence():
    assert "kraken" in default_providers()
    for sym, pair in (("EURUSD", "ZEURZUSD"), ("GBPUSD", "ZGBPZUSD"), ("USDCHF", "USDCHF"),
                      ("AUDUSD", "AUDUSD"), ("USDCAD", "ZUSDZCAD")):
        m = instruments.get(sym).provider("kraken")
        assert m is not None and m.symbol == pair and m.price_side == "trade"
    # USDJPY on Kraken was too thin to stand for the market (CHECKPOINTS CP-041).
    assert instruments.get("USDJPY").provider("kraken") is None
    pairs = _kraken_body("kraken_assetpairs.json")["result"]
    assert not any(v.get("altname") == "NZDUSD" for v in pairs.values())


# --------------------------------------------------------------------- ECB
def test_ecb_csv_parses_and_usd_pairs_are_labelled_derived():
    fx = reference.parse_csv(_raw("ecb_exr_2026-11-12_2026-12-12.csv"))
    assert set(fx) == set(reference.CURRENCIES)
    eur = reference.pair_rates("EURUSD", fx)
    assert eur["method"] == "ECB reference rate" and len(eur["rates"]) >= 20
    jpy = reference.pair_rates("USDJPY", fx)
    assert jpy["method"].startswith("derived from two ECB fixings")
    day = sorted(jpy["rates"])[0]
    assert jpy["rates"][day] == pytest.approx(fx["JPY"][day] / fx["USD"][day])
    with pytest.raises(reference.ReferenceRateError):
        reference.pair_rates("XAUUSD", fx)
    with pytest.raises(reference.ReferenceRateError, match="SDMX"):
        reference.parse_csv(b"not,the,layout\n1,2,3\n")


def test_ecb_fixing_time_follows_frankfurt_summer_and_winter_time():
    assert reference.fixing_time("2026-12-01") == 1796130900  # 13:15 UTC (CET)
    assert reference.fixing_time("2026-07-01") == 1782908100  # 12:15 UTC (CEST)
    from datetime import date

    with pytest.raises(reference.ReferenceRateError):
        reference.url(("XXX",), date(2026, 1, 1), date(2026, 1, 2))
    with pytest.raises(reference.ReferenceRateError):
        reference.url(("USD",), date(2024, 1, 1), date(2026, 1, 2))


# ------------------------------------------------------------- cross-check
def _walk(seed: int, n: int = 400, start: int = 1_790_000_000 // H1 * H1) -> Bars:
    rng = np.random.default_rng(seed)
    c = 1.1 * np.exp(np.cumsum(rng.normal(0, 0.001, n)))
    t = start + np.arange(n, dtype=np.int64) * H1
    return Bars("EURUSD", "H1", t, c, c * 1.0005, c * 0.9995, c, np.ones(n), source="a")


def _shift(b: Bars, bp: float, source: str) -> Bars:
    k = 1 + bp / 1e4
    return Bars(b.instrument, b.timeframe, b.t.copy(), b.open * k, b.high * k, b.low * k,
                b.close * k, b.volume.copy(), source=source)


def test_cross_check_agrees_disagrees_and_needs_overlap():
    a = _walk(1)
    near = cc.compare_pair(a, _shift(a, 1.0, "b"), "a", "b")
    assert near["verdict"] == "agree" and near["overlap_bars"] == 400
    assert near["close_diff_bp"]["median"] == pytest.approx(1.0, abs=0.01)
    assert near["mean_signed_diff_bp"] == pytest.approx(-1.0, abs=0.01)
    far = cc.compare_pair(a, _shift(a, 20.0, "b"), "a", "b")
    assert far["verdict"] == "disagree" and "median" in far["reasons"][0]
    other = cc.compare_pair(a, _walk(2), "a", "b")
    assert other["verdict"] == "disagree" and abs(other["return_correlation"]) < 0.3
    later = _walk(1, start=int(a.t[-1]) + H1)
    none = cc.compare_pair(a, later, "a", "b")
    assert none["verdict"] == "insufficient_overlap" and none["overlap_bars"] == 0
    # Gaps in one source are counted, never filled from the other.
    holes = Bars("EURUSD", "H1", a.t[::2], a.open[::2], a.high[::2], a.low[::2], a.close[::2],
                 a.volume[::2], source="b")
    g = cc.compare_pair(a, holes, "a", "b")
    assert g["only_in_a"] == 199 and g["only_in_b"] == 0 and g["return_pairs"] == 0
    assert g["verdict"] == "disagree" and g["return_correlation"] is None


def test_cross_check_resamples_to_the_common_timeframe_and_validates():
    a = _walk(3, n=600)
    m30 = Bars("EURUSD", "M30", np.repeat(a.t, 2) + np.tile([0, 1800], 600),
               np.repeat(a.close, 2), np.repeat(a.close, 2), np.repeat(a.close, 2),
               np.repeat(a.close, 2), np.ones(1200), source="m")
    out = cc.check("EURUSD", [("a", a), ("m", m30)])
    assert out["timeframe"] == "H1" and out["pairs"][0]["overlap_bars"] == 600
    assert "no source is blended" in out["notes"][0]
    with pytest.raises(cc.CrossCheckError, match="needs the ECB"):
        cc.check("EURUSD", [("a", a)])
    with pytest.raises(cc.CrossCheckError, match="not GBPUSD"):
        cc.check("GBPUSD", [("a", a), ("b", a)])


def test_real_captures_kraken_eurusd_matches_ecb_and_usdjpy_does_not():
    fx = reference.parse_csv(_raw("ecb_exr_2026-11-12_2026-12-12.csv"))
    eur = cc.compare_ecb(_kraken_bars("kraken_ohlc_eurusd_h1.json", "EURUSD"), "kraken",
                         reference.pair_rates("EURUSD", fx)["rates"])
    assert eur["verdict"] == "consistent" and eur["fixings_compared"] >= 20
    assert eur["median_diff_bp"] < cc.ECB_MEDIAN_BP and eur["in_bar_range_share"] >= 0.9
    jpy = cc.compare_ecb(_kraken_bars("kraken_ohlc_usdjpy_h1.json", "USDJPY"), "kraken",
                         reference.pair_rates("USDJPY", fx)["rates"])
    assert jpy["verdict"] == "inconsistent" and jpy["median_diff_bp"] > 50


# ------------------------------------------------------------- focus rules
def test_focus_normalize_refuses_bad_targets():
    assert qf.normalize([{"instrument": "eurusd", "timeframe": "h1"}]) == [
        {"instrument": "EURUSD", "timeframe": "H1"}]
    cases = [
        ([{"instrument": "EURUSD", "timeframe": tf} for tf in ("M1", "M5", "H1", "D1")],
         "too_many_targets"),
        ([{"instrument": "NOPE", "timeframe": "H1"}], "unknown_instrument"),
        ([{"instrument": "EURUSD", "timeframe": "W1"}], "invalid_timeframe"),
        ([{"instrument": "EURUSD", "timeframe": "H1"}] * 2, "duplicate_target"),
    ]
    for targets, code in cases:
        with pytest.raises(qf.FocusError) as exc:
            qf.normalize(targets)
        assert exc.value.code == code


def test_focus_serves_lower_timeframes_that_divide_the_target():
    t = [{"instrument": "EURUSD", "timeframe": "H1"}]
    assert qf.serves(t, "EURUSD", "H1") and qf.serves(t, "EURUSD", "M1")
    assert qf.serves(t, "EURUSD", "M15") and not qf.serves(t, "EURUSD", "H4")
    assert not qf.serves(t, "GBPUSD", "H1") and not qf.serves(t, "EURUSD", "bad")
    assert qf.outside([], [("GBPUSD", "H1")]) == []
    with pytest.raises(qf.FocusError) as exc:
        qf.require(t, [("EURUSD", "M1"), ("GBPUSD", "H1")], "this cycle")
    assert exc.value.code == "outside_research_focus" and exc.value.status_code == 409
    assert exc.value.details["outside"] == ["GBPUSD H1"]


def test_focus_options_list_native_and_resampled_sources():
    opts = {o["instrument"]: o for o in qf.options(default_providers())}
    h1 = {s["provider_id"]: s for tf in opts["EURUSD"]["timeframes"] if tf["timeframe"] == "H1"
          for s in tf["sources"]}
    assert h1["kraken"]["native"] and h1["kraken"]["followable"]
    assert h1["dukascopy"]["from_timeframe"] in ("M1", "H1")
    jpy = {s["provider_id"] for tf in opts["USDJPY"]["timeframes"] for s in tf["sources"]}
    assert "kraken" not in jpy


def test_focus_universe_prefers_the_target_timeframe_and_tick_waits_for_a_focus(tmp_path):
    from research.discovery.datasets import DatasetStore
    from research.intelligence.memory import IntelligenceStore

    ds = DatasetStore(tmp_path / "ds")
    for sym, tf, n in (("EURUSD", "M1", 3000), ("EURUSD", "M15", 800), ("GBPUSD", "H1", 600)):
        ds.save(f"{sym.lower()}_{tf.lower()}", _series(sym, tf, n))
    o = orch.Orchestrator(ds, IntelligenceStore(f"sqlite:///{tmp_path / 'intel.db'}"))
    chosen, missing = o.focus_universe([{"instrument": "EURUSD", "timeframe": "H1"},
                                        {"instrument": "USDCHF", "timeframe": "H1"}])
    assert [(d["instrument"], d["timeframe"]) for d in chosen] == [("EURUSD", "M15")]
    assert chosen[0]["research_timeframe"] == "H1" and missing == ["USDCHF H1"]
    sid = o.add_schedule("focus", "autonomous_scan", {"use_focus": True, "include": []}, 300)
    assert o.tick(now=10**10) == []  # no focus source: nothing scans
    focus = [{"instrument": "GBPUSD", "timeframe": "H1"}]
    o.focus_source = lambda: focus
    queued = o.tick(now=2 * 10**10)
    assert len(queued) == 1
    job = o.store.job(queued[0])
    assert job["config"]["focus"] == focus
    assert any(s["schedule_id"] == sid for s in o.store.schedules())


def _series(sym: str, tf: str, n: int, seed: int = 0) -> Bars:
    from research.discovery.bars import timeframe_seconds

    step = timeframe_seconds(tf)
    rng = np.random.default_rng(seed)
    c = 1.1 * np.exp(np.cumsum(rng.normal(0, 0.0005, n)))
    t = 1_790_000_000 // 86400 * 86400 + np.arange(n, dtype=np.int64) * step
    return Bars(sym, tf, t, c, c * 1.0003, c * 0.9997, c, np.ones(n) * 10,
                source="dukascopy", series="synthetic")


# ------------------------------------------------------------------- API
def _app(tmp_path: Path) -> Any:
    from app.config.settings import Settings
    from app.main import create_app

    return create_app(Settings(research_data_path=str(tmp_path / "research"),
                               workflow_url=f"sqlite:///{tmp_path / 'wf.db'}"))


def _ref(app: Any, dataset_id: str) -> str:
    d = next(x for x in app.state.quant.datasets.list() if x["dataset_id"] == dataset_id)
    return f"{d['dataset_id']}@{d['version']}"


def test_policy_holds_the_five_m27_routes():
    from app.security.route_policy import POLICY

    # WP1 (2) + Master Plan v1 WP2/WP6/WP7/WP8 (10) + knowledge/reasoning (10)
    assert len(POLICY) == 436
    want = {
        ("GET", "/quant/focus/options"): ("research:read", "read", False),
        ("GET", "/quant/focus"): ("research:read", "read", False),
        ("PUT", "/quant/focus"): ("research:write", "write", True),
        ("POST", "/quant/focus/{symbol}/acquire"): ("research:write", "write", True),
        ("POST", "/quant/crosscheck"): ("research:read", "compute", True),
    }
    for key, (perm, kind, audit) in want.items():
        r = POLICY[key]
        assert (r.auth, r.permission, r.mutation, r.audit) == ("authenticated", perm, kind, audit)


def test_focus_routes_and_every_enforced_route(tmp_path):
    from fastapi.testclient import TestClient

    app = _app(tmp_path)
    app.state.discovery.intelligence.start = lambda: None  # no background research here
    q = app.state.quant
    for sym, tf, n in (("EURUSD", "M1", 3000), ("EURUSD", "H1", 600), ("GBPUSD", "H1", 600)):
        q.datasets.save(f"{sym.lower()}_{tf.lower()}", _series(sym, tf, n))
    client = TestClient(app, client=LOCAL)
    api = "/api/v1"

    opts = client.get(f"{api}/quant/focus/options").json()
    assert opts["max_targets"] == 3
    assert {o["instrument"] for o in opts["instruments"]} >= {"EURUSD", "USDCHF", "XAUUSD"}
    assert client.get(f"{api}/quant/focus").json()["targets"] == []

    # No focus: an autonomous scan and its schedules are refused.
    r = client.post(f"{api}/intelligence/autonomous/scan", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_research_focus"
    r = client.post(f"{api}/intelligence/schedules",
                    json={"name": "n", "scan": {}, "interval_s": 3600})
    assert r.status_code == 409

    bad = client.put(f"{api}/quant/focus",
                     json={"targets": [{"instrument": "NOPE", "timeframe": "H1"}]})
    assert bad.status_code == 404
    four = [{"instrument": "EURUSD", "timeframe": tf} for tf in ("M1", "M5", "H1", "D1")]
    assert client.put(f"{api}/quant/focus", json={"targets": four}).status_code == 422
    put = client.put(f"{api}/quant/focus",
                     json={"targets": [{"instrument": "eurusd", "timeframe": "H1"}]})
    assert put.status_code == 200, put.text
    focus = [{"instrument": "EURUSD", "timeframe": "H1"}]
    got = client.get(f"{api}/quant/focus").json()
    assert got["targets"] == focus and got["set_by"] and len(got["history"]) == 1

    # The scan reads the focus; include may only narrow it.
    scan = client.post(f"{api}/intelligence/autonomous/scan", json={})
    assert scan.status_code == 201, scan.text
    job = client.get(f"{api}/intelligence/jobs/{scan.json()['job']['job_id']}").json()
    assert job["config"]["focus"] == focus and job["config"]["use_focus"] is True
    out = client.post(f"{api}/intelligence/autonomous/scan", json={"include": ["GBPUSD"]})
    assert out.status_code == 409 and out.json()["error"]["code"] == "outside_research_focus"
    sch = client.post(f"{api}/intelligence/schedules",
                      json={"name": "n", "scan": {}, "interval_s": 3600})
    assert sch.status_code == 201
    stored = next(s for s in client.get(f"{api}/intelligence/schedules").json()["schedules"]
                  if s["schedule_id"] == sch.json()["schedule_id"])
    assert stored["config"]["use_focus"] is True

    # Infinity cycles: researched datasets must serve the focus.
    cyc = client.post(f"{api}/infinity/cycles", json={"datasets": [_ref(app, "gbpusd_h1")]})
    assert cyc.status_code == 409 and cyc.json()["error"]["code"] == "outside_research_focus"
    ok = client.post(f"{api}/infinity/cycles", json={"datasets": [_ref(app, "eurusd_m1")]})
    assert ok.status_code == 202, ok.text

    # Infinity programmes: the feed must serve the focus.
    feed, _ = q.feeds.create(provider_id="kraken", instrument="GBPUSD", timeframe="H1",
                             backfill_days=1.0, poll_s=3600.0, snapshot_every_s=86_400.0,
                             requested_by="test")
    prog = client.post(f"{api}/infinity/programs", json={"feed_id": feed["feed_id"]})
    assert prog.status_code == 409 and prog.json()["error"]["code"] == "outside_research_focus"

    # AMQI: named datasets must serve the focus.
    amqi = client.post(f"{api}/amqi/programs",
                       json={"name": "x", "datasets": [_ref(app, "gbpusd_h1")]})
    assert amqi.status_code == 409

    # Multi-market: at least one series must serve the focus.
    mm = client.post(f"{api}/quant/multimarket", json={"datasets": [
        dict(zip(("dataset_id", "version"), _ref(app, "gbpusd_h1").split("@"), strict=True)),
        dict(zip(("dataset_id", "version"), _ref(app, "gbpusd_h1").split("@"), strict=True)),
    ]})
    assert mm.status_code == 409 and mm.json()["error"]["code"] == "outside_research_focus"

    # Acquire a target: history and a followed feed, and no research.
    no = client.post(f"{api}/quant/focus/GBPUSD/acquire", json={})
    assert no.status_code == 409
    acq = client.post(f"{api}/quant/focus/EURUSD/acquire", json={"days": 30, "follow": True})
    assert acq.status_code == 202, acq.text
    body = acq.json()
    assert body["research_started"] is False and body["target"] == focus[0]
    hist = body["history"]["acquisition"]
    assert hist["provider_id"] == "dukascopy" and hist["instrument"] == "EURUSD"
    assert body["history"]["resample_to"] == ("H1" if hist["timeframe"] != "H1" else None)
    assert body["follow"]["feed"]["provider_id"] == "kraken"
    assert body["follow"]["feed"]["timeframe"] == "H1"

    # A focus on a pair with no stored data: AMQI with no datasets is refused.
    client.put(f"{api}/quant/focus",
               json={"targets": [{"instrument": "USDCHF", "timeframe": "H1"}]})
    empty = client.post(f"{api}/amqi/programs", json={"name": "x"})
    assert empty.status_code == 409 and empty.json()["error"]["code"] == "no_focus_data"

    # Clearing the focus restores explicit requests.
    assert client.put(f"{api}/quant/focus", json={"targets": []}).status_code == 200
    again = client.post(f"{api}/infinity/cycles", json={"datasets": [_ref(app, "gbpusd_h1")]})
    assert again.status_code == 202, again.text


def test_crosscheck_route_compares_sources_and_the_ecb(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    app = _app(tmp_path)
    q = app.state.quant
    k = _kraken_bars("kraken_ohlc_eurusd_h1.json", "EURUSD")
    q.datasets.save("eur_kraken", k)
    d = _shift(k, 0.5, "dukascopy")
    q.datasets.save("eur_duka", d)
    calls: list[tuple[str, ...]] = []

    def fake_fetch(client, currencies, start, end):  # type: ignore[no-untyped-def]
        calls.append(currencies)
        return _raw("ecb_exr_2026-11-12_2026-12-12.csv")

    monkeypatch.setattr(reference, "fetch", fake_fetch)
    client = TestClient(app, client=LOCAL)
    body = {"instrument": "EURUSD",
            "datasets": [_ref(app, "eur_kraken"), _ref(app, "eur_duka")]}
    r = client.post("/api/v1/quant/crosscheck", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["pairs"][0]["verdict"] == "agree" and out["timeframe"] == "H1"
    assert {s["verdict"] for s in out["ecb"]["by_source"]} == {"consistent"}
    assert out["holdout_cuts"] == {ref: None for ref in body["datasets"]}
    client.post("/api/v1/quant/crosscheck", json=body)
    assert calls == [("USD",)]  # cached for an hour
    same = client.post("/api/v1/quant/crosscheck",
                       json={**body, "datasets": [_ref(app, "eur_kraken")] * 2})
    assert same.status_code == 400 and "different source" in same.text
    one = client.post("/api/v1/quant/crosscheck",
                      json={**body, "datasets": [_ref(app, "eur_kraken")], "ecb": False})
    assert one.status_code == 400
