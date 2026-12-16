"""Infinity M20: extension feeds, signed order flow, the data catalogue,
holdout retirement and the verifier guard.

Providers are reached through an injected httpx MockTransport serving
generated klines; the knowledge-store tests use generated calibration
series. Nothing here is a live test and no result is presented as market
data.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from test_infinity_m9_verification import FAST, Data, _instrument, _relation
from test_phase11 import LOCAL, T0, ok_handler, transport
from test_quant_m19_feeds import NOW, Clock, build, follow_all

from ai.workflows.worker import Worker
from app.config.settings import Settings
from app.main import create_app
from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars, resample
from research.discovery.datasets import DatasetStore
from research.infinity.controls import generate
from research.infinity.holdout import HoldoutError, HoldoutRegistry
from research.infinity.verification import Verifier, VerifyConfig
from research.quant import instruments, quality
from research.quant.engine import EngineError, MarketDataEngine
from research.quant.feeds import FeedError, FeedService
from research.quant.providers import BinanceProvider, Chunk, RequestOptions
from research.quant.store import FeedRow, QuantStore

M5 = 300


def _old_hash(b: Bars) -> str:
    """The content hash as every release before M20 computed it."""
    d = hashlib.sha256()
    d.update(f"{b.instrument}|{b.timeframe}|{len(b)}".encode())
    for col in (b.t, b.open, b.high, b.low, b.close, b.volume):
        d.update(np.ascontiguousarray(col).tobytes())
    if b.spread is not None:
        d.update(np.ascontiguousarray(b.spread).tobytes())
    return d.hexdigest()


def _bars(n: int = 24, buy: np.ndarray | None = None) -> Bars:
    t = T0 + np.arange(n) * 3600
    close = 100 + np.cumsum(np.full(n, 0.1))
    return Bars("BTCUSDT", "H1", t, close, close + 1, close - 1, close, np.full(n, 10.0),
                source="binance", buy_volume=buy)


# ------------------------------------------------------------ signed flow
def test_buy_volume_is_optional_and_every_earlier_hash_is_unchanged(tmp_path: Path) -> None:
    plain = _bars()
    assert plain.buy_volume is None and plain.content_hash() == _old_hash(plain)
    buy = np.full(24, 4.0)
    buy[3] = np.nan
    flow = _bars(buy=buy)
    assert flow.content_hash() != plain.content_hash()
    assert flow.slice(2, 6).buy_volume is not None and len(flow.slice(2, 6).buy_volume) == 4
    h4 = resample(flow, "H4")
    # A bucket with an unobserved bar has no observed total; the others are sums.
    assert np.isnan(h4.buy_volume[0]) and h4.buy_volume[1] == 16.0
    ds = DatasetStore(tmp_path / "ds")
    info = ds.save("flow_test", flow)
    back = ds.load("flow_test", info.version)
    assert np.array_equal(back.buy_volume, buy, equal_nan=True)
    assert back.content_hash() == flow.content_hash()
    old = ds.save("plain_test", plain)
    assert ds.load("plain_test", old.version).buy_volume is None


def test_binance_parser_keeps_taker_buy_volume_and_quality_checks_it() -> None:
    p = BinanceProvider()
    mapping = instruments.provider_symbol("BTCUSDT", "binance")
    rows = [
        [T0 * 1000, "1", "2", "0.5", "1.5", "10", 0, "0", 3, "6.5", "0", "0"],
        [(T0 + 300) * 1000, "1", "2", "0.5", "1.5", "10", 0, "0", 3, "x", "0", "0"],
        [(T0 + 600) * 1000, "1", "2", "0.5", "1.5", "10", 0, "0", 3],
    ]
    out = p.parse(json.dumps(rows).encode(), mapping, "M5", Chunk(0, T0, T0 + 900, "k"),
                  RequestOptions())
    assert out.t == [T0, T0 + 300, T0 + 600] and out.invalid == 0
    assert out.buy_volume[0] == 6.5 and math.isnan(out.buy_volume[1])
    assert math.isnan(out.buy_volume[2])  # missing field: unobserved, never zero
    assert "taker_buy_volume" in mapping.data_types

    inst = instruments.get("BTCUSDT")
    n = 600
    good = Bars("BTCUSDT", "M5", T0 + np.arange(n) * M5, np.full(n, 100.0),
                np.full(n, 101.0), np.full(n, 99.0), np.full(n, 100.0), np.full(n, 10.0),
                source="binance", buy_volume=np.full(n, 4.0))
    a = quality.assess(good, instrument=inst, mapping=mapping)
    assert a.eligibility["order_flow_research"]["eligible"] is (a.state in (
        "accepted", "accepted_with_warnings"))
    assert a.eligibility["order_flow_research"]["observed_share"] == 1.0
    bad_buy = np.full(n, 4.0)
    bad_buy[10] = 11.0  # more taker buying than the bar's whole volume
    bad = Bars("BTCUSDT", "M5", good.t, good.open, good.high, good.low, good.close, good.volume,
               source="binance", buy_volume=bad_buy)
    b = quality.assess(bad, instrument=inst, mapping=mapping)
    assert b.state == "rejected"
    assert any(f.rule_id == "Q.buy_volume_out_of_range" and f.count == 1 for f in b.findings)
    duka = instruments.provider_symbol("EURUSD", "dukascopy")
    eur = Bars("EURUSD", "M5", good.t, good.open, good.high, good.low, good.close, good.volume)
    c = quality.assess(eur, instrument=instruments.get("EURUSD"), mapping=duka)
    assert c.eligibility["order_flow_research"]["eligible"] is False
    assert "no taker-buy volume" in c.eligibility["order_flow_research"]["reasons"][-1]


# ---------------------------------------------------------- store upgrade
def test_an_m19_sqlite_database_gains_the_new_columns_without_losing_rows(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'q.db'}"
    svc, _ = build(tmp_path)
    feed, _ = svc.create(provider_id="binance", instrument="BTCUSDT", timeframe="M5",
                         backfill_days=0.1)
    eng = create_engine(url)
    with eng.begin() as c:  # the table as an M19 phone wrote it
        c.execute(text('ALTER TABLE quant_feeds DROP COLUMN "extends"'))
        c.execute(text('ALTER TABLE quant_feeds DROP COLUMN "until"'))
    assert {"extends", "until"}.isdisjoint(c["name"] for c in inspect(eng).get_columns(
        "quant_feeds"))
    eng.dispose()
    svc.store.engine.dispose()
    store = QuantStore(url)
    cols = {c["name"] for c in inspect(store.engine).get_columns("quant_feeds")}
    assert {"extends", "until"} <= cols
    with store.tx() as s:
        row = s.get(FeedRow, feed["feed_id"])
        assert row is not None and row.extends is None and row.until is None
    assert QuantStore(url).engine is not None  # a second open adds nothing


# ---------------------------------------------------------- extension feeds
def _base(svc: FeedService, days: int = 3, symbol: str = "BTCUSDT") -> str:
    acq, _ = svc.acquisitions.create(provider_id="binance", instrument=symbol, timeframe="M5",
                                     start=T0, end=T0 + days * 86400)
    out = svc.acquisitions.step(acq["acquisition_id"], budget_s=120)
    assert out["done"] and out["status"] == "completed" and out["dataset_version"]
    return f"{out['dataset_id']}@{out['dataset_version']}"


def test_an_extension_feed_continues_a_version_exactly_and_stops_at_until(
    tmp_path: Path,
) -> None:
    svc, _ = build(tmp_path)
    label = _base(svc)
    did, ver = label.split("@")
    base = svc.datasets.load(did, ver)
    until = T0 + 5 * 86400
    feed, created = svc.create(provider_id="binance", instrument="BTCUSDT", timeframe="M5",
                               extends=label, until=until)
    assert created and feed["start"] == int(base.t[-1]) + M5 == T0 + 3 * 86400
    assert feed["extends"] == label and feed["until"] == until and feed["schedule_id"] is None
    actions = follow_all(svc, feed["feed_id"])
    assert "snapshot" in actions and actions[-1] == "reached_until"
    f = svc.get(feed["feed_id"])
    assert f["status"] == "stopped" and f["cursor"] == until and f["rows"] == 2 * 288
    assert f["snapshots"] == 1  # one snapshot, at the bound
    snap = svc.snapshots(feed["feed_id"])[0]
    assert snap["dataset_id"] == did and snap["parent"] == label
    ext = svc.datasets.load(did, snap["version"])
    assert len(ext) == len(base) + 2 * 288 and int(ext.t[-1]) == until - M5
    for k in ("t", "open", "high", "low", "close", "volume"):
        assert np.array_equal(getattr(ext, k)[: len(base)], getattr(base, k)), k
    assert np.all(np.diff(ext.t) == M5)
    assert ext.buy_volume is not None and np.isfinite(ext.buy_volume[len(base):]).all()
    prov = svc.store.provenance(did, snap["version"])
    assert prov["relation"] == "extends" and prov["parent"] == label
    assert prov["parameters"]["extends"] == label and prov["parameters"]["until"] == until
    assert svc.datasets.get(did, snap["version"]).manifest["parent"] == label
    detail = svc.detail(feed["feed_id"])
    assert detail["base"]["dataset"] == label and detail["base"]["rows"] == len(base)
    assert detail["next_range"] is None
    # The same request again returns the finished feed; nothing is fetched twice.
    again, created = svc.create(provider_id="binance", instrument="BTCUSDT", timeframe="M5",
                                extends=label, until=until)
    assert created is False and again["feed_id"] == feed["feed_id"]
    # A later bound is a different request and continues from the same base.
    later, created = svc.create(provider_id="binance", instrument="BTCUSDT", timeframe="M5",
                                extends=label, until=until + 86400)
    assert created and later["start"] == feed["start"]


def test_extension_feeds_refuse_what_would_not_be_the_same_series(tmp_path: Path) -> None:
    svc, _ = build(tmp_path)
    label = _base(svc)
    ok = {"provider_id": "binance", "instrument": "BTCUSDT", "timeframe": "M5",
          "extends": label}

    def code(**kw: Any) -> tuple[str, int]:
        with pytest.raises(FeedError) as e:
            svc.create(**(ok | kw))
        return e.value.code, e.value.status_code

    assert code(instrument="ETHUSDT")[0] == "extension_mismatch"
    assert code(timeframe="M15") == ("extension_mismatch", 409)
    assert code(extends="nope") == ("invalid_request", 400)
    assert code(extends="missing@v1") == ("unknown_dataset", 404)
    safe_end = (int(NOW) - 60) - (int(NOW) - 60) % M5
    assert code(until=safe_end + M5)[0] == "invalid_request"  # not settled yet
    assert code(until=T0 + 5 * 86400 + 7)[0] == "invalid_request"  # off the bar grid
    assert code(until=T0 + 86400)[0] == "invalid_request"  # before the feed start
    # A provider that cannot follow live may still serve a bounded extension, but only
    # of its own series.
    assert code(provider_id="dukascopy", instrument="EURUSD", timeframe="M1",
                extends=label)[0] == "provider_not_followable"
    assert code(provider_id="dukascopy", instrument="EURUSD", timeframe="M1",
                until=T0 + 5 * 86400)[0] == "extension_mismatch"
    small = FeedService(svc.store, svc.datasets, type(svc.acquisitions)(
        svc.store, svc.datasets, svc.acquisitions.root, svc.acquisitions.providers,
        type(svc.acquisitions.limits)(max_bars=1000),
        client_factory=transport(ok_handler), sleep=lambda s: None, clock=svc.clock))
    with pytest.raises(FeedError) as e:
        small.create(**ok, until=T0 + 6 * 86400)
    assert e.value.code == "range_too_large"


def test_a_snapshot_that_would_change_its_base_is_refused(tmp_path: Path,
                                                          monkeypatch: Any) -> None:
    svc, _ = build(tmp_path)
    label = _base(svc)
    feed, _ = svc.create(provider_id="binance", instrument="BTCUSDT", timeframe="M5",
                         extends=label, until=T0 + 4 * 86400)
    real = svc.acquisitions.segment

    def overlapping(aid: str) -> Any:
        part, stats = real(aid)
        part.t[0] = T0 + 600  # a row inside the base, as a misbehaving source might send
        return part, stats

    monkeypatch.setattr(svc.acquisitions, "segment", overlapping)
    with pytest.raises(FeedError) as e:
        follow_all(svc, feed["feed_id"])
    assert e.value.code == "snapshot_prefix_broken" and e.value.status_code == 409
    assert svc.snapshots(feed["feed_id"]) == []


# -------------------------------------------------------------- catalogue
def test_the_catalogue_and_resolver_read_every_source_together(tmp_path: Path) -> None:
    svc, _ = build(tmp_path)
    label = _base(svc)
    eng = MarketDataEngine(svc.store, svc.datasets, svc.acquisitions.providers, svc)
    cat = eng.catalogue("BTCUSDT")
    entry = next(e for e in cat["entries"] if e["timeframe"] == "M5")
    assert entry["freshest"] == label and entry["datasets"][0]["flow"] is True
    assert entry["datasets"][0]["spread"] is False
    src = {s["provider_id"]: s for s in entry["sources"]}
    assert src["binance"]["capabilities"] == {"spread": False, "flow": True, "ticks": False,
                                              "follow": True}
    r = eng.resolve("BTCUSDT", "M5", ["flow"], T0, T0 + 3 * 86400)
    assert r["chosen"] == "binance" and r["stored_versions_covering"] == [label]
    assert eng.resolve("BTCUSDT", "M5", ["flow"], T0, T0 + 9 * 86400)[
        "stored_versions_covering"] == []
    eur = eng.resolve("EURUSD", "M1", ["spread"])
    assert eur["chosen"] in ("dukascopy_ticks", "mt5_export")
    assert eng.resolve("EURUSD", "M1", ["spread", "follow"])["chosen"] == "dukascopy_ticks"
    none = eng.resolve("EURUSD", "M1", ["flow"])
    assert none["chosen"] is None and "taker-buy volume" in none["reason"]
    with pytest.raises(EngineError):
        eng.resolve("EURUSD", "M1", ["magic"])
    with pytest.raises(EngineError) as e:
        eng.resolve("NOPE", "M1")
    assert e.value.status_code == 404


# ---------------------------------------------------------------- the API
def test_api_bounded_extension_runs_once_without_a_schedule(tmp_path: Path) -> None:
    app = create_app(Settings(research_data_path=str(tmp_path / "research"),
                              workflow_url=f"sqlite:///{tmp_path / 'wf.db'}"))
    acq = app.state.quant.acquisitions
    acq.client_factory = transport(ok_handler)
    acq.live = False
    acq.sleep = lambda s: None
    client = TestClient(app, client=LOCAL)
    a, _ = acq.create(provider_id="binance", instrument="BTCUSDT", timeframe="M5",
                      start=T0, end=T0 + 2 * 86400)
    out = acq.step(a["acquisition_id"], budget_s=120)
    label = f"{out['dataset_id']}@{out['dataset_version']}"
    body = {"provider_id": "binance", "instrument": "BTCUSDT", "timeframe": "M5",
            "extends": label, "until": T0 + 3 * 86400}
    res = client.post("/api/v1/quant/feeds", json=body)
    assert res.status_code == 201, res.text
    feed = res.json()["feed"]
    assert feed["schedule_id"] is None and feed["extends"] == label
    w = Worker(app.state.workflows.engine, None, worker_id="m20", reconcile_every_s=0.2)
    for _ in range(100):
        w.tick(block_ms=0)
        w.drain(10)
        if client.get(f"/api/v1/quant/feeds/{feed['feed_id']}").json()["status"] == "stopped":
            break
        time.sleep(0.05)
    got = client.get(f"/api/v1/quant/feeds/{feed['feed_id']}").json()
    assert got["status"] == "stopped" and got["rows"] == 288 and got["snapshots"] == 1
    assert got["base"]["rows"] == 2 * 288 and got["snapshot_log"][0]["parent"] == label
    assert app.state.workflows.scheduler.list() == [] or all(
        s["inputs"].get("feed_id") != feed["feed_id"] for s in app.state.workflows.scheduler.list()
    )
    bad = client.post("/api/v1/quant/feeds", json={**body, "extends": "no spaces allowed"})
    assert bad.status_code == 422
    cat = client.get("/api/v1/quant/catalogue", params={"instrument": "BTCUSDT"}).json()
    m5 = next(e for e in cat["entries"] if e["timeframe"] == "M5")
    assert m5["freshest"].startswith(out["dataset_id"] + "@") and m5["feeds"]
    res = client.get("/api/v1/quant/resolve", params={"instrument": "BTCUSDT",
                                                      "timeframe": "H1", "needs": "flow"})
    assert res.status_code == 200 and res.json()["chosen"] == "binance"
    bad = client.get("/api/v1/quant/resolve", params={"instrument": "BTCUSDT",
                                                      "timeframe": "H1", "needs": "x"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_request"


# --------------------------------------------------------------- holdouts
def test_retirement_ends_a_holdout_on_purpose_and_frees_its_rows() -> None:
    store = KnowledgeStore("sqlite://")
    b = generate("random_walk", 3000, 1)
    reg = HoldoutRegistry(store)
    h = reg.register(dataset_id="rw", version="v1", bars=b, holdout_start=int(b.t[2500]),
                     budget=3)
    reg.evaluate(h["record_id"], config={"q": 1}, bars=b, fn=lambda bars, i: {"n": i})
    assert reg.active_cut(b.instrument, b.timeframe) == int(b.t[2500])
    with pytest.raises(HoldoutError) as e:
        reg.retire(h["record_id"], "too short", actor="t")
    assert e.value.code == "holdout_reason_required"
    got = reg.retire(h["record_id"], "a forward holdout on newer bars replaces it", actor="t")
    assert got["status"] == "retired" and got["retired_at"] is not None
    assert got["invalidations"][0]["retired"] is True
    assert got["distinct_configurations"] == 1  # earlier accesses stay as recorded
    assert reg.active_cut(b.instrument, b.timeframe) is None
    with pytest.raises(HoldoutError) as e:
        reg.evaluate(h["record_id"], config={"q": 2}, bars=b, fn=lambda bars, i: {})
    assert e.value.code == "holdout_retired"
    with pytest.raises(HoldoutError) as e:
        reg.retire(h["record_id"], "a forward holdout on newer bars replaces it", actor="t")
    assert e.value.code == "holdout_not_active"
    # An invalidated holdout stays invalidated: retirement is not a way to clean it.
    h2 = reg.register(dataset_id="rw", version="v1", bars=b, holdout_start=int(b.t[2600]))
    reg.invalidate(h2["record_id"], "contaminated in a test")
    with pytest.raises(HoldoutError):
        reg.retire(h2["record_id"], "a forward holdout on newer bars replaces it", actor="t")
    assert reg.get(h2["record_id"])["status"] == "invalidated"
    assert store.verify(got["invalidations"][0]["record_id"])


def test_the_verifier_never_reads_an_earlier_active_holdout_through_a_later_one() -> None:
    store = KnowledgeStore("sqlite://")
    data = Data()
    a = data.put("ar@v1", _instrument(generate("colored_noise_pos", 9000, 41), "SYN_AR"))
    reg = HoldoutRegistry(store)
    early = reg.register(dataset_id="ar", version="v1", bars=a, holdout_start=int(a.t[6000]))
    late = reg.register(dataset_id="ar", version="v1", bars=a, holdout_start=int(a.t[7500]))
    rid = _relation(store, a.slice(0, 6000), "ar@v1", "logret")
    v = Verifier(store, data.load)
    cfg = VerifyConfig(**{**FAST.as_dict(), "holdout_id": late["record_id"]})
    rep = v.run(rid, cfg)
    ho = rep["payload"]["evidence"]["holdout"]
    assert ho["status"] == "not_run_earlier_holdout_active", ho
    assert early["record_id"] in ho["reason"]
    # The research stages stopped before the earlier holdout, not the named one.
    assert rep["data_end"] < int(a.t[6000])
    for h in (early, late):
        got = reg.get(h["record_id"])
        assert got["status"] == "active" and got["distinct_configurations"] == 0
    # After a recorded retirement the later holdout is used, and only its own rows.
    reg.retire(early["record_id"], "replaced by the later holdout in this test", actor="t")
    rep2 = Verifier(store, data.load).run(rid, cfg)
    ho2 = rep2["payload"]["evidence"]["holdout"]
    assert ho2["status"] == "evaluated" and ho2["holdout"] == late["record_id"]
    assert ho2["result"]["holdout_rows"] == 1500
    assert rep2["data_end"] < int(a.t[7500])
    # The earlier holdout's own record was never evaluated.
    assert reg.get(early["record_id"])["distinct_configurations"] == 0


def test_m20_routes_are_in_the_policy_and_retire_needs_research_write(tmp_path: Path) -> None:
    from test_phase14_api import Env

    from app.security.route_policy import POLICY

    # M19 had 389 entries; M20 added catalogue, resolve and retire (M21's count
    # is checked in test_infinity_m21).
    m20 = {("GET", "/quant/catalogue"), ("GET", "/quant/resolve"),
           ("POST", "/infinity/holdouts/{holdout_id}/retire")}
    assert m20 <= set(POLICY)
    later = ("/infinity/physics", "/intelligence/regimes/timeline", "/quant/microstructure",
             "/quant/replays", "/quant/costs", "/ai/models/selection", "/infinity/programs",
             "/quant/focus", "/quant/crosscheck", "/quant/acquire-best",
             # Master Plan v1 WP2/WP6/WP7/WP8 routes (added after M20)
             "/quant/tests", "/quant/command/summary", "/infinity/focus-run",
             "/infinity/graph", "/infinity/improve/summary",
             # Master science knowledge and reasoning routes (added after M20)
             "/knowledge", "/reasoning")
    assert len(POLICY) - len([k for k in POLICY if k[1].startswith(later)]) == 392
    pol = POLICY[("POST", "/infinity/holdouts/{holdout_id}/retire")]
    assert (pol.permission, pol.mutation, pol.audit) == ("research:write", "write", True)
    for path in ("/quant/catalogue", "/quant/resolve"):
        assert POLICY[("GET", path)].permission == "research:read"
    env = Env(tmp_path)
    url = "/api/v1/infinity/holdouts/kr_missing/retire"
    body = {"reason": "a forward holdout replaces it"}
    assert env.call("POST", url, json=body).status_code == 401
    assert env.call("POST", url, env.h("observer"), json=body).status_code == 403
    res = env.call("POST", url, env.h("researcher"), json=body)
    assert res.status_code == 404 and res.json()["error"]["code"] == "holdout_not_found"
    short = env.call("POST", url, env.h("researcher"), json={"reason": "no"})
    assert short.status_code == 422
    assert env.call("GET", "/api/v1/quant/catalogue", env.h("observer")).status_code == 200


@pytest.mark.skipif(
    not __import__("os").environ.get("THANOS_TEST_POSTGRES_URL", "").strip(),
    reason="THANOS_TEST_POSTGRES_URL is not set",
)
def test_postgres_migration_0011_adds_and_removes_only_two_columns(monkeypatch: Any) -> None:
    import os

    from alembic import command
    from alembic.config import Config

    url = os.environ["THANOS_TEST_POSTGRES_URL"].strip()
    backend = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("THANOS_DATABASE_URL", url)
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    cols = {c["name"] for c in inspect(eng).get_columns("quant_feeds")}
    assert {"extends", "until"} <= cols
    command.downgrade(cfg, "0010_quant_feeds")
    after = {c["name"] for c in inspect(eng).get_columns("quant_feeds")}
    assert after == cols - {"extends", "until"}
    command.upgrade(cfg, "head")
    store = QuantStore(url, create=False)
    clock = Clock(NOW)
    eng.dispose()
    assert store.engine is not None and clock() == NOW
    store.engine.dispose()


def test_a_later_version_that_only_adds_flow_keeps_the_candidate_version_a_prefix() -> None:
    # Found in the CP-033 real run: an extension carries taker-buy volume (NaN on the
    # base rows), and the prefix check compared that column too, rejecting every
    # candidate as "data integrity failed: gaps".
    store = KnowledgeStore("sqlite://")
    data = Data()
    full = _instrument(generate("colored_noise_pos", 7000, 43), "SYN_FLOW")
    v1 = data.put("fl@v1", full.slice(0, 5000))
    buy = np.full(7000, np.nan)
    buy[5000:] = full.volume[5000:] * 0.5
    v2 = full.slice(0, 7000)
    v2.buy_volume = buy
    data.put("fl@v2", v2)
    rid = _relation(store, v1, "fl@v1", "logret")
    cfg = VerifyConfig(**{**FAST.as_dict(), "dataset": "fl@v2"})
    rep = Verifier(store, data.load).run(rid, cfg)
    integ = rep["payload"]["stages"]["integrity"]
    vc = rep["payload"]["evidence"]["version_substitution"]
    assert integ["passed"] is True and vc["candidate_version_is_prefix"] is True
    assert vc["columns_added_by_later_version"] == ["buy_volume"]
    assert not any(r.startswith("data integrity failed") for r in rep["payload"]["reasons"])
    # A later version that changes a row the candidate saw is still refused, and the
    # reason names the cause instead of listing gaps.
    bad = full.slice(0, 7000)
    bad.close = bad.close.copy()
    bad.close[100] *= 1.01
    bad.high = np.maximum(bad.high, bad.close)
    data.put("fl@v3", bad)
    rep3 = Verifier(store, data.load).run(
        rid, VerifyConfig(**{**FAST.as_dict(), "dataset": "fl@v3"}))
    assert rep3["payload"]["verdict"] == "rejected"
    assert rep3["payload"]["reasons"] == ["data integrity failed: fl@v1 is not a prefix of fl@v3"]
