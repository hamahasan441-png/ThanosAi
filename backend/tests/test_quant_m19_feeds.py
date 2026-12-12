"""M19b: live market data feeds.

Providers are reached through an injected httpx MockTransport that serves
generated klines and tick files, and the clock is a test clock, so nothing
here is a live test and no result is presented as market data.
"""

from __future__ import annotations

import lzma
import struct
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_phase11 import LOCAL, T0, klines, ok_handler, transport

from ai.workflows.adapters import Capabilities, build_registry
from ai.workflows.worker import Worker
from app.config.settings import Settings
from app.main import create_app
from research.discovery.datasets import DatasetStore
from research.quant.acquisition import AcquisitionService
from research.quant.feeds import (
    LEASE_S,
    MAX_SEGMENT_ATTEMPTS,
    FeedError,
    FeedLimits,
    FeedService,
    merge_gaps,
)
from research.quant.providers import default_providers
from research.quant.store import FeedGapRow, QuantStore, QuantStoreError

M5 = 300
NOW = T0 + 10 * 86400 + 1800 + 17  # 10 days after T0, 30 min 17 s past the hour


class Clock:
    def __init__(self, t: float) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def build(
    tmp_path: Path, handler: Any = ok_handler, clock: Clock | None = None, **limits: Any
) -> tuple[FeedService, Clock]:
    clock = clock or Clock(NOW)
    store = QuantStore(f"sqlite:///{tmp_path / 'q.db'}")
    datasets = DatasetStore(tmp_path / "datasets")
    acq = AcquisitionService(
        store,
        datasets,
        tmp_path / "quant",
        default_providers(None),
        client_factory=transport(handler),
        sleep=lambda s: None,
        clock=clock,
    )
    return FeedService(store, datasets, acq, FeedLimits(**limits)), clock


def btc_feed(svc: FeedService, **kw: Any) -> dict[str, Any]:
    feed, created = svc.create(
        provider_id="binance", instrument="BTCUSDT", timeframe="M5", backfill_days=1, **kw
    )
    assert created
    return feed


def follow_all(svc: FeedService, feed_id: str, owner: str = "test", n: int = 50) -> list[str]:
    actions: list[str] = []
    for _ in range(n):
        out = svc.follow(feed_id, owner, budget_s=60)
        actions += out["actions"]
        if out["done"]:
            return actions
    raise AssertionError("follow did not finish")


# ---------------------------------------------------------------- follow
def test_feed_records_closed_bars_then_snapshots_and_extends(tmp_path: Path) -> None:
    ends: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        ends.append((int(dict(req.url.params)["endTime"]) + 1) // 1000)
        return ok_handler(req)

    svc, clock = build(tmp_path, handler)
    feed = btc_feed(svc)
    closed = (int(NOW) - 60) - (int(NOW) - 60) % M5
    assert feed["cursor"] == feed["start"] == closed - 86400 and feed["align_s"] == M5
    actions = follow_all(svc, feed["feed_id"])
    assert actions[:2] == ["recorded", "up_to_date"] and "snapshot" in actions
    feed = svc.get(feed["feed_id"])
    assert feed["cursor"] == closed and feed["rows"] == 288 and feed["gaps"] == 0
    # Every request ended at a bar boundary that had closed at least a minute before.
    assert max(ends) <= NOW - 60 and all(e % M5 == 0 for e in ends)
    snap = svc.snapshots(feed["feed_id"])[0]
    bars = svc.datasets.load(snap["dataset_id"], snap["version"], allow_rejected=True)
    assert len(bars) == 288 and int(bars.t[-1]) + M5 == closed and snap["parent"] is None
    prov = svc.store.provenance(snap["dataset_id"], snap["version"])
    assert prov["parameters"]["feed_id"] == feed["feed_id"] and prov["relation"] is None
    assert svc.store.latest_assessment(snap["dataset_id"], snap["version"])
    # The segment acquisition was fetched with the ledger but registered nothing itself.
    seg = svc.segments(feed["feed_id"])[0]
    acq = svc.store.acquisition(seg["acquisition_id"])
    assert acq["status"] == "completed" and acq["dataset_id"] is None
    assert acq["report"]["registered"] is False and acq["requested_by"].startswith("feed:")

    clock.t += 3600  # an hour later: twelve new closed bars, no snapshot yet
    actions = follow_all(svc, feed["feed_id"])
    assert actions == ["recorded", "up_to_date"]
    feed = svc.get(feed["feed_id"])
    assert feed["rows"] == 300 and feed["rows_since_snapshot"] == 12
    svc.request_snapshot(feed["feed_id"])
    assert "snapshot" in follow_all(svc, feed["feed_id"])
    second = svc.snapshots(feed["feed_id"])[0]
    assert second["parent"] == f"{snap['dataset_id']}@{snap['version']}"
    assert svc.store.provenance(second["dataset_id"], second["version"])["relation"] == "extends"
    both = svc.datasets.load(second["dataset_id"], second["version"], allow_rejected=True)
    assert len(both) == 300 and np.all(np.diff(both.t) == M5)
    assert np.array_equal(both.close[:288], bars.close)
    with pytest.raises(FeedError) as err:
        svc.request_snapshot(feed["feed_id"])
    assert err.value.code == "nothing_new"
    clock.t += 86400 + 3600  # a day later the scheduled snapshot is due by itself
    assert "snapshot" in follow_all(svc, feed["feed_id"])


def test_missing_bars_go_to_the_gap_ledger_and_are_not_filled(tmp_path: Path) -> None:
    svc, _ = build(tmp_path)
    feed = btc_feed(svc)
    hole = (feed["start"] + 7200, feed["start"] + 7200 + 3600)
    svc.acquisitions.client_factory = transport(
        lambda r: httpx.Response(200, content=klines(r, gap=hole))
    )
    follow_all(svc, feed["feed_id"])
    gaps = svc.gaps(feed["feed_id"])
    assert [(g["start"], g["end"], g["kind"]) for g in gaps] == [(*hole, "missing_bars")]
    snap = svc.snapshots(feed["feed_id"])[0]
    bars = svc.datasets.load(snap["dataset_id"], snap["version"], allow_rejected=True)
    assert len(bars) == 288 - 12 and not np.any((bars.t >= hole[0]) & (bars.t < hole[1]))
    assert svc.detail(feed["feed_id"])["gap_summary"]["missing_bars"] == {
        "count": 1, "seconds": 3600
    }
    with pytest.raises(QuantStoreError), svc.store.tx() as s:
        row = s.query(FeedGapRow).first()
        row.end = row.start  # gaps are evidence: never edited, never removed
        s.flush()


def test_rate_limited_chunks_are_retried_then_recorded_as_unfetched(tmp_path: Path) -> None:
    state = {"limited": True}

    def handler(req: httpx.Request) -> httpx.Response:
        start = int(dict(req.url.params)["startTime"]) // 1000
        if state["limited"] and start >= NOW - 20 * 3600:  # all but the first chunk
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, content=klines(req))

    svc, clock = build(tmp_path, handler)
    feed, _ = svc.create(
        provider_id="binance", instrument="ETHUSDT", timeframe="M1", backfill_days=1
    )
    fid = feed["feed_id"]
    for attempt in range(1, MAX_SEGMENT_ATTEMPTS):
        assert follow_all(svc, fid) == ["retry_later"]
        f = svc.get(fid)
        assert f["segment_attempts"] == attempt and f["cursor"] == f["start"] and f["rows"] == 0
        clock.t += 1  # the same segment: the range does not grow while it is retried
    actions = follow_all(svc, fid)
    assert actions[0] == "recorded" and "snapshot" in actions
    f = svc.get(fid)
    assert f["rows"] == 1000 and f["segment_attempts"] == 0  # the first chunk is real data
    (gap,) = svc.gaps(fid)
    assert gap["kind"] == "unfetched" and "rate_limited after 3 polls" in gap["reason"]
    snap = svc.snapshots(fid)[0]
    assert snap["quality_state"] not in ("accepted", "accepted_with_warnings")
    state["limited"] = False
    clock.t += 600
    assert follow_all(svc, fid)[0] == "recorded"  # the feed moves on from its new cursor


def test_pause_resume_stop_and_limits(tmp_path: Path) -> None:
    svc, _ = build(tmp_path, max_feeds=2)
    feed = btc_feed(svc)
    fid = feed["feed_id"]
    again, created = svc.create(
        provider_id="binance", instrument="btc/usdt", timeframe="m5", backfill_days=3
    )
    assert created is False and again["feed_id"] == fid
    svc.pause(fid)
    out = svc.follow(fid, "w")
    assert out["actions"] == ["feed_paused"] and svc.get(fid)["acquisition_id"] is None
    with pytest.raises(FeedError):
        svc.pause(fid)
    svc.resume(fid)
    assert "recorded" in follow_all(svc, fid)
    svc.create(provider_id="binance", instrument="ETHUSDT", timeframe="M5", backfill_days=0)
    with pytest.raises(FeedError) as err:
        svc.create(provider_id="binance", instrument="ETHUSDT", timeframe="H1")
    assert err.value.code == "too_many_feeds" and err.value.status_code == 429
    stopped = svc.stop(fid)
    assert stopped["status"] == "stopped" and stopped["stopped_at"]
    assert svc.follow(fid, "w")["actions"] == ["feed_stopped"]
    with pytest.raises(FeedError):
        svc.stop(fid)
    # A stopped feed keeps its record; a new feed for the same series is a new feed.
    new, created = svc.create(provider_id="binance", instrument="BTCUSDT", timeframe="M5")
    assert created and new["feed_id"] != fid and svc.get(fid)["rows"] == 288


def test_validation_refuses_unfollowable_and_bad_requests(tmp_path: Path) -> None:
    svc, _ = build(tmp_path)
    cases = [
        ({"provider_id": "dukascopy", "instrument": "EURUSD", "timeframe": "M1"},
         "provider_not_followable"),
        ({"provider_id": "mt5_export", "instrument": "XAUUSD", "timeframe": "M5"},
         "provider_not_followable"),
        ({"provider_id": "nope", "instrument": "EURUSD", "timeframe": "M1"}, "unknown_provider"),
        ({"provider_id": "dukascopy_ticks", "instrument": "EURUSD", "timeframe": "M5"},
         "unsupported_timeframe"),
        ({"provider_id": "binance", "instrument": "EURUSD", "timeframe": "M5"},
         "unsupported_instrument"),
        ({"provider_id": "binance", "instrument": "BTCUSDT", "timeframe": "M5", "poll_s": 10},
         "invalid_request"),
        ({"provider_id": "binance", "instrument": "BTCUSDT", "timeframe": "M5",
          "backfill_days": 400}, "invalid_request"),
    ]
    for kw, code in cases:
        with pytest.raises(FeedError) as err:
            svc.create(**kw)
        assert err.value.code == code, kw
    assert svc.list() == []
    feed = btc_feed(svc, poll_s=60)
    with pytest.raises(FeedError) as err:
        svc.request_snapshot(feed["feed_id"])
    assert err.value.code == "feed_empty"


def test_a_crashed_poll_is_resumed_from_its_ledger_after_the_lease(tmp_path: Path) -> None:
    hits: dict[str, int] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        hits[str(req.url)] = hits.get(str(req.url), 0) + 1
        return ok_handler(req)

    svc, clock = build(tmp_path, handler)
    feed, _ = svc.create(
        provider_id="binance", instrument="BTCUSDT", timeframe="M1", backfill_days=2
    )
    fid = feed["feed_id"]
    first = svc.follow(fid, "worker-a", budget_s=0)  # one chunk, then the worker dies
    assert first["done"] is False
    aid = svc.get(fid)["acquisition_id"]
    assert svc.store.acquisition(aid)["chunks_done"] == 1
    # A new process: fresh services over the same database and raw store.
    svc2, _ = build(tmp_path, handler, clock)
    assert svc2.follow(fid, "worker-b")["actions"] == ["busy"]
    clock.t += LEASE_S + 1
    actions = follow_all(svc2, fid, owner="worker-b")
    seg = svc2.segments(fid)[0]
    assert actions[0] == "recorded" and seg["rows"] == 2 * 1440
    assert seg["acquisition_id"] == aid  # the same ledger, not a second fetch
    assert all(n == 1 for n in hits.values())


def test_tick_feed_keeps_the_measured_spread_and_records_quiet_hours(tmp_path: Path) -> None:
    def tick_file(hour_start: int) -> bytes:
        recs = []
        for m in range(60):
            bid = 110_000 + m
            recs.append(struct.pack(">3I2f", m * 60_000, bid + 2 + m % 3, bid, 1.0, 1.0))
        return lzma.compress(b"".join(recs), format=lzma.FORMAT_ALONE)

    quiet = {NOW - NOW % 3600 - 3 * 3600}  # one empty hour file

    def handler(req: httpx.Request) -> httpx.Response:
        parts = req.url.path.split("/")  # /datafeed/EURUSD/YYYY/MM0/DD/HHh_ticks.bi5
        from datetime import datetime, timezone

        hour = int(datetime(int(parts[3]), int(parts[4]) + 1, int(parts[5]), int(parts[6][:2]),
                            tzinfo=timezone.utc).timestamp())
        if hour in quiet:
            return httpx.Response(200, content=b"")
        return httpx.Response(200, content=tick_file(hour))

    svc, _ = build(tmp_path, handler)
    feed, _ = svc.create(
        provider_id="dukascopy_ticks", instrument="EURUSD", timeframe="M1", backfill_days=0.25
    )
    assert feed["align_s"] == 3600 and feed["settle_s"] == 3600
    # The newest hour read had ended at least an hour before.
    assert feed["start"] % 3600 == 0
    follow_all(svc, feed["feed_id"])
    f = svc.get(feed["feed_id"])
    assert f["cursor"] == (int(NOW) - 3600) - (int(NOW) - 3600) % 3600
    hours = (f["cursor"] - f["start"]) // 3600
    assert f["rows"] == 60 * (hours - 1)
    (gap,) = svc.gaps(feed["feed_id"])
    assert gap["kind"] == "no_data" and gap["start"] == min(quiet)
    snap = svc.snapshots(feed["feed_id"])[0]
    bars = svc.datasets.load(snap["dataset_id"], snap["version"], allow_rejected=True)
    assert bars.spread is not None and set(np.round(bars.spread * 1e5).astype(int)) == {2, 3, 4}


def test_gap_merge() -> None:
    gaps = [(10, 20, "no_data", "a"), (0, 10, "no_data", "b"), (20, 30, "missing_bars", "c"),
            (30, 40, "missing_bars", "d"), (50, 60, "missing_bars", "e")]
    assert merge_gaps(gaps) == [(0, 20, "no_data", "b"), (20, 40, "missing_bars", "c"),
                                (50, 60, "missing_bars", "e")]


# ------------------------------------------------------- workflow and API
def test_follow_task_is_registered_with_declared_permissions() -> None:
    reg = build_registry(Capabilities())
    spec = reg.get("market_data.follow")
    assert spec is not None and reg.configured("market_data.follow") is False
    assert set(spec.permissions) == {"network_read", "research_compute"}
    assert spec.poll is not None and spec.idempotent and not spec.approval_required


def _app(tmp_path: Path) -> Any:
    app = create_app(
        Settings(
            research_data_path=str(tmp_path / "research"),
            workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
        )
    )
    acq = app.state.quant.acquisitions
    acq.client_factory = transport(ok_handler)
    acq.live = False
    acq.sleep = lambda s: None
    return app


def test_api_feed_runs_in_the_worker_on_its_schedule(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    st = client.get("/api/v1/quant/status").json()
    # M27 adds Kraken H1 (and its other intervals) as a followable source.
    assert st["followable_providers"] == ["binance", "dukascopy_ticks", "kraken"]
    body = {"provider_id": "binance", "instrument": "BTCUSDT", "timeframe": "M5",
            "backfill_days": 1, "poll_s": 600}
    res = client.post("/api/v1/quant/feeds", json=body)
    assert res.status_code == 201, res.text
    feed = res.json()["feed"]
    fid = feed["feed_id"]
    wf = app.state.workflows
    sch = wf.scheduler.get(feed["schedule_id"])
    assert sch["workflow_id"] == "quant.follow" and sch["interval_s"] == 600 and sch["enabled"]
    assert sch["inputs"] == {"feed_id": fid}
    w = Worker(wf.engine, None, worker_id="feed-test", reconcile_every_s=0.2)
    for _ in range(100):
        w.tick(block_ms=0)
        w.drain(10)
        if client.get(f"/api/v1/quant/feeds/{fid}").json()["snapshots"]:
            break
        time.sleep(0.05)
    got = client.get(f"/api/v1/quant/feeds/{fid}").json()
    assert got["rows"] == 288 and got["snapshots"] == 1 and got["places_orders"] is False
    snap = got["snapshot_log"][0]
    lineage = client.get(
        f"/api/v1/quant/datasets/{snap['dataset_id']}/{snap['version']}/lineage"
    ).json()
    assert lineage["provenance"]["parameters"]["feed_id"] == fid
    events = wf.engine.list_events(event_type="quant.feed.snapshot")
    assert [e["payload"]["feed_id"] for e in events] == [fid]
    assert client.post(f"/api/v1/quant/feeds/{fid}/pause").json()["status"] == "paused"
    assert wf.scheduler.get(feed["schedule_id"])["enabled"] is False
    assert client.post(f"/api/v1/quant/feeds/{fid}/pause").status_code == 409
    resumed = client.post(f"/api/v1/quant/feeds/{fid}/resume")
    assert resumed.status_code == 202 and wf.scheduler.get(feed["schedule_id"])["enabled"]
    snap_req = client.post(f"/api/v1/quant/feeds/{fid}/snapshot")
    assert snap_req.status_code == 409 and snap_req.json()["error"]["code"] == "nothing_new"
    assert client.post(f"/api/v1/quant/feeds/{fid}/stop").json()["status"] == "stopped"
    assert wf.scheduler.get(feed["schedule_id"])["enabled"] is False
    listing = client.get("/api/v1/quant/feeds", params={"status": "stopped"}).json()
    assert [f["feed_id"] for f in listing["feeds"]] == [fid]
    bad = client.post("/api/v1/quant/feeds", json={**body, "provider_id": "dukascopy"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "provider_not_followable"


def test_feed_routes_need_authentication_and_the_acquire_permission(tmp_path: Path) -> None:
    from test_phase14_api import Env

    from app.security.route_policy import POLICY

    feeds = {k: v for k, v in POLICY.items() if k[1].startswith("/quant/feeds")}
    assert len(feeds) == 7 and len(POLICY) >= 389  # M20 adds three; its test holds the count
    for (method, _), pol in feeds.items():
        expect = ("data:acquire", "write") if method == "POST" else ("research:read", "read")
        assert (pol.auth, pol.permission, pol.mutation) == ("authenticated", *expect)
        assert pol.audit is (method == "POST")
    env = Env(tmp_path, workflow_url=f"sqlite:///{tmp_path / 'wf.db'}")
    body = {"provider_id": "binance", "instrument": "BTCUSDT", "timeframe": "M5",
            "backfill_days": 0}
    assert env.call("GET", "/api/v1/quant/feeds").status_code == 401
    assert env.call("POST", "/api/v1/quant/feeds", json=body).status_code == 401
    assert env.call("GET", "/api/v1/quant/feeds", env.h("observer")).status_code == 200
    denied = env.call("POST", "/api/v1/quant/feeds", env.h("observer"), json=body)
    assert denied.status_code == 403
    made = env.call("POST", "/api/v1/quant/feeds", env.h("researcher"), json=body)
    assert made.status_code == 201, made.text
    feed = made.json()["feed"]
    assert feed["requested_by"].startswith("user:")
    fid = feed["feed_id"]
    assert env.call("POST", f"/api/v1/quant/feeds/{fid}/stop", env.h("observer")).status_code == (
        403
    )
    assert env.call("POST", f"/api/v1/quant/feeds/{fid}/stop", env.h("researcher")).status_code == (
        200
    )


@pytest.mark.skipif(
    not __import__("os").environ.get("THANOS_TEST_POSTGRES_URL", "").strip(),
    reason="THANOS_TEST_POSTGRES_URL is not set",
)
def test_postgres_migration_0010_and_a_feed(monkeypatch: Any, tmp_path: Path) -> None:
    import os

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
    eng = create_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert {"quant_feeds", "quant_feed_segments", "quant_feed_gaps",
            "quant_feed_snapshots"} <= tables
    store = QuantStore(url, create=False)
    clock = Clock(NOW)
    datasets = DatasetStore(tmp_path / "ds")
    acq = AcquisitionService(store, datasets, tmp_path / "q", default_providers(None),
                             client_factory=transport(ok_handler), sleep=lambda s: None,
                             clock=clock)
    svc = FeedService(store, datasets, acq)
    feed = btc_feed(svc)
    assert "snapshot" in follow_all(svc, feed["feed_id"])
    assert svc.get(feed["feed_id"])["rows"] == 288
    command.downgrade(cfg, "0009_security")
    eng = create_engine(url)
    assert "quant_feeds" not in set(inspect(eng).get_table_names())
    eng.dispose()
    store.engine.dispose()
    command.upgrade(cfg, "head")
