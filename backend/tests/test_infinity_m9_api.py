"""Infinity M9 over HTTP: verification, calibration and holdout routes,
the resumable workflows (pause, resume, cancel, a second worker continuing)
and the Phase 14 policy on every new route."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from research.infinity.controls import generate

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("203.0.113.5", 50000)
V = "/api/v1/infinity"
FAST = {"permutations": 49, "cv_permutations": 49}


def _app(tmp_path: Path, **kw: Any) -> Any:
    from app.config.settings import Settings
    from app.main import create_app

    return create_app(
        Settings(
            research_data_path=str(tmp_path / "research"),
            workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
            infinity_verify_stage_seconds=5,
            **kw,
        )
    )


def _seed(app: Any) -> tuple[str, str]:
    """A stored dataset and an information_relation record on it."""
    rt = app.state.infinity
    b = generate("colored_noise_pos", 6000, 21)
    b.instrument = "SYNAR"
    rt.datasets.save("syn_ar", b)
    d = next(x for x in rt.datasets.list() if x["dataset_id"] == "syn_ar")
    label = f"{d['dataset_id']}@{d['version']}"
    bars = rt.load(d["dataset_id"], d["version"])
    rec = rt.store.add(
        kind="information_relation", source="infinity.engine", dataset=label,
        instrument=bars.instrument, timeframe=bars.timeframe, series=bars.series,
        data_end=int(bars.t[-1]), code_version="test", config={"t": 1},
        evidence_grade="experimental", confidence={}, limitations=["test"],
        title="info:mi:logret->next_ret:lag0",
        payload={"epistemic": "hypothesis", "subject": "info:mi:logret->next_ret:lag0",
                 "relation": {"source": "logret", "target": "next_ret", "measure": "mi",
                              "lag": 0},
                 "method": {"bins": 6}},
    )
    return label, rec["record_id"]


def _worker(app: Any, wid: str) -> Any:
    from ai.workflows.worker import Worker

    return Worker(app.state.workflows.engine, None, worker_id=wid, reconcile_every_s=0.2)


def _drive(app: Any, w: Any, ex_id: str, until: tuple[str, ...], limit: int = 2000,
           check: Any = None) -> str:
    engine = app.state.workflows.engine
    for _ in range(limit):
        w.tick(block_ms=0)
        w.drain(10)
        status = engine.execution(ex_id)["status"]
        if status in until or (check is not None and check()):
            return status
        time.sleep(0.02)
    return engine.execution(ex_id)["status"]


def test_verification_runs_in_the_worker_with_pause_resume_and_a_second_worker(tmp_path):
    app = _app(tmp_path)
    label, rid = _seed(app)
    client = TestClient(app, client=LOCAL)
    remote = TestClient(app, client=REMOTE)
    body = {"record_id": rid, "config": FAST}
    assert remote.post(f"{V}/verifications", json=body).status_code == 403
    bad = client.post(f"{V}/verifications", json={"record_id": "kr_nope", "config": FAST})
    assert bad.status_code == 404
    typed = client.post(f"{V}/verifications", json={"record_id": rid, "config": {"alpha": 2}})
    assert typed.status_code == 422
    res = client.post(f"{V}/verifications", json=body)
    assert res.status_code == 202, res.text
    out = res.json()
    run_id, ex_id = out["run_id"], out["workflow_run_id"]
    # The controls are the Phase 10 run routes, which the Android client calls.
    assert out["controls"] == {a: f"/api/v1/workflow-runs/{ex_id}/{a}"
                               for a in ("pause", "resume", "cancel")}
    dup = client.post(f"{V}/verifications", json=body).json()
    assert dup["run_id"] == run_id and dup["workflow_run_id"] == ex_id  # double submit
    engine = app.state.workflows.engine
    rt = app.state.infinity

    def stages_done() -> int:
        return sum(s["done"] for s in rt.verifier().progress(run_id)["stages"])

    w1 = _worker(app, "m9-w1")
    _drive(app, w1, ex_id, ("completed", "failed"), check=lambda: stages_done() >= 1)
    assert stages_done() >= 1
    paused = client.post(out["controls"]["pause"], json={"actor": "test"})
    assert paused.status_code == 200, paused.text
    assert engine.execution(ex_id)["status"] == "paused"
    before = stages_done()
    for _ in range(30):
        w1.tick(block_ms=0)
        w1.drain(10)
    assert stages_done() == before  # nothing runs while paused
    resumed = client.post(out["controls"]["resume"], json={"actor": "test"})
    assert resumed.status_code == 200, resumed.text
    del w1  # the first worker is gone; a second one continues from the stage records
    w2 = _worker(app, "m9-w2")
    status = _drive(app, w2, ex_id, ("completed", "failed", "timed_out"))
    assert status == "completed", engine.execution(ex_id)
    assert engine.list_events(event_type="infinity.verification.finished")
    got = client.get(f"{V}/verifications/{run_id}").json()
    assert got["progress"]["done"] is True and got["verified"] is True
    assert got["report"]["payload"]["verdict"]
    lst = client.get(f"{V}/verifications", params={"record_id": rid}).json()
    assert lst["verifications"][0]["run_id"] == run_id
    assert client.get(f"{V}/verifications", params={"verdict": "nope"}).status_code == 400
    assert client.get(f"{V}/verifications/vr_unknown").status_code == 404
    rep_id = got["report"]["record_id"]
    assert remote.post(f"{V}/verifications/{rep_id}/reproduce").status_code == 403
    rr = client.post(f"{V}/verifications/{rep_id}/reproduce").json()
    assert rr["verdict"] == "reproduced"
    assert client.post(f"{V}/verifications/kr_nope/reproduce").status_code == 404


def test_calibration_cancel_and_resubmit_resumes(tmp_path):
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    body = {"scenarios": ["random_walk", "white_noise", "colored_noise_pos"], "seeds": 3,
            "n": 3000}
    assert client.post(f"{V}/calibrations", json={**body, "scenarios": ["x"]}).status_code == 400
    out = client.post(f"{V}/calibrations", json=body).json()
    run_id, ex_id = out["run_id"], out["workflow_run_id"]
    rt = app.state.infinity
    from research.infinity.calibration import CalibrationConfig

    cfg = CalibrationConfig(scenarios=tuple(body["scenarios"]), seeds=3, n=3000)

    def done() -> int:
        return sum(s["done"] for s in rt.calibration().progress(run_id, cfg)["scenarios"])

    w = _worker(app, "m9-cal")
    _drive(app, w, ex_id, ("completed",), check=lambda: done() >= 1)
    engine = app.state.workflows.engine
    if engine.execution(ex_id)["status"] != "completed":
        engine.cancel(ex_id, "test", "stop")
        assert engine.execution(ex_id)["status"] == "cancelled"
    first = done()
    assert first >= 1
    # Resubmitting the same calibration later starts a new execution that
    # continues from the stored scenario records.
    import app.api.v1.infinity as api

    real = api.time.time
    api.time.time = lambda: real() + 120  # type: ignore[assignment]
    try:
        again = client.post(f"{V}/calibrations", json=body).json()
    finally:
        api.time.time = real  # type: ignore[assignment]
    assert again["run_id"] == run_id and again["workflow_run_id"] != ex_id
    status = _drive(app, w, again["workflow_run_id"], ("completed", "failed", "timed_out"))
    assert status == "completed"
    reps = client.get(f"{V}/calibrations").json()["calibrations"]
    assert reps and reps[0]["run_id"] == run_id and len(reps[0]["scenarios"]) == 3
    assert engine.list_events(event_type="infinity.calibration.finished")


def test_holdout_routes_register_list_and_never_return_bars(tmp_path):
    app = _app(tmp_path)
    rt = app.state.infinity
    b = generate("random_walk", 3000, 3)
    b.instrument = "SYNHO"
    rt.datasets.save("syn_ho", b)
    d = next(x for x in rt.datasets.list() if x["dataset_id"] == "syn_ho")
    label = f"{d['dataset_id']}@{d['version']}"
    client = TestClient(app, client=LOCAL)
    remote = TestClient(app, client=REMOTE)
    assert remote.post(f"{V}/holdouts", json={"dataset": label, "last_rows": 500}).status_code \
        == 403
    both = client.post(f"{V}/holdouts", json={"dataset": label, "last_rows": 500,
                                              "holdout_start": 5})
    assert both.status_code == 400
    res = client.post(f"{V}/holdouts", json={"dataset": label, "last_rows": 500, "budget": 3})
    assert res.status_code == 201, res.text
    h = res.json()
    assert h["status"] == "active" and h["payload"]["holdout_rows"] == 500
    dup = client.post(f"{V}/holdouts", json={"dataset": label, "last_rows": 500})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "holdout_exists"
    assert client.get(f"{V}/holdouts").json()["holdouts"][0]["record_id"] == h["record_id"]
    one = client.get(f"{V}/holdouts/{h['record_id']}")
    assert one.status_code == 200
    assert "close" not in one.text and "bars" not in one.json()
    assert client.get(f"{V}/holdouts/kr_missing").status_code == 404


def test_m9_routes_follow_the_phase14_policy(tmp_path):
    from test_phase14_api import Env

    env = Env(tmp_path)
    paths = [("GET", f"{V}/verifications"), ("GET", f"{V}/calibrations"),
             ("GET", f"{V}/holdouts"), ("GET", f"{V}/verifications/vr_x"),
             ("GET", f"{V}/holdouts/kr_x")]
    for method, path in paths + [("POST", f"{V}/verifications"), ("POST", f"{V}/calibrations"),
                                 ("POST", f"{V}/holdouts"),
                                 ("POST", f"{V}/verifications/kr_x/reproduce")]:
        assert env.call(method, path).status_code == 401, path
    for method, path in paths:
        r = env.call(method, path, env.h("observer"))
        assert r.status_code in (200, 404), (path, r.text)
    for path in (f"{V}/verifications", f"{V}/calibrations", f"{V}/holdouts"):
        r = env.call("POST", path, env.h("observer", idem=f"obs-{path}"), json={})
        assert r.status_code == 403, (path, r.text)
    r = env.call("POST", f"{V}/calibrations", env.h("researcher", idem="res-cal"),
                 json={"seeds": 1})
    assert r.status_code == 422  # allowed through policy, refused by the typed model
