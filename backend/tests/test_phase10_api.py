"""Phase 10 workflow API over a SQLite workflow store."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from ai.workflows.worker import Worker
from app.config.settings import Settings
from app.main import create_app

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("203.0.113.5", 50000)

DEFINITION: dict[str, Any] = {
    "id": "triage",
    "name": "Triage",
    "input_schema": {"topic": {"type": "string"}},
    "steps": [
        {
            "id": "shape",
            "type": "task",
            "task": "data.map",
            "inputs": {"fields": {"topic": "$input.topic"}},
        },
        {
            "id": "gate",
            "type": "approval",
            "depends_on": ["shape"],
            "approval": {"action": "publish triage", "reason": "operator check", "risk": "low"},
        },
    ],
    "outputs": {"topic": "$steps.shape.output.topic", "by": "$steps.gate.output.approved_by"},
}


def _app(tmp_path: Path, **kw: Any) -> Any:
    return create_app(Settings(workflow_url=f"sqlite:///{tmp_path / 'wf.db'}", **kw))


def _drain(app: Any) -> None:
    rt = app.state.workflows
    w = Worker(rt.engine, None, worker_id="api-test")
    for _ in range(30):
        n = w.tick(block_ms=0)
        w.drain(10)
        if n == 0 and not rt.engine.outbox_batch(1):
            break


def test_not_configured_without_a_database(tmp_path: Path) -> None:
    client = TestClient(create_app(Settings()), client=LOCAL)
    res = client.get("/api/v1/workflows")
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "workflows_not_configured"


def test_definition_lifecycle_and_validation_errors(tmp_path: Path) -> None:
    client = TestClient(_app(tmp_path), client=LOCAL)
    bad = {**DEFINITION, "steps": [{"id": "x", "type": "task", "task": "shell.run"}]}
    res = client.post("/api/v1/workflows", json=bad)
    assert res.status_code == 422
    err = res.json()["error"]
    assert err["code"] == "invalid_definition"
    assert err["details"]["errors"][0]["code"] == "unknown_task"
    draft = client.post("/api/v1/workflows/validate", json=DEFINITION).json()
    assert draft["valid"] and len(draft["content_hash"]) == 64
    created = client.post("/api/v1/workflows", json=DEFINITION)
    assert created.status_code == 201 and created.json()["version"] == 1
    assert client.post("/api/v1/workflows", json=DEFINITION).status_code == 409
    edited = client.put("/api/v1/workflows/triage", json={**DEFINITION, "description": "v2"})
    assert edited.json()["latest_version"] == 2 and edited.json()["changed"] is True
    mismatch = client.put("/api/v1/workflows/triage", json={**DEFINITION, "id": "other"})
    assert mismatch.status_code == 422
    v1 = client.get("/api/v1/workflows/triage", params={"version": 1}).json()
    assert v1["definition"]["description"] == ""
    assert client.post("/api/v1/workflows/triage/validate").json()["valid"]
    assert client.get("/api/v1/workflows").json()["workflows"][0]["id"] == "triage"
    tasks = client.get("/api/v1/workflow-tasks").json()["tasks"]
    by_id = {t["id"]: t for t in tasks}
    assert by_id["data.map"]["configured"] is True
    assert by_id["memory.add"]["approval_required"] is True
    assert by_id["web.search"]["configured"] is False  # no search key in this test
    assert client.post("/api/v1/workflows/triage/disable").json()["enabled"] is False
    assert client.post("/api/v1/workflows/triage/execute", json={}).status_code == 409
    client.post("/api/v1/workflows/triage/enable")


def test_run_approval_and_controls_over_http(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    client.post("/api/v1/workflows", json=DEFINITION)
    system = client.get("/api/v1/workflow-system").json()
    assert system["active_workers"] == 0 and "no worker" in system["note"]
    assert system["authenticated"] is False and system["live_trading"] == "disabled"
    first = client.post(
        "/api/v1/workflows/triage/execute",
        json={"inputs": {"topic": "gold"}},
        headers={"Idempotency-Key": "req-1"},
    ).json()
    again = client.post(
        "/api/v1/workflows/triage/execute",
        json={"inputs": {"topic": "gold"}},
        headers={"Idempotency-Key": "req-1"},
    ).json()
    assert first["created"] is True and again["created"] is False
    run_id = first["run"]["id"]
    assert again["run"]["id"] == run_id
    conflict = client.post(
        "/api/v1/workflows/triage/execute",
        json={"inputs": {"topic": "oil"}},
        headers={"Idempotency-Key": "req-1"},
    )
    assert conflict.status_code == 409
    bad_inputs = client.post("/api/v1/workflows/triage/execute", json={"inputs": {"topic": 1}})
    assert bad_inputs.status_code == 422
    _drain(app)
    run = client.get(f"/api/v1/workflow-runs/{run_id}").json()
    assert run["status"] == "waiting_approval"
    steps = client.get(f"/api/v1/workflow-runs/{run_id}/steps").json()["steps"]
    assert [s["status"] for s in steps] == ["completed", "waiting_approval"]
    approvals = client.get("/api/v1/workflow-approvals").json()["approvals"]
    ap = approvals[0]
    assert ap["execution_id"] == run_id and ap["status"] == "pending"
    remote = TestClient(app, client=REMOTE)
    refused = remote.post(
        f"/api/v1/workflow-approvals/{ap['id']}/approve", json={"approver": "mallory"}
    )
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "untrusted_client"
    ok = client.post(
        f"/api/v1/workflow-approvals/{ap['id']}/approve",
        json={"approver": "alice", "note": "looks right", "action_hash": ap["action_hash"]},
    )
    assert ok.status_code == 200
    assert ok.json()["approver_ref"] == "unauthenticated:alice@127.0.0.1"
    _drain(app)
    done = client.get(f"/api/v1/workflow-runs/{run_id}").json()
    assert done["status"] == "completed"
    assert done["outputs"] == {"topic": "gold", "by": "unauthenticated:alice@127.0.0.1"}
    events = client.get(f"/api/v1/workflow-runs/{run_id}/events").json()
    types = {e["type"] for e in events["events"]}
    assert {
        "workflow.created",
        "approval.requested",
        "approval.approved",
        "workflow.completed",
    } <= types
    assert events["transitions"][-1]["new"] == "completed"
    assert (
        client.post(f"/api/v1/workflow-runs/{run_id}/cancel", json={"actor": "op"}).status_code
        == 409
    )

    second = client.post(
        "/api/v1/workflows/triage/execute", json={"inputs": {"topic": "fx"}}
    ).json()["run"]["id"]
    assert (
        client.post(f"/api/v1/workflow-runs/{second}/pause", json={"actor": "op"}).json()["status"]
        == "paused"
    )
    assert (
        client.post(f"/api/v1/workflow-runs/{second}/resume", json={"actor": "op"}).json()["status"]
        == "running"
    )
    cancelled = client.post(
        f"/api/v1/workflow-runs/{second}/cancel", json={"actor": "op", "reason": "test"}
    ).json()
    assert cancelled["status"] == "cancelled"
    listed = client.get("/api/v1/workflow-runs", params={"status": "cancelled"}).json()["runs"]
    assert [r["id"] for r in listed] == [second]
    assert client.get("/api/v1/workflow-runs/nope").status_code == 404
    assert client.post(f"/api/v1/workflow-runs/{second}/explode").status_code == 404


def test_trusted_networks_allow_a_lan_operator(tmp_path: Path) -> None:
    app = _app(tmp_path, workflow_trusted_networks="203.0.113.0/24")
    client = TestClient(app, client=REMOTE)
    client.post("/api/v1/workflows", json=DEFINITION)
    run_id = client.post(
        "/api/v1/workflows/triage/execute", json={"inputs": {"topic": "x"}}
    ).json()["run"]["id"]
    _drain(app)
    ap = client.get("/api/v1/workflow-approvals", params={"run_id": run_id}).json()["approvals"][0]
    res = client.post(
        f"/api/v1/workflow-approvals/{ap['id']}/reject", json={"approver": "bob", "note": "no"}
    )
    assert res.status_code == 200 and res.json()["status"] == "rejected"
    other = TestClient(app, client=("198.51.100.7", 1))
    assert (
        other.post(
            "/api/v1/workflow-events", json={"type": "workflow.signal.x", "source": "t"}
        ).status_code
        == 403
    )


def test_schedules_events_subscriptions_over_http(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    simple = {
        "id": "ping",
        "name": "Ping",
        "input_schema": {"n": {"type": "integer"}},
        "steps": [
            {"id": "m", "type": "task", "task": "data.map", "inputs": {"fields": {"n": "$input.n"}}}
        ],
    }
    client.post("/api/v1/workflows", json=simple)
    sch = client.post(
        "/api/v1/workflow-schedules",
        json={
            "name": "nightly",
            "workflow_id": "ping",
            "kind": "cron",
            "cron": "15 2 * * *",
            "timezone": "Asia/Baghdad",
            "inputs": {"n": 1},
        },
    )
    assert sch.status_code == 201 and sch.json()["next_run_at"] is not None
    bad = client.post(
        "/api/v1/workflow-schedules",
        json={"name": "bad", "workflow_id": "ping", "kind": "cron", "cron": "99 * * * *"},
    )
    assert bad.status_code == 422
    sid = sch.json()["id"]
    assert client.post(f"/api/v1/workflow-schedules/{sid}/disable").json()["enabled"] is False
    assert client.get(f"/api/v1/workflow-schedules/{sid}").json()["history"] == []
    sub = client.post(
        "/api/v1/workflow-subscriptions",
        json={
            "name": "on-ping",
            "event_type": "workflow.signal.ping",
            "workflow_id": "ping",
            "inputs": {"n": "$event.payload.n"},
        },
    )
    assert sub.status_code == 201
    assert (
        client.post(
            "/api/v1/workflow-subscriptions",
            json={"name": "bad", "event_type": "trade.executed", "workflow_id": "ping"},
        ).status_code
        == 422
    )
    ev = client.post(
        "/api/v1/workflow-events",
        json={"type": "workflow.signal.ping", "payload": {"n": 7}, "source": "tester"},
    )
    assert ev.status_code == 201
    system_ev = client.post(
        "/api/v1/workflow-events",
        json={
            "type": "system.health.degraded",
            "payload": {"component": "x", "reason": "y"},
            "source": "tester",
        },
    )
    assert system_ev.status_code == 422  # clients publish signals only
    _drain(app)
    runs = client.get("/api/v1/workflow-runs", params={"workflow_id": "ping"}).json()["runs"]
    assert len(runs) == 1 and runs[0]["inputs"] == {"n": 7} and runs[0]["status"] == "completed"
    detail = client.get(f"/api/v1/workflow-events/{ev.json()['id']}").json()
    assert detail["deliveries"][0]["status"] == "triggered"
    assert client.get("/api/v1/workflow-subscriptions").json()["subscriptions"]
    assert client.get("/api/v1/workflow-dead-letters").json() == {"dead_letters": []}
    listed = client.get("/api/v1/workflow-events", params={"type": "workflow.signal.ping"})
    assert len(listed.json()["events"]) == 1


def test_resolve_requires_a_trusted_caller(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=REMOTE)
    res = client.post(
        "/api/v1/workflow-runs/x/steps/y/resolve",
        json={"outcome": "completed", "operator": "eve", "note": "trust me"},
    )
    assert res.status_code == 403


def test_worker_entry_point_refuses_without_configuration(monkeypatch: Any) -> None:
    from app.config.settings import get_settings
    from app.workers import main as worker_main

    monkeypatch.delenv("THANOS_WORKFLOW_URL", raising=False)
    monkeypatch.delenv("THANOS_DATABASE_URL", raising=False)
    get_settings.cache_clear()
    try:
        assert worker_main.main() == 2
    finally:
        get_settings.cache_clear()
