"""Infinity M25: research programmes through the API and the worker.

The feed is served generated klines through an injected httpx
MockTransport, so nothing here is a live test and no result is presented as
market data or as a finding.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_phase11 import LOCAL, ok_handler, transport
from test_phase14_api import Env

from ai.workflows.adapters import Capabilities, build_registry
from ai.workflows.worker import Worker
from app.config.settings import Settings
from app.main import create_app
from app.security.route_policy import POLICY
from app.services.infinity_runtime import WORKFLOWS, AdmissionRefused, InfinityRuntime
from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.datasets import DatasetStore
from research.infinity.program import ProgramConfig

P = "/api/v1/infinity/programs"


def _app(tmp_path: Path, **kw: Any) -> Any:
    app = create_app(Settings(research_data_path=str(tmp_path / "research"),
                              workflow_url=f"sqlite:///{tmp_path / 'wf.db'}", **kw))
    acq = app.state.quant.acquisitions
    acq.client_factory = transport(ok_handler)
    acq.live = False
    acq.sleep = lambda s: None
    return app


def _run(app: Any, until: Any, n: int = 200) -> None:
    w = Worker(app.state.workflows.engine, None, worker_id="m25", reconcile_every_s=0.2)
    for _ in range(n):
        w.tick(block_ms=0)
        w.drain(10)
        if until():
            return
        time.sleep(0.05)
    raise AssertionError("the worker did not reach the expected state")


def test_a_feed_snapshot_starts_a_programme_step_in_the_worker(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    # Master Plan v1 WP6: a programme needs a research focus.
    res = client.put("/api/v1/quant/focus",
                     json={"targets": [{"instrument": "BTCUSDT", "timeframe": "M5"}]})
    assert res.status_code == 200, res.text
    wf = app.state.workflows
    assert app.state.infinity.feeds is app.state.quant.feeds
    assert app.state.infinity.workflows is wf.engine
    res = client.post("/api/v1/quant/feeds", json={
        "provider_id": "binance", "instrument": "BTCUSDT", "timeframe": "M5",
        "backfill_days": 3, "poll_s": 600})
    assert res.status_code == 201, res.text
    fid = res.json()["feed"]["feed_id"]
    res = client.post(P, json={"feed_id": fid, "kinds": ["information"], "max_questions": 2,
                               "candidates": 2, "holdout_rows": 300, "max_rounds": 3})
    assert res.status_code == 201, res.text
    prog = res.json()
    pid = prog["program_id"]
    assert prog["status"] == "active" and prog["phase"] == "research" and prog["rounds"] == []
    sub = next(s for s in wf.engine.list_subscriptions() if s["id"] == prog["subscription_id"])
    assert sub["event_type"] == "quant.feed.snapshot" and sub["enabled"] is True
    assert sub["filter"] == {"payload.feed_id": fid}
    assert sub["inputs"] == {"program_id": pid, "dataset": "$event.payload.dataset"}

    def stepped() -> bool:
        steps = client.get(f"{P}/{pid}").json()["recent_steps"]
        return bool(steps) and steps[0]["status"] in ("completed", "failed")

    _run(app, stepped)
    got = client.get(f"{P}/{pid}").json()
    rnd = got["rounds"][0]
    snap = client.get(f"/api/v1/quant/feeds/{fid}").json()["snapshot_log"][0]
    assert rnd["snapshot"] == f"{snap['dataset_id']}@{snap['version']}"
    assert rnd["phase"] in ("waiting", "closed")
    if rnd["phase"] == "closed":
        assert rnd["outcome"] == "no_candidates" and rnd["candidates"] == []
    else:
        assert 1 <= len(rnd["candidates"]) <= 2
    step = got["recent_steps"][0]
    assert step["status"] == "completed"
    assert step["result"]["action"] in ("preregistered", "no_candidates")
    assert step["result"]["dataset"] == rnd["snapshot"]
    events = wf.engine.list_events(event_type="infinity.program.round")
    assert [(e["payload"]["program_id"], e["payload"]["round"]) for e in events] == [(pid, 1)]
    # The cycle was charged to the same M13 ledger as the caller's own cycles.
    comp = client.get("/api/v1/infinity/compute").json()
    charged = comp["usage"]["charged_cpu_seconds_24h"]
    assert charged == pytest.approx(app.state.infinity.cycle_seconds)

    listing = client.get(P, params={"status": "active"}).json()
    assert [p["program_id"] for p in listing["programs"]] == [pid]
    assert client.post(f"{P}/{pid}/pause", json={"reason": "check"}).json()["status"] == "paused"
    assert not next(s for s in wf.engine.list_subscriptions() if s["id"] == sub["id"])["enabled"]
    bad = client.post(f"{P}/{pid}/step")
    assert bad.status_code == 409 and bad.json()["error"]["code"] == "program_not_active"
    assert client.post(f"{P}/{pid}/resume").json()["status"] == "active"
    assert next(s for s in wf.engine.list_subscriptions() if s["id"] == sub["id"])["enabled"]
    started = client.post(f"{P}/{pid}/step")
    assert started.status_code == 202 and started.json()["controls"]["cancel"].endswith("/cancel")
    assert client.post(f"{P}/{pid}/stop").json()["status"] == "stopped"
    assert not next(s for s in wf.engine.list_subscriptions() if s["id"] == sub["id"])["enabled"]
    res = client.post(f"{P}/{pid}/resume")
    assert res.status_code == 409 and res.json()["error"]["code"] == "program_stopped"


def test_programme_requests_are_checked(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    res = client.put("/api/v1/quant/focus",
                     json={"targets": [{"instrument": "BTCUSDT", "timeframe": "M5"}]})
    assert res.status_code == 200, res.text
    res = client.post(P, json={"feed_id": "fd_missing"})
    assert res.status_code == 404 and res.json()["error"]["code"] == "unknown_feed"
    res = client.post("/api/v1/quant/feeds", json={
        "provider_id": "binance", "instrument": "BTCUSDT", "timeframe": "M5",
        "backfill_days": 1, "poll_s": 600})
    fid = res.json()["feed"]["feed_id"]
    for body, code in (
        ({"feed_id": fid, "kinds": ["cross_asset"]}, "invalid_program"),
        ({"feed_id": fid, "templates": ["physics.multifractality"]}, "invalid_request"),
        ({"feed_id": fid, "candidates": 6}, "validation_error"),
        ({"feed_id": fid, "holdout_rows": 50}, "validation_error"),
        ({"feed_id": fid, "templates": ["no.such"]}, "validation_error"),
    ):
        res = client.post(P, json=body)
        assert res.status_code in (400, 422) and res.json()["error"]["code"] == code, (body,
                                                                                    res.text)
    assert client.get(f"{P}/kr_missing").status_code == 404
    assert client.get(f"{P}/{'x' * 41}").status_code == 400
    client.post(f"/api/v1/quant/feeds/{fid}/stop")
    res = client.post(P, json={"feed_id": fid})
    assert res.status_code == 409 and res.json()["error"]["code"] == "feed_stopped"


def test_programme_cycles_and_api_cycles_share_one_quota(tmp_path: Path) -> None:
    settings = Settings(infinity_cycle_seconds=45, infinity_cpu_seconds_per_day=60)
    store = KnowledgeStore("sqlite://")
    rt = InfinityRuntime(store=store, datasets=DatasetStore(tmp_path / "d"), cycle_seconds=45,
                         max_rows=20000, settings=settings)
    progs = rt.programs()
    pid = progs.create(ProgramConfig(feed_id="fd_q"), {"instrument": "BTCUSDT",
                                                       "timeframe": "H1"}, "user:a")["program_id"]
    rt.admit_program("user:a", 45.0)  # nothing charged yet
    progs._event(pid, "preregistered", {"round": 1, "snapshot": "x@v1", "cycle_id": "c",
                                        "research_end": 1, "holdout_start": 2,
                                        "candidates": [], "charge_cpu_s": 45.0},
                 data_end=1, key={"round": 1})
    with pytest.raises(AdmissionRefused) as exc:
        rt.admit_program("user:a", 45.0)
    assert exc.value.status == 429 and exc.value.details["usage"]["charged_cpu_seconds_24h"] == 45.0
    rt.admit_program("user:b", 45.0)  # another principal has its own budget

    class Engine:
        def list_executions(self, workflow_id: str, limit: int) -> list[dict[str, Any]]:
            return []

    with pytest.raises(AdmissionRefused):
        rt.admit_cycle(Engine(), "user:a", "k1", max_questions=2)
    assert rt.compute_status(Engine(), "user:a")["usage"]["charged_cpu_seconds_24h"] == 45.0


def test_programme_workflow_task_and_policy_are_declared() -> None:
    assert any(w["id"] == "infinity.program" for w in WORKFLOWS)
    reg = build_registry(Capabilities(infinity=object()))
    spec = reg.get("infinity.program.step")
    assert spec.permissions == ("research_compute",) and spec.external_access == ()
    assert spec.poll is not None and spec.idempotent
    rows = {k: v for k, v in POLICY.items() if k[1].startswith("/infinity/programs")}
    assert len(rows) == 7
    for (method, path), r in rows.items():
        assert r.auth == "authenticated"
        if method == "GET":
            assert r.permission == "research:read" and not r.audit
        else:
            assert r.permission == "research:write" and r.audit, (method, path)
    assert len(POLICY) >= 409  # M27 adds five; its test holds the exact count


def test_programme_routes_need_research_write(tmp_path: Path) -> None:
    env = Env(tmp_path)
    res = env.call("POST", P, env.h("observer", "o1"), json={"feed_id": "fd_x"})
    assert res.status_code == 403
    res = env.call("GET", P, env.h("observer"))
    assert res.status_code == 200 and res.json()["programs"] == []
    # A researcher passes the policy; this deployment has no workflow engine.
    res = env.call("POST", P, env.h("researcher", "r1"), json={"feed_id": "fd_x"})
    assert res.status_code == 503 and res.json()["error"]["code"] == "workflows_not_configured"
