"""Infinity M13: the compute universe.

Isolated child processes (limits, stripped environment, kills, refused
results), the parallel pool and its memory budget, admission quotas per
principal, parallel discovery cycles that must equal the serial cycle, and
the HTTP surface. Synthetic series only.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from ai.compute import isolation as iso
from ai.compute import probes
from ai.compute.pool import ComputePool, Job
from ai.compute.quota import QuotaPolicy, admit, usage_of
from ai.compute.resources import ComputeError, ResourceRequest, host_capacity
from research.amqi_x.knowledge import KnowledgeStore
from research.infinity.engine import CycleCompute, CycleConfig, Dataset, run_cycle

sys.path.insert(0, str(Path(__file__).parent))
from test_infinity import _bars  # noqa: E402

pytestmark = pytest.mark.skipif(not iso.available()[0], reason="POSIX isolation unavailable")
LOCAL = ("127.0.0.1", 50000)
V = "/api/v1/infinity"
REQ = ResourceRequest(cpu_seconds=30, memory_mb=1024, wall_seconds=30)


@pytest.fixture(autouse=True, scope="module")
def _probes() -> None:
    for job_id, name in probes.REGISTERED.items():
        iso.register_job(job_id, "ai.compute.probes", name)


def run(name: str, *args: Any, req: ResourceRequest = REQ) -> iso.JobResult:
    return iso.run_isolated(f"compute.probe.{name}", args, None, req)


# ------------------------------------------------------------ isolation
def test_a_job_runs_in_its_own_process_and_reports_its_usage():
    import numpy as np

    r = run("square_sum", 10)
    assert r.status == "ok", r
    assert r.value["sum"] == 285.0 and isinstance(r.value["array"], np.ndarray)
    assert r.value["pid"] != os.getpid()
    assert r.cpu_s is not None and r.max_rss_mb is not None and r.wall_s > 0


def test_memory_cpu_and_wall_limits_end_the_job():
    assert run("allocate", 2000, req=ResourceRequest(memory_mb=512)).status == "memory_limit"
    cpu = run("spin", 10, req=ResourceRequest(cpu_seconds=1, wall_seconds=30))
    assert cpu.status == "cpu_limit" and cpu.wall_s < 6
    t0 = time.monotonic()
    slow = run("sleep", 60, req=ResourceRequest(wall_seconds=1.5))
    assert slow.status == "timeout" and time.monotonic() - t0 < 6


def test_the_child_sees_no_secret_and_no_repository(monkeypatch):
    monkeypatch.setenv("THANOS_DATABASE_URL", "postgresql://u:p@db/x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    r = run("environment")
    assert r.status == "ok"
    keys = set(r.value["keys"])
    assert not any(k.startswith("THANOS_") or "KEY" in k or "TOKEN" in k for k in keys)
    assert keys <= {"PATH", "LANG", "HOME", "TMPDIR", "PYTHONHASHSEED", "PYTHONDONTWRITEBYTECODE",
                    "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                    "NUMEXPR_NUM_THREADS", "LC_CTYPE"}
    assert "thanos-job-" in r.value["cwd"]


def test_sockets_are_refused_inside_a_job():
    r = run("connect", "127.0.0.1", 9)
    assert r.status == "error" and "network access is not available" in r.error


def test_a_timeout_kills_what_the_job_started(tmp_path):
    marker = tmp_path / "alive"
    r = run("spawn_sleeper", str(marker), 1.5, req=ResourceRequest(wall_seconds=1))
    assert r.status == "timeout"
    time.sleep(2.5)
    assert not marker.exists()


def test_a_hostile_result_is_refused_and_never_executed(tmp_path):
    marker = tmp_path / "pwned"
    r = run("hostile_result", str(marker))
    assert r.status == "result_refused" and "refused" in r.error
    time.sleep(0.2)
    assert not marker.exists()
    big = run("large_result", 4, req=ResourceRequest(max_output_mb=1))
    assert big.status == "output_too_large"
    crash = run("crash")
    assert crash.status == "error" and "probe failure" in crash.error


def test_only_registered_jobs_run_and_gpus_are_refused():
    with pytest.raises(ComputeError) as e:
        iso.run_isolated("compute.probe.nope", (), None, REQ)
    assert e.value.code == "unknown_job"
    with pytest.raises(ValueError):
        iso.register_job("x.system", "os", "system")
    with pytest.raises(ValueError):
        iso.register_job("x.helper", "ai.compute.probes", "_Hostile")
    with pytest.raises(ComputeError) as e:
        ResourceRequest(gpus=1).validate()
    assert e.value.code == "gpu_unavailable"
    cap = host_capacity()
    assert cap["cpus"] >= 1 and cap["memory_mb"] and cap["gpu"]["supported"] is False


# ----------------------------------------------------------------- pool
def test_the_pool_bounds_parallelism_and_keeps_submission_order():
    pool = ComputePool(3, 8192)
    jobs = [Job("compute.probe.sleep", (1.0,), request=REQ, label=f"j{i}") for i in range(6)]
    t0 = time.monotonic()
    out = pool.run(jobs, parallelism=3)
    wall = time.monotonic() - t0
    assert [r.label for r in out] == [f"j{i}" for i in range(6)]
    assert all(r.status == "ok" for r in out)
    assert pool.stats()["peak_parallel"] <= 3 and wall < 5.5


def test_the_memory_budget_serializes_large_jobs_and_refuses_oversized_ones():
    pool = ComputePool(4, 1024)
    big = ResourceRequest(memory_mb=600, wall_seconds=30)
    out = pool.run([Job("compute.probe.sleep", (0.5,), request=big) for _ in range(3)],
                   parallelism=4)
    assert all(r.status == "ok" for r in out) and pool.stats()["peak_parallel"] == 1
    with pytest.raises(ComputeError) as e:
        pool.run([Job("compute.probe.echo", (1,), request=ResourceRequest(memory_mb=2048))],
                 parallelism=1)
    assert e.value.code == "over_memory_budget"


def test_jobs_that_cannot_start_before_the_deadline_are_skipped_not_run():
    pool = ComputePool(1, 4096)
    jobs = [Job("compute.probe.sleep", (1.0,), request=REQ) for _ in range(4)]
    out = pool.run(jobs, parallelism=1, deadline=time.monotonic() + 1.6)
    assert out[0].status == "ok"
    assert {r.status for r in out[1:]} <= {"skipped", "timeout", "ok"}
    assert any(r.status == "skipped" for r in out)


# ---------------------------------------------------------------- quota
def test_quota_counts_active_runs_and_charged_cpu_in_24_hours():
    now = 1_000_000.0
    ledger = [
        {"principal": "a", "status": "running", "created_at": now - 10, "charge_cpu_s": 100},
        {"principal": "a", "status": "completed", "created_at": now - 100, "charge_cpu_s": 200},
        {"principal": "a", "status": "completed", "created_at": now - 90_000, "charge_cpu_s": 999},
        {"principal": "b", "status": "running", "created_at": now, "charge_cpu_s": 50},
    ]
    u = usage_of(ledger, "a", now)
    assert (u.active, u.charged_cpu_s_24h, u.runs_24h) == (1, 300, 2)
    assert admit(QuotaPolicy(2, 1000), u, 100).admitted
    assert admit(QuotaPolicy(1, 1000), u, 100).code == "compute_quota_active"
    assert admit(QuotaPolicy(5, 350), u, 100).code == "compute_quota_cpu"


# ---------------------------------------------------------------- cycle
def _cfg(**kw: Any) -> CycleConfig:
    base = dict(max_seconds=300, max_questions=3, permutations=49, sparse_null_runs=39,
                replication_null_runs=39, kinds=("information", "dynamics"),
                targets=("next_range",), info_targets=("next_up",))
    return CycleConfig(**(base | kw))


def _key(out: dict[str, Any]) -> Any:
    return ([(r["subject"], r["method"], r["classifications"], r["evidence_grade"],
              r["posterior_upper_bound"], r["reproduced_on"]) for r in out["results"]],
            out["by_classification"], out["candidates"], out["questions_run"])


def test_a_parallel_isolated_cycle_equals_the_serial_cycle():
    sets = [Dataset("aaa", "v1", _bars("AAA", 1)), Dataset("bbb", "v1", _bars("BBB", 2))]
    serial = run_cycle(KnowledgeStore("sqlite://"), sets, _cfg())
    store = KnowledgeStore("sqlite://")
    par = run_cycle(store, sets, _cfg(),
                    compute=CycleCompute(ComputePool(4, 8192), 3, REQ))
    assert _key(par) == _key(serial)
    assert serial["compute"] == {"mode": "in_process", "parallelism": 1}
    c = par["compute"]
    assert c["mode"] == "isolated_processes" and c["jobs"] == c["succeeded"] > 0
    assert c["failed"] == [] and c["incomplete"] is False
    assert all(j["status"] == "ok" for j in c["job_reports"])
    report = store.records(kind="report", limit=5)[0]
    assert report["payload"]["compute"]["mode"] == "isolated_processes"


def test_failed_jobs_are_reported_and_their_questions_stay_open():
    sets = [Dataset("aaa", "v1", _bars("AAA", 1))]
    store = KnowledgeStore("sqlite://")
    starved = ResourceRequest(cpu_seconds=30, memory_mb=128, wall_seconds=30)
    out = run_cycle(store, sets, _cfg(max_questions=2),
                    compute=CycleCompute(ComputePool(2, 4096), 2, starved))
    c = out["compute"]
    assert c["incomplete"] is True and c["succeeded"] == 0 and len(c["failed"]) == c["jobs"]
    assert {f["status"] for f in c["failed"]} <= {"memory_limit", "error", "killed"}
    assert out["questions_run"] == 0 and out["candidates"] == 0 and out["results"] == []
    assert store.records(kind="research_question", limit=10) == []
    # nothing was marked explored: a working cycle asks the same questions
    again = run_cycle(store, sets, _cfg(max_questions=2))
    assert again["questions_run"] == 2


# ------------------------------------------------------------------ API
def _app(tmp_path: Path, **kw: Any) -> Any:
    from app.config.settings import Settings
    from app.main import create_app

    return create_app(Settings(research_data_path=str(tmp_path / "research"),
                               workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
                               infinity_cycle_seconds=30, **kw))


def _labels(app: Any, n: int = 1) -> list[str]:
    from dataclasses import replace

    rt = app.state.infinity
    for i in range(n):
        b = _bars(f"SYN{i}", i + 1, n=2000)
        # epoch seconds from 2024 (the quality check refuses times before 1990)
        rt.datasets.save(f"syn_{i}", replace(b, t=b.t + 1_704_067_200))
    return [f"{d['dataset_id']}@{d['version']}" for d in rt.datasets.list()]


def test_cycle_api_runs_isolated_parallel_experiments_in_the_worker(tmp_path):
    from fastapi.testclient import TestClient

    from ai.workflows.worker import Worker

    app = _app(tmp_path, infinity_compute_max_parallel=2)
    labels = _labels(app)
    client = TestClient(app, client=LOCAL)
    url = f"{V}/cycles"
    base = {"datasets": labels[:1], "max_questions": 2, "kinds": ["information", "dynamics"]}
    r = client.post(url, json={**base, "parallelism": 2})
    assert r.status_code == 400 and "isolation=process" in r.json()["error"]["message"]
    assert client.post(url, json={**base, "parallelism": 3,
                                  "isolation": "process"}).status_code == 400
    assert client.post(url, json={**base, "isolation": "sandbox"}).status_code == 422
    res = client.post(url, json={**base, "parallelism": 2, "isolation": "process"})
    assert res.status_code == 202, res.text
    run_id = res.json()["workflow_run_id"]
    engine = app.state.workflows.engine
    inputs = engine.execution(run_id)["inputs"]
    assert inputs["parallelism"] == 2 and inputs["isolation"] == "process"
    assert inputs["principal"] == "127.0.0.1" and inputs["charge_cpu_s"] > 0
    w = Worker(engine, None, worker_id="m13-test", reconcile_every_s=0.2)
    for _ in range(900):
        w.tick(block_ms=0)
        w.drain(10)
        if engine.execution(run_id)["status"] in ("completed", "failed", "timed_out"):
            break
        time.sleep(0.05)
    ex = engine.execution(run_id)
    assert ex["status"] == "completed", ex
    comp = ex["outputs"]["cycle"]["compute"]
    assert comp["mode"] == "isolated_processes" and comp["parallelism"] == 2
    assert comp["succeeded"] == comp["jobs"] > 0 and comp["failed"] == []
    st = client.get(f"{V}/compute").json()
    assert st["isolation"]["available"] is True and st["host"]["gpu"]["supported"] is False
    assert st["pool"]["max_parallel"] == 2 and st["usage"]["runs_24h"] == 1
    assert st["recent_cycles"][0]["compute"]["mode"] == "isolated_processes"
    assert "infinity.experiment" in st["registered_jobs"]


def test_quotas_refuse_extra_active_cycles_and_cpu_but_not_a_repeat(tmp_path):
    from fastapi.testclient import TestClient

    app = _app(tmp_path, infinity_max_active_cycles=1)
    labels = _labels(app)
    client = TestClient(app, client=LOCAL)
    url = f"{V}/cycles"
    first = {"datasets": labels[:1], "max_questions": 2, "seed": 1}
    a = client.post(url, json=first)
    assert a.status_code == 202
    again = client.post(url, json=first)
    assert again.status_code == 202 and again.json()["workflow_run_id"] == a.json()[
        "workflow_run_id"]
    b = client.post(url, json={**first, "seed": 2})
    assert b.status_code == 429 and b.json()["error"]["code"] == "compute_quota_active"
    assert b.json()["error"]["details"]["usage"]["active_runs"] == 1

    app2 = _app(tmp_path / "cpu", infinity_cpu_seconds_per_day=60)
    labels2 = _labels(app2)
    c2 = TestClient(app2, client=LOCAL)
    ok = [c2.post(url, json={"datasets": labels2[:1], "seed": s}).status_code for s in (1, 2)]
    assert ok == [202, 202]  # 30 + 30 CPU s, the cycle budget each
    third = c2.post(url, json={"datasets": labels2[:1], "seed": 3})
    assert third.status_code == 429 and third.json()["error"]["code"] == "compute_quota_cpu"


def test_isolation_unavailable_is_refused_not_downgraded(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    app = _app(tmp_path)
    labels = _labels(app)
    monkeypatch.setattr(iso, "available", lambda: (False, "no rlimits here"))
    r = TestClient(app, client=LOCAL).post(
        f"{V}/cycles", json={"datasets": labels[:1], "isolation": "process"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "isolation_unavailable"


def test_compute_route_is_authenticated_and_read_only(tmp_path):
    from test_phase14_api import Env

    from app.security.route_policy import POLICY

    pol = POLICY[("GET", "/infinity/compute")]
    assert (pol.auth, pol.permission, pol.mutation) == ("authenticated", "research:read", "read")
    env = Env(tmp_path, workflow_url=f"sqlite:///{tmp_path / 'wf.db'}")
    assert env.call("GET", f"{V}/compute").status_code == 401
    r = env.call("GET", f"{V}/compute", env.h("observer"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["usage"] == {"active_runs": 0, "charged_cpu_seconds_24h": 0.0, "runs_24h": 0}
    text = str(body).lower()
    assert "online" not in text and "secret" not in text
    r = env.call("POST", f"{V}/cycles", env.h("observer", idem="obs-m13"),
                 json={"datasets": ["x@1"], "parallelism": 2, "isolation": "process"})
    assert r.status_code == 403
