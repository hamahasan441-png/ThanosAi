"""Phase 10 against real infrastructure.

- Redis: starts a throwaway ``redis-server`` on a free port when the binary
  exists; skipped otherwise.
- PostgreSQL: runs only when THANOS_TEST_POSTGRES_URL points at a disposable
  database; it applies Alembic to head there.
- Research: runs real Phase 08/09 jobs through the workflow adapters.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from tests.test_phase10 import Clock, echo, spec

from ai.workflows.adapters import Capabilities, build_registry
from ai.workflows.engine import WorkflowEngine
from ai.workflows.queue import RedisStreamQueue
from ai.workflows.storage import Store
from ai.workflows.worker import Worker

REDIS = shutil.which("redis-server")
PG_URL = os.environ.get("THANOS_TEST_POSTGRES_URL", "").strip()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def redis_url(tmp_path: Path) -> Iterator[str]:
    if REDIS is None:
        pytest.skip("redis-server is not installed")
    port = _free_port()
    proc = subprocess.Popen(
        [
            REDIS,
            "--port",
            str(port),
            "--bind",
            "127.0.0.1",
            "--save",
            "",
            "--appendonly",
            "no",
            "--dir",
            str(tmp_path),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"redis://127.0.0.1:{port}/0"
    try:
        q = RedisStreamQueue.from_url(url)
        for _ in range(100):
            try:
                q.ping()
                break
            except Exception:
                time.sleep(0.05)
        yield url
    finally:
        proc.terminate()
        proc.wait(5)


def _engine(url: str, *tasks: Any, clock: Any = None, create: bool = True) -> WorkflowEngine:
    reg = build_registry(Capabilities())
    for t in tasks:
        reg.register(t)
    return WorkflowEngine(Store(url, create=create), reg, clock=clock or time.time)


CHAIN = {
    "id": "chain",
    "name": "Chain",
    "steps": [
        {"id": "a", "type": "task", "task": "test.echo", "inputs": {"text": "one"}},
        {
            "id": "b",
            "type": "task",
            "task": "test.echo",
            "depends_on": ["a"],
            "inputs": {"text": "$steps.a.output.text"},
        },
    ],
    "outputs": {"b": "$steps.b.output.text"},
}


def _until(fn: Any, timeout: float = 20) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


def test_redis_streams_worker_runs_workflows(tmp_path: Path, redis_url: str) -> None:
    e = _engine(f"sqlite:///{tmp_path / 'wf.db'}", spec("test.echo", echo))
    e.create_workflow(CHAIN, "t")
    q = RedisStreamQueue.from_url(redis_url, stream="t:wf")
    workers = [Worker(e, q, worker_id=f"w{i}", block_ms=100) for i in range(2)]
    stop = threading.Event()
    threads = [threading.Thread(target=w.run_forever, args=(stop, 5)) for w in workers]
    for t in threads:
        t.start()
    try:
        runs = [e.start("chain", {})[0]["id"] for _ in range(6)]
        assert _until(lambda: all(e.execution(r)["status"] == "completed" for r in runs))
    finally:
        stop.set()
        for t in threads:
            t.join(10)
    assert all(w.mode == "redis" for w in workers)
    assert all(e.execution(r)["outputs"] == {"b": "ONE"} for r in runs)
    # Every step ran exactly once although two consumers shared the group.
    for r in runs:
        assert [s["attempt"] for s in e.steps(r)] == [1, 1]
    assert e.outbox_batch(10) == []
    assert q.info()["pending"] == 0
    status = e.system_status()
    assert {w["id"] for w in status["workers"]} == {"w0", "w1"}
    assert all(w["status"] == "stopped" for w in status["workers"])


def test_unacknowledged_messages_are_reclaimed_then_dead_lettered(
    tmp_path: Path, redis_url: str
) -> None:
    e = _engine(f"sqlite:///{tmp_path / 'wf.db'}", spec("test.echo", echo))
    q = RedisStreamQueue.from_url(redis_url, stream="t:dl")
    q.ensure_group()
    q.publish("advance", "wfx_missing", 0)
    assert len(q.read("crashed", 10, 0)) == 1  # read, never acknowledged
    w = Worker(e, q, worker_id="rescuer", reclaim_idle_ms=0)
    # Simulate repeated crashes: claim it back to a dead consumer five times.
    pending = q.client.xpending_range(q.stream, q.group, "-", "+", 10)
    mid = pending[0]["message_id"]
    for _ in range(5):
        q.client.xclaim(q.stream, q.group, "crashed", 0, [mid])
    w._reclaim()
    dead = e.dead_letters()
    assert len(dead) == 1 and dead[0]["ref"] == "wfx_missing" and dead[0]["deliveries"] > 5
    assert q.info()["pending"] == 0

    # A message reclaimed below the limit is handled and acknowledged.
    q.publish("advance", "wfx_other", 0)
    q.read("crashed", 10, 0)
    w._reclaim()
    assert q.info()["pending"] == 0 and len(e.dead_letters()) == 1


def test_redis_outage_falls_back_to_the_database_and_recovers_lost_messages(
    tmp_path: Path, redis_url: str
) -> None:
    clock = Clock(time.time())
    e = _engine(f"sqlite:///{tmp_path / 'wf.db'}", spec("test.echo", echo), clock=clock)
    e.create_workflow(CHAIN, "t")
    q = RedisStreamQueue.from_url(redis_url, stream="t:out")
    w = Worker(e, q, worker_id="w", block_ms=50)
    w.start()

    # Redis data loss: messages were published, then Redis lost them.
    run = e.start("chain", {})[0]["id"]
    w.tick(block_ms=0)  # relays the advance message, handles it, queues step a
    w.drain()
    w.tick(block_ms=0)  # relays step a
    q.client.flushall()
    q.ensure_group()
    w.drain()
    stuck = e.execution(run)["status"]
    clock.advance(200)  # past the stale thresholds
    e.reconcile("w")  # republishes from the database
    for _ in range(20):
        w.tick(block_ms=0)
        w.drain()
        clock.advance(1)
    assert e.execution(run)["status"] == "completed", stuck

    # Outage: Redis unreachable -> direct database mode, recorded as an event.
    bad = RedisStreamQueue.from_url(f"redis://127.0.0.1:{_free_port()}/0", stream="t:out")
    w2 = Worker(e, bad, worker_id="w2", block_ms=50)
    w2.start()
    assert w2.mode == "direct"
    run2 = e.start("chain", {})[0]["id"]
    for _ in range(20):
        w2.tick(block_ms=0)
        w2.drain()
    assert e.execution(run2)["status"] == "completed"
    degraded = e.list_events(event_type="system.health.degraded")
    assert degraded and degraded[0]["payload"]["component"] == "redis"


# ------------------------------------------------------------------ research
def test_discovery_and_intelligence_jobs_run_through_adapters(tmp_path: Path) -> None:
    from app.config.settings import Settings
    from app.services.discovery_runtime import build_discovery
    from research.discovery.bars import synthetic_walk

    rt = build_discovery(Settings(research_data_path=str(tmp_path / "research")))
    assert rt is not None
    v = rt.datasets.save("rw", synthetic_walk(3000, seed=11))
    clock = Clock(time.time())
    reg = build_registry(Capabilities(discovery=rt))
    e = WorkflowEngine(Store(f"sqlite:///{tmp_path / 'wf.db'}"), reg, clock=clock)
    e.create_workflow(
        {
            "id": "research",
            "name": "Research",
            "steps": [
                {
                    "id": "cycle",
                    "type": "task",
                    "task": "discovery.cycle",
                    "inputs": {
                        "dataset_id": "rw",
                        "version": v.version,
                        "generators": ["rule_based", "ml_logistic", "multi_timeframe"],
                    },
                },
                {
                    "id": "job",
                    "type": "task",
                    "task": "intelligence.research",
                    "inputs": {"dataset_id": "rw", "version": v.version, "depth": "quick"},
                },
            ],
            "outputs": {"cycle": "$steps.cycle.output.cycle_id", "job": "$steps.job.output.job_id"},
        },
        "t",
    )
    run = e.start("research", {})[0]["id"]
    w = Worker(e, None, worker_id="rw")

    def step() -> None:
        for _ in range(5):
            w.tick(block_ms=0)
            w.drain(30)

    step()
    refs = {s["step_id"]: s["external_ref"] for s in e.steps(run)}
    assert set(refs) == {"cycle", "job"} and all(refs.values())
    cycle_id, job_id = refs["cycle"]["cycle_id"], refs["job"]["job_id"]

    def finished() -> bool:
        c = rt.store.load_cycle(cycle_id)
        j = rt.store.job(job_id)
        return bool(
            c
            and c["status"] not in ("queued", "running")
            and j
            and j["status"] not in ("queued", "running")
        )

    assert _until(finished, 900)
    clock.advance(60)
    e.reconcile("rw")
    step()
    ex = e.execution(run)
    assert ex["status"] == "completed", e.steps(run)
    assert ex["outputs"] == {"cycle": cycle_id, "job": job_id}
    assert rt.store.job(job_id)["requested_by"].startswith("workflow:")
    kinds = {
        ev["payload"].get("kind")
        for ev in e.list_events(execution_id=run)
        if ev["type"] == "research.job.completed"
    }
    assert kinds == {"discovery_cycle", "manual"}
    rt.intelligence.stop(wait=5.0)


# ---------------------------------------------------------------- postgres
@pytest.mark.skipif(not PG_URL, reason="THANOS_TEST_POSTGRES_URL is not set")
def test_postgres_migration_and_concurrent_claims(monkeypatch: Any) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    backend = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("THANOS_DATABASE_URL", PG_URL)
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    tables = set(inspect(create_engine(PG_URL)).get_table_names())
    expected = {
        "wf_definitions",
        "wf_versions",
        "wf_executions",
        "wf_step_executions",
        "wf_transitions",
        "wf_attempts",
        "wf_schedules",
        "wf_schedule_runs",
        "wf_approvals",
        "wf_workers",
        "wf_heartbeats",
        "wf_outbox",
        "wf_dead_letters",
        "wf_idempotency",
        "wf_events",
        "wf_subscriptions",
        "wf_event_deliveries",
    }
    assert expected <= tables

    e = _engine(PG_URL, spec("test.echo", echo), create=False)
    e.create_workflow(CHAIN, "t")
    run = e.start("chain", {})[0]["id"]
    e.advance(run, "w")
    won: list[Any] = []
    barrier = threading.Barrier(8)

    def grab(i: int) -> None:
        barrier.wait()
        c = e.claim(f"{run}:a", f"pg{i}")
        if c is not None:
            won.append(c)

    threads = [threading.Thread(target=grab, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(won) == 1
    e.finish(won[0], result=won[0].task.run(won[0].ctx, won[0].inputs))
    w = Worker(e, None, worker_id="pgw")
    for _ in range(10):
        w.tick(block_ms=0)
        w.drain()
    assert e.execution(run)["status"] == "completed"
    command.downgrade(cfg, "0004_intelligence")
    assert not expected & set(inspect(create_engine(PG_URL)).get_table_names())
    command.upgrade(cfg, "head")
