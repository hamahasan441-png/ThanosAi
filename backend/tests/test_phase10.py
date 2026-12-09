"""Phase 10: workflow and automation engine (definitions, execution, retries,
approvals, recovery, scheduling, events, adapters).

Runs against SQLite files. Real Redis and real PostgreSQL are exercised in
test_phase10_infra.py.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from ai.workflows import cron
from ai.workflows.adapters import Capabilities, build_registry
from ai.workflows.contracts import FieldSpec, RetryPolicy
from ai.workflows.engine import EngineError, WorkflowEngine
from ai.workflows.registry import (
    FORBIDDEN_PERMISSIONS,
    Completed,
    Pending,
    TaskError,
    TaskRegistry,
    TaskSpec,
)
from ai.workflows.retries import backoff, classify
from ai.workflows.scheduler import Scheduler
from ai.workflows.state_machine import TransitionError, check_step, check_workflow
from ai.workflows.storage import StepRow, Store, StoreError, VersionRow
from ai.workflows.worker import Worker


class Clock:
    def __init__(self, t: float = 1_800_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def spec(task_id: str, run: Any, **kw: Any) -> TaskSpec:
    base: dict[str, Any] = {
        "id": task_id,
        "name": task_id,
        "description": f"test task {task_id}",
        "version": "1",
        "capability": "test",
        "input_schema": {"text": FieldSpec(type="string", required=False, default="")},
        "output_schema": {},
        "permissions": ("none",),
        "timeout_s": 30,
        "retryable": True,
        "idempotent": True,
        "approval_required": False,
        "external_access": (),
        "run": run,
    }
    base.update(kw)
    return TaskSpec(**base)


def echo(ctx: Any, inputs: dict[str, Any]) -> Completed:
    return Completed({"text": inputs["text"].upper(), "attempt": ctx.attempt})


def make(tmp_path: Path, *tasks: TaskSpec, clock: Any = None) -> WorkflowEngine:
    reg = build_registry(Capabilities())
    for t in tasks:
        reg.register(t)
    store = Store(f"sqlite:///{tmp_path / 'wf.db'}")
    return WorkflowEngine(store, reg, clock=clock or time.time)


def pump(engine: WorkflowEngine, rounds: int = 60) -> Worker:
    w = Worker(engine, None, worker_id="w-test", concurrency=4)
    for _ in range(rounds):
        n = w.tick(block_ms=0)
        w.drain(15)
        if n == 0 and not engine.outbox_batch(1):
            break
    return w


def wf(steps: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    return {"id": kw.pop("id", "demo"), "name": "Demo", "steps": steps, **kw}


def statuses(engine: WorkflowEngine, run_id: str) -> dict[str, str]:
    return {s["step_id"]: s["status"] for s in engine.steps(run_id)}


ECHO = {"id": "a", "type": "task", "task": "test.echo", "inputs": {"text": "$input.msg"}}
MSG = {"msg": {"type": "string"}}


# ------------------------------------------------------------- validation
def _errors(engine: WorkflowEngine, body: dict[str, Any]) -> set[str]:
    return {e["code"] for e in engine.validate_definition(body)["errors"]}


def test_validation_catches_graph_and_mapping_errors(tmp_path: Path) -> None:
    e = make(tmp_path, spec("test.echo", echo))
    t = {"type": "task", "task": "test.echo"}
    assert _errors(e, wf([{**t, "id": "a"}, {**t, "id": "a"}])) == {"duplicate_step"}
    assert "missing_dependency" in _errors(e, wf([{**t, "id": "a", "depends_on": ["zz"]}]))
    cyc = wf([{**t, "id": "a", "depends_on": ["b"]}, {**t, "id": "b", "depends_on": ["a"]}])
    assert "cycle" in _errors(e, cyc)
    assert "unknown_task" in _errors(e, wf([{"id": "a", "type": "task", "task": "os.system"}]))
    assert "unknown_input" in _errors(e, wf([{**t, "id": "a", "inputs": {"cmd": "rm -rf /"}}]))
    assert "unknown_input_ref" in _errors(e, wf([{**t, "id": "a", "inputs": {"text": "$input.x"}}]))
    not_anc = wf([{**t, "id": "a"}, {**t, "id": "b", "inputs": {"text": "$steps.a.output.text"}}])
    assert "ref_not_dependency" in _errors(e, not_anc)
    assert "bad_reference" in _errors(e, wf([{**t, "id": "a", "inputs": {"text": "$steps.a"}}]))
    assert "field_not_allowed" in _errors(
        e, wf([{"id": "d", "type": "delay", "delay_s": 5, "task": "test.echo"}])
    )
    assert "schema" in _errors(e, wf([{"id": "a", "type": "python", "code": "import os"}]))
    assert "secret_in_definition" in _errors(
        e,
        wf(
            [
                {
                    "id": "s",
                    "type": "emit_event",
                    "event_type": "workflow.signal.x",
                    "payload": {"api_key": "abc"},
                }
            ]
        ),
    )
    assert "event_type" in _errors(
        e, wf([{"id": "s", "type": "emit_event", "event_type": "workflow.completed"}])
    )
    assert "self_call" in _errors(
        e, wf([{"id": "c", "type": "workflow_call", "workflow_id": "demo"}])
    )
    assert "unknown_workflow" in _errors(
        e, wf([{"id": "c", "type": "workflow_call", "workflow_id": "nope"}])
    )
    assert "approval_required" in _errors(e, wf([{"id": "p", "type": "approval"}]))
    assert "join_inputs" in _errors(
        e, wf([{**t, "id": "a"}, {"id": "j", "type": "join", "depends_on": ["a"]}])
    )


def test_validation_branch_rules_and_unreachable_steps(tmp_path: Path) -> None:
    e = make(tmp_path, spec("test.echo", echo))
    t = {"type": "task", "task": "test.echo"}
    cond = {
        "id": "c",
        "type": "condition",
        "condition": {"left": 1, "op": "eq", "right": 1},
        "if_true": ["x"],
        "if_false": ["y"],
    }
    both = wf(
        [
            cond,
            {**t, "id": "x", "depends_on": ["c"]},
            {**t, "id": "y", "depends_on": ["c"]},
            {**t, "id": "z", "depends_on": ["x", "y"]},
        ]
    )
    assert "unreachable" in _errors(e, both)
    fixed = wf(
        [
            cond,
            {**t, "id": "x", "depends_on": ["c"]},
            {**t, "id": "y", "depends_on": ["c"]},
            {"id": "z", "type": "join", "join_mode": "any", "depends_on": ["x", "y"]},
        ]
    )
    assert e.validate_definition(fixed)["valid"]
    loose = wf([cond, {**t, "id": "x"}, {**t, "id": "y", "depends_on": ["c"]}])
    assert "branch_dependency" in _errors(e, loose)
    par = [
        {"id": "p", "type": "parallel", "branches": ["x"]},
        {"id": "q", "type": "parallel", "branches": ["x"]},
        {**t, "id": "x", "depends_on": ["p", "q"]},
    ]
    assert "branch_in_two_groups" in _errors(e, wf(par))


def test_registry_refuses_dangerous_permissions() -> None:
    reg = TaskRegistry()
    for perm in FORBIDDEN_PERMISSIONS:
        with pytest.raises(ValueError):
            reg.register(spec(f"x.{perm}", echo, permissions=(perm,)))
    with pytest.raises(ValueError, match="approval"):
        reg.register(spec("x.write", echo, permissions=("memory_write",)))
    with pytest.raises(ValueError):
        reg.register(spec("noarea", echo))
    real = build_registry(Capabilities())
    for task in real.describe():
        assert not set(task["permissions"]) & set(FORBIDDEN_PERMISSIONS)
        assert not any(w in task["id"] for w in ("trade", "order", "shell", "exec", "git"))


def test_state_machine_refuses_illegal_transitions() -> None:
    check_workflow("running", "completed")
    with pytest.raises(TransitionError):
        check_workflow("completed", "running")
    with pytest.raises(TransitionError):
        check_workflow("created", "completed")
    with pytest.raises(TransitionError):
        check_step("pending", "running")
    with pytest.raises(TransitionError):
        check_step("completed", "queued")


# ------------------------------------------------------------- versioning
def test_versions_are_immutable_and_edits_create_new_versions(tmp_path: Path) -> None:
    e = make(tmp_path, spec("test.echo", echo))
    first = e.create_workflow(wf([ECHO], input_schema=MSG), "test")
    assert first["version"] == 1
    with pytest.raises(EngineError) as dup:
        e.create_workflow(wf([ECHO], input_schema=MSG), "test")
    assert dup.value.code == "workflow_exists"
    same = e.update_workflow("demo", wf([ECHO], input_schema=MSG), "test")
    assert same["changed"] is False and same["latest_version"] == 1
    edited = e.update_workflow("demo", wf([ECHO], input_schema=MSG, description="v2"), "test")
    assert edited["changed"] is True and edited["latest_version"] == 2
    v1 = e.get_workflow("demo", 1)
    assert v1["content_hash"] == first["content_hash"] != edited["content_hash"]
    with e.store.tx() as s, pytest.raises(StoreError):
        row = s.get(VersionRow, "demo@1")
        assert row is not None
        row.spec = "{}"
        s.flush()


# ------------------------------------------------------------- execution
def test_conditional_parallel_join_and_outputs(tmp_path: Path) -> None:
    seen: list[str] = []
    lock = threading.Lock()
    running = {"now": 0, "max": 0}

    def slow(ctx: Any, inputs: dict[str, Any]) -> Completed:
        with lock:
            running["now"] += 1
            running["max"] = max(running["max"], running["now"])
            seen.append(ctx.step_id)
        time.sleep(0.05)
        with lock:
            running["now"] -= 1
        return Completed({"text": inputs["text"]})

    e = make(tmp_path, spec("test.echo", echo), spec("test.slow", slow))
    body = wf(
        [
            ECHO,
            {
                "id": "c",
                "type": "condition",
                "depends_on": ["a"],
                "condition": {"left": "$steps.a.output.text", "op": "eq", "right": "HI"},
                "if_true": ["fan"],
                "if_false": ["no"],
            },
            {
                "id": "fan",
                "type": "parallel",
                "depends_on": ["c"],
                "branches": ["p1", "p2", "p3"],
                "max_concurrency": 1,
            },
            {
                "id": "p1",
                "type": "task",
                "task": "test.slow",
                "depends_on": ["fan"],
                "inputs": {"text": "one"},
            },
            {
                "id": "p2",
                "type": "task",
                "task": "test.slow",
                "depends_on": ["fan"],
                "inputs": {"text": "two"},
            },
            {
                "id": "p3",
                "type": "task",
                "task": "test.slow",
                "depends_on": ["fan"],
                "inputs": {"text": "three"},
            },
            {"id": "no", "type": "task", "task": "test.echo", "depends_on": ["c"]},
            {"id": "j", "type": "join", "join_mode": "any", "depends_on": ["p1", "no"]},
            {"id": "all", "type": "join", "depends_on": ["p1", "p2", "p3"]},
            {
                "id": "shape",
                "type": "task",
                "task": "data.map",
                "depends_on": ["all", "j"],
                "inputs": {
                    "fields": {
                        "first": "$steps.p1.output.text",
                        "lit": "$$dollar",
                        "status": "$steps.no.status",
                    }
                },
            },
        ],
        input_schema=MSG,
        outputs={"shaped": "$steps.shape.output"},
    )
    e.create_workflow(body, "test")
    run, created = e.start("demo", {"msg": "hi"})
    assert created and run["status"] == "queued"
    pump(e)
    done = e.execution(run["id"])
    assert done["status"] == "completed", done
    assert done["outputs"] == {"shaped": {"first": "one", "lit": "$dollar", "status": "skipped"}}
    st = statuses(e, run["id"])
    assert st["no"] == "skipped" and st["j"] == "completed" and st["all"] == "completed"
    assert running["max"] == 1  # the parallel group's max_concurrency
    trans = e.transitions(run["id"])
    assert trans[0]["previous"] == "none" and trans[-1]["new"] == "completed"
    assert all(t["correlation_id"] == done["correlation_id"] for t in trans)
    types = [ev["type"] for ev in e.list_events(execution_id=run["id"])]
    assert {"workflow.created", "workflow.started", "workflow.completed"} <= set(types)


def test_inputs_are_checked_bounded_and_secret_keys_refused(tmp_path: Path) -> None:
    e = make(tmp_path, spec("test.echo", echo))
    e.create_workflow(
        wf(
            [ECHO],
            input_schema={"msg": {"type": "string"}, "blob": {"type": "object", "required": False}},
        ),
        "t",
    )
    with pytest.raises(EngineError) as missing:
        e.start("demo", {})
    assert missing.value.code == "invalid_inputs"
    with pytest.raises(EngineError) as wrong:
        e.start("demo", {"msg": 3})
    assert wrong.value.code == "invalid_inputs"
    with pytest.raises(EngineError) as big:
        e.start("demo", {"msg": "x" * 70_000})
    assert big.value.code == "invalid_inputs"
    deep: dict[str, Any] = {}
    cur = deep
    for _ in range(10):
        cur["n"] = {}
        cur = cur["n"]
    with pytest.raises(EngineError):
        e.start("demo", {"msg": "x", "blob": deep})
    with pytest.raises(EngineError) as secret:
        e.start("demo", {"msg": "x", "blob": {"password": "hunter2"}})
    assert secret.value.code == "secret_in_inputs"


def test_idempotent_creation(tmp_path: Path) -> None:
    e = make(tmp_path, spec("test.echo", echo))
    e.create_workflow(wf([ECHO], input_schema=MSG), "t")
    a, created_a = e.start("demo", {"msg": "x"}, idempotency_key="k1")
    b, created_b = e.start("demo", {"msg": "x"}, idempotency_key="k1")
    assert created_a and not created_b and a["id"] == b["id"]
    with pytest.raises(EngineError) as conflict:
        e.start("demo", {"msg": "other"}, idempotency_key="k1")
    assert conflict.value.code == "idempotency_conflict"
    assert len(e.list_executions("demo")) == 1


def test_disabled_workflow_cannot_start(tmp_path: Path) -> None:
    e = make(tmp_path, spec("test.echo", echo))
    e.create_workflow(wf([ECHO], input_schema=MSG), "t")
    e.set_enabled("demo", False)
    with pytest.raises(EngineError) as exc:
        e.start("demo", {"msg": "x"})
    assert exc.value.code == "workflow_disabled"


# ---------------------------------------------------------------- retries
def test_transient_failures_retry_with_backoff_and_every_attempt_is_recorded(
    tmp_path: Path,
) -> None:
    clock = Clock()
    calls = {"n": 0}

    def flaky(ctx: Any, inputs: dict[str, Any]) -> Completed:
        calls["n"] += 1
        if calls["n"] < 3:
            raise TaskError("unavailable", "upstream down token=abcdef123456")
        return Completed({"ok": True})

    e = make(tmp_path, spec("test.flaky", flaky), clock=clock)
    retry = {
        "max_attempts": 4,
        "initial_delay_s": 10,
        "multiplier": 2,
        "max_delay_s": 60,
        "jitter": False,
    }
    e.create_workflow(wf([{"id": "f", "type": "task", "task": "test.flaky", "retry": retry}]), "t")
    run, _ = e.start("demo", {})
    pump(e)
    step = e.steps(run["id"])[0]
    assert step["status"] == "retrying" and step["available_at"] == clock.t + 10
    clock.advance(11)
    e.reconcile("r")
    pump(e)
    assert e.steps(run["id"])[0]["available_at"] == clock.t + 20  # 10 * 2
    clock.advance(21)
    e.reconcile("r")
    pump(e)
    step = e.steps(run["id"])[0]
    assert step["status"] == "completed" and step["attempt"] == 3
    attempts = step["attempts"]
    assert [a["status"] for a in attempts] == ["failed", "failed", "completed"]
    assert attempts[0]["error_category"] == "unavailable"
    assert "abcdef123456" not in (attempts[0]["error"] or "")  # redacted
    assert e.execution(run["id"])["status"] == "completed"


def test_permanent_failure_is_not_retried_and_fails_the_workflow(tmp_path: Path) -> None:
    def bad(ctx: Any, inputs: dict[str, Any]) -> Completed:
        raise KeyError("bug")

    e = make(tmp_path, spec("test.bad", bad), spec("test.echo", echo))
    e.create_workflow(
        wf(
            [
                {"id": "b", "type": "task", "task": "test.bad"},
                {"id": "after", "type": "task", "task": "test.echo", "depends_on": ["b"]},
            ]
        ),
        "t",
    )
    run, _ = e.start("demo", {})
    pump(e)
    done = e.execution(run["id"])
    assert done["status"] == "failed"
    assert done["error"]["category"] == "internal" and done["error"]["step_id"] == "b"
    st = statuses(e, run["id"])
    assert st == {"b": "failed", "after": "cancelled"}
    assert len(e.steps(run["id"])[0]["attempts"]) == 1


def test_optional_step_failure_does_not_fail_the_workflow(tmp_path: Path) -> None:
    def bad(ctx: Any, inputs: dict[str, Any]) -> Completed:
        raise TaskError("rejected", "no")

    e = make(tmp_path, spec("test.bad", bad), spec("test.echo", echo))
    e.create_workflow(
        wf(
            [
                {"id": "b", "type": "task", "task": "test.bad", "optional": True},
                {
                    "id": "after",
                    "type": "task",
                    "task": "test.echo",
                    "depends_on": ["b"],
                    "inputs": {"text": "ok"},
                },
            ]
        ),
        "t",
    )
    run, _ = e.start("demo", {})
    pump(e)
    assert e.execution(run["id"])["status"] == "completed"


def test_backoff_and_classification() -> None:
    p = RetryPolicy(initial_delay_s=2, multiplier=3, max_delay_s=10, jitter=False)
    assert [backoff(p, n) for n in (1, 2, 3)] == [2, 6, 10]
    assert backoff(p, 1, retry_after_s=8) == 8
    jit = RetryPolicy(initial_delay_s=8, jitter=True)
    assert all(4 <= backoff(jit, 1) <= 8 for _ in range(50))
    assert classify(TimeoutError()).category == "timeout"
    assert classify(ConnectionError()).category == "connection"
    assert classify(RuntimeError("x")).category == "internal"
    with pytest.raises(ValueError):
        RetryPolicy(retry_on=["internal"])


# ------------------------------------------------------- uncertain outcomes
def test_ambiguous_timeout_of_a_consequential_task_needs_an_operator(tmp_path: Path) -> None:
    def hang(ctx: Any, inputs: dict[str, Any]) -> Completed:
        time.sleep(2.5)
        return Completed({"late": True})

    e = make(
        tmp_path,
        spec("test.send", hang, idempotent=False, timeout_s=1.0),
        spec("test.echo", echo),
    )
    e.create_workflow(
        wf(
            [
                {"id": "send", "type": "task", "task": "test.send"},
                {
                    "id": "after",
                    "type": "task",
                    "task": "test.echo",
                    "depends_on": ["send"],
                    "inputs": {"text": "x"},
                },
            ]
        ),
        "t",
    )
    run, _ = e.start("demo", {})
    pump(e)
    ex = e.execution(run["id"])
    assert ex["status"] == "recovery_required"
    send = e.steps(run["id"])[0]
    assert send["status"] == "failed" and send["outcome_uncertain"] is True
    assert send["error"]["category"] == "outcome_uncertain"
    assert send["attempt"] == 1  # never repeated automatically
    assert send["attempts"][0]["status"] == "uncertain"
    with pytest.raises(EngineError):
        e.resolve_step(run["id"], "after", "completed", "op")
    e.resolve_step(run["id"], "send", "completed", "op", {"confirmed": True}, "checked by hand")
    pump(e)
    assert e.execution(run["id"])["status"] == "completed"
    reasons = [t["reason"] for t in e.transitions(run["id"]) if t["step_id"] == "send"]
    assert any("resolved completed by op" in r for r in reasons)


def test_lost_lease_retries_idempotent_and_flags_consequential_work(tmp_path: Path) -> None:
    clock = Clock()
    e = make(
        tmp_path,
        spec("test.safe", echo),
        spec("test.unsafe", echo, idempotent=False),
        clock=clock,
    )
    e.create_workflow(
        wf(
            [
                {"id": "s", "type": "task", "task": "test.safe"},
                {"id": "u", "type": "task", "task": "test.unsafe"},
            ]
        ),
        "t",
    )
    run, _ = e.start("demo", {})
    e.advance(run["id"], "w")
    claims = [e.claim(f"{run['id']}:s", "dead-worker"), e.claim(f"{run['id']}:u", "dead-worker")]
    assert all(claims)
    assert e.claim(f"{run['id']}:s", "other") is None  # already claimed
    clock.advance(e.lease_s + 1)
    stats = e.reconcile("reconciler")
    assert stats["leases_expired"] == 2
    st = statuses(e, run["id"])
    assert st == {"s": "retrying", "u": "failed"}
    late = e.finish(claims[0], result=Completed({"text": "late"}))
    assert late == "discarded"  # the dead worker's result does not count
    e.advance(run["id"], "w")
    assert e.execution(run["id"])["status"] == "recovery_required"


def test_a_step_is_claimed_exactly_once_under_contention(tmp_path: Path) -> None:
    e = make(tmp_path, spec("test.echo", echo))
    e.create_workflow(wf([{"id": "a", "type": "task", "task": "test.echo"}]), "t")
    run, _ = e.start("demo", {})
    e.advance(run["id"], "w")
    won: list[Any] = []
    barrier = threading.Barrier(8)

    def grab(i: int) -> None:
        barrier.wait()
        c = e.claim(f"{run['id']}:a", f"w{i}")
        if c is not None:
            won.append(c)

    threads = [threading.Thread(target=grab, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(won) == 1
    with e.store.tx() as s:
        row = s.get(StepRow, f"{run['id']}:a")
        assert row is not None and row.attempt == 1 and row.lease_owner == won[0].worker_id


# --------------------------------------------------------------- approvals
def test_approval_gates_a_task_and_is_bound_to_the_action(tmp_path: Path) -> None:
    ran: list[str] = []

    def act(ctx: Any, inputs: dict[str, Any]) -> Completed:
        ran.append(inputs["text"])
        return Completed({"done": True})

    e = make(tmp_path, spec("test.act", act, approval_required=True))
    e.create_workflow(
        wf(
            [
                {
                    "id": "act",
                    "type": "task",
                    "task": "test.act",
                    "inputs": {"text": "$input.msg"},
                    "approval": {"action": "act on it", "reason": "test", "risk": "high"},
                }
            ],
            input_schema=MSG,
        ),
        "t",
    )
    run, _ = e.start("demo", {"msg": "payload"})
    pump(e)
    assert e.execution(run["id"])["status"] == "waiting_approval"
    assert ran == []
    pending = e.list_approvals("pending")
    assert len(pending) == 1
    ap = pending[0]
    assert ap["risk"] == "high" and ap["action"] == "act on it"
    with pytest.raises(EngineError) as stale:
        e.decide(ap["id"], "approve", "unauthenticated:bob", expected_action_hash="0" * 64)
    assert stale.value.code == "stale_approval"
    e.decide(ap["id"], "approve", "unauthenticated:bob", "fine", ap["action_hash"])
    with pytest.raises(EngineError) as twice:
        e.decide(ap["id"], "reject", "unauthenticated:bob")
    assert twice.value.code == "approval_not_pending"
    pump(e)
    assert ran == ["payload"]
    assert e.execution(run["id"])["status"] == "completed"
    view = e.approval(ap["id"])
    assert view["approver_ref"] == "unauthenticated:bob" and view["status"] == "approved"
    assert any(a["new"] == "waiting_approval" for a in view["audit"])
    types = {ev["type"] for ev in e.list_events(execution_id=run["id"])}
    assert {"approval.requested", "approval.approved"} <= types


def test_rejected_and_expired_approvals(tmp_path: Path) -> None:
    clock = Clock()
    e = make(tmp_path, clock=clock)
    e.create_workflow(
        wf(
            [
                {
                    "id": "gate",
                    "type": "approval",
                    "approval": {"action": "continue", "reason": "r", "expires_in_s": 60},
                },
                {
                    "id": "next",
                    "type": "task",
                    "task": "data.map",
                    "depends_on": ["gate"],
                    "inputs": {"fields": {"by": "$steps.gate.output.approved_by"}},
                },
            ],
            outputs={"by": "$steps.next.output.by"},
        ),
        "t",
    )
    r1, _ = e.start("demo", {})
    pump(e)
    ap = e.list_approvals("pending", r1["id"])[0]
    e.decide(ap["id"], "reject", "unauthenticated:amy", "no")
    pump(e)
    assert e.execution(r1["id"])["status"] == "failed"
    assert e.execution(r1["id"])["error"]["category"] == "approval_rejected"

    r2, _ = e.start("demo", {})
    pump(e)
    ap2 = e.list_approvals("pending", r2["id"])[0]
    clock.advance(61)
    with pytest.raises(EngineError) as late:
        e.decide(ap2["id"], "approve", "unauthenticated:amy")
    assert late.value.code == "approval_expired"
    pump(e)
    assert e.execution(r2["id"])["status"] == "failed"
    assert e.approval(ap2["id"])["status"] == "expired"

    r3, _ = e.start("demo", {})
    pump(e)
    ap3 = e.list_approvals("pending", r3["id"])[0]
    e.decide(ap3["id"], "approve", "unauthenticated:amy")
    pump(e)
    assert e.execution(r3["id"])["outputs"] == {"by": "unauthenticated:amy"}


def test_approval_is_stale_after_the_run_is_cancelled(tmp_path: Path) -> None:
    e = make(tmp_path)
    e.create_workflow(
        wf([{"id": "g", "type": "approval", "approval": {"action": "a", "reason": "r"}}]), "t"
    )
    run, _ = e.start("demo", {})
    pump(e)
    ap = e.list_approvals("pending", run["id"])[0]
    e.cancel(run["id"], "op", "changed my mind")
    assert e.approval(ap["id"])["status"] == "cancelled"
    with pytest.raises(EngineError) as exc:
        e.decide(ap["id"], "approve", "unauthenticated:x")
    assert exc.value.code == "approval_not_pending"


# ---------------------------------------------------------------- controls
def test_pause_resume_cancel_and_delay(tmp_path: Path) -> None:
    clock = Clock()
    e = make(tmp_path, spec("test.echo", echo), clock=clock)
    e.create_workflow(
        wf(
            [
                {"id": "wait", "type": "delay", "delay_s": 30},
                {
                    "id": "a",
                    "type": "task",
                    "task": "test.echo",
                    "depends_on": ["wait"],
                    "inputs": {"text": "x"},
                },
            ]
        ),
        "t",
    )
    run, _ = e.start("demo", {})
    pump(e)
    assert e.execution(run["id"])["status"] == "waiting"
    e.pause(run["id"], "op")
    with pytest.raises(EngineError):
        e.pause(run["id"], "op")
    clock.advance(31)
    e.reconcile("r")  # a paused run is not woken
    pump(e)
    assert statuses(e, run["id"])["wait"] == "waiting"
    e.resume(run["id"], "op")
    e.reconcile("r")
    pump(e)
    assert e.execution(run["id"])["status"] == "completed"
    with pytest.raises(EngineError):
        e.cancel(run["id"], "op")

    r2, _ = e.start("demo", {})
    pump(e)
    e.cancel(r2["id"], "op", "stop")
    ex = e.execution(r2["id"])
    assert ex["status"] == "cancelled" and set(statuses(e, r2["id"]).values()) == {"cancelled"}


def test_workflow_deadline_times_out(tmp_path: Path) -> None:
    clock = Clock()
    e = make(tmp_path, clock=clock)
    e.create_workflow(
        wf([{"id": "wait", "type": "delay", "delay_s": 3600}], limits={"deadline_s": 60}), "t"
    )
    run, _ = e.start("demo", {})
    pump(e)
    clock.advance(61)
    e.reconcile("r")
    pump(e)
    ex = e.execution(run["id"])
    assert ex["status"] == "timed_out" and ex["error"]["category"] == "deadline"
    assert statuses(e, run["id"]) == {"wait": "timed_out"}


def test_workflow_call_child_outputs_and_failure(tmp_path: Path) -> None:
    def boom(ctx: Any, inputs: dict[str, Any]) -> Completed:
        raise TaskError("rejected", "child failed")

    e = make(tmp_path, spec("test.echo", echo), spec("test.boom", boom))
    e.create_workflow(
        wf(
            [{"id": "x", "type": "task", "task": "test.echo", "inputs": {"text": "$input.msg"}}],
            id="child",
            input_schema=MSG,
            outputs={"t": "$steps.x.output.text"},
        ),
        "t",
    )
    e.create_workflow(
        wf(
            [
                {
                    "id": "call",
                    "type": "workflow_call",
                    "workflow_id": "child",
                    "inputs": {"msg": "$input.msg"},
                }
            ],
            id="parent",
            input_schema=MSG,
            outputs={"r": "$steps.call.output.outputs.t"},
        ),
        "t",
    )
    run, _ = e.start("parent", {"msg": "deep"})
    pump(e)
    ex = e.execution(run["id"])
    assert ex["status"] == "completed" and ex["outputs"] == {"r": "DEEP"}
    child = e.list_executions("child")[0]
    assert child["parent_execution_id"] == run["id"] and child["depth"] == 1

    e.update_workflow(
        "child",
        wf([{"id": "x", "type": "task", "task": "test.boom"}], id="child", input_schema=MSG),
        "t",
    )
    r2, _ = e.start("parent", {"msg": "x"})
    pump(e)
    assert e.execution(r2["id"])["status"] == "failed"
    assert e.execution(r2["id"])["error"]["category"] == "child_failed"


def test_long_job_is_polled_without_consuming_attempts(tmp_path: Path) -> None:
    clock = Clock()
    state = {"polls": 0}

    def submit(ctx: Any, inputs: dict[str, Any]) -> Pending:
        return Pending({"job_id": "job-1"}, 10)

    def poll(ctx: Any, inputs: dict[str, Any], ref: dict[str, Any]) -> Any:
        state["polls"] += 1
        if state["polls"] < 3:
            return Pending(ref, 10)
        return Completed(
            {"job_id": ref["job_id"], "status": "completed"},
            (("research.job.completed", {"job_id": "job-1", "kind": "test"}),),
        )

    e = make(tmp_path, spec("test.job", submit, poll=poll), clock=clock)
    e.create_workflow(wf([{"id": "j", "type": "task", "task": "test.job"}]), "t")
    run, _ = e.start("demo", {})
    pump(e)
    for _ in range(3):
        assert e.execution(run["id"])["status"] == "waiting"
        clock.advance(11)
        e.reconcile("r")
        pump(e)
    step = e.steps(run["id"])[0]
    assert step["status"] == "completed" and step["attempt"] == 1 and step["polls"] == 3
    assert step["external_ref"] == {"job_id": "job-1"}
    assert any(ev["type"] == "research.job.completed" for ev in e.list_events(run["id"]))


def test_contract_violations_are_failures_not_successes(tmp_path: Path) -> None:
    e = make(
        tmp_path,
        spec(
            "test.liar",
            lambda c, i: Completed({}),
            output_schema={"run_id": FieldSpec(type="string")},
        ),
        spec("test.none", lambda c, i: None),
    )
    e.create_workflow(wf([{"id": "l", "type": "task", "task": "test.liar"}]), "t")
    run, _ = e.start("demo", {})
    pump(e)
    assert e.steps(run["id"])[0]["error"]["category"] == "contract"
    e.update_workflow("demo", wf([{"id": "l", "type": "task", "task": "test.none"}]), "t")
    r2, _ = e.start("demo", {})
    pump(e)
    assert e.execution(r2["id"])["status"] == "failed"


def test_unconfigured_capability_fails_with_a_structured_error(tmp_path: Path) -> None:
    e = make(tmp_path)  # Capabilities() configures nothing but data.map
    e.create_workflow(
        wf([{"id": "s", "type": "task", "task": "web.search", "inputs": {"objective": "news"}}]),
        "t",
    )
    report = e.validate_definition(e.get_workflow("demo")["definition"])
    assert report["valid"] and report["warnings"][0]["code"] == "task_not_configured"
    run, _ = e.start("demo", {})
    pump(e)
    step = e.steps(run["id"])[0]
    assert step["status"] == "failed" and step["error"]["category"] == "not_configured"
    assert step["output"] is None


# -------------------------------------------------------------- scheduler
def _utc(*a: int) -> datetime:
    return datetime(*a, tzinfo=timezone.utc)


def test_cron_parsing_and_dst() -> None:
    c = cron.parse("30 2 * * *")
    # 2026-03-08: New York springs forward at 02:00; 02:30 does not exist.
    nxt = cron.next_after(c, _utc(2026, 3, 8, 5, 0), "America/New_York")
    assert nxt == _utc(2026, 3, 9, 6, 30)  # 02:30 EDT next day
    # 2026-11-01: 01:30 happens twice; it fires once, at the first (EDT).
    c2 = cron.parse("30 1 * * *")
    first = cron.next_after(c2, _utc(2026, 11, 1, 4, 0), "America/New_York")
    assert first == _utc(2026, 11, 1, 5, 30)
    again = cron.next_after(c2, first, "America/New_York")
    assert again == _utc(2026, 11, 2, 6, 30)
    weekdays = cron.parse("0 9 * * mon-fri")
    sat = cron.next_after(weekdays, _utc(2026, 12, 11, 10, 0), "UTC")  # a Friday
    assert sat == _utc(2026, 12, 14, 9, 0)
    assert cron.parse("*/15 * * * *").minutes == frozenset({0, 15, 30, 45})
    for bad in ("* * *", "61 * * * *", "* * * * mon-xyz", "*/0 * * * *"):
        with pytest.raises(cron.CronError):
            cron.parse(bad)
    with pytest.raises(cron.CronError):
        cron.zone("Mars/Olympus")


def test_schedules_fire_once_across_schedulers_and_follow_missed_policy(tmp_path: Path) -> None:
    clock = Clock(_utc(2026, 12, 9, 8, 59).timestamp())
    e = make(tmp_path, clock=clock)
    e.create_workflow(
        wf([{"id": "m", "type": "task", "task": "data.map", "inputs": {"fields": {"x": 1}}}]), "t"
    )
    sa, sb = Scheduler(e), Scheduler(e)
    sch = sa.create(
        name="daily",
        workflow_id="demo",
        kind="cron",
        cron_expr="0 9 * * *",
        timezone_name="Europe/London",
    )
    assert sch["next_run_at"] == _utc(2026, 12, 9, 9, 0).timestamp()
    clock.advance(61)
    results = []
    barrier = threading.Barrier(2)

    def tick(s: Scheduler, name: str) -> None:
        barrier.wait()
        results.append(s.tick(name))

    ts = [threading.Thread(target=tick, args=(s, n)) for s, n in ((sa, "A"), (sb, "B"))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sum(r["fired"] for r in results) == 1
    assert len(e.list_executions("demo")) == 1
    view = sa.get(sch["id"])
    assert view["next_run_at"] == _utc(2026, 12, 10, 9, 0).timestamp()
    assert view["history"][0]["status"] == "fired"

    # Missed by a day with policy skip: recorded, not run.
    clock.advance(2 * 86_400)
    assert sa.tick("A")["missed"] == 1
    assert len(e.list_executions("demo")) == 1
    assert sa.get(sch["id"])["next_run_at"] > clock.t

    late = sa.create(
        name="catch", workflow_id="demo", kind="interval", interval_s=3600, missed_policy="run_once"
    )
    before = len(e.list_executions("demo"))
    clock.advance(10 * 3600 + 5)  # no scheduler ran for ten hours
    out = sa.tick("A")
    assert out["fired"] == 1  # ten missed hours collapse into one run
    assert len(e.list_executions("demo")) == before + 1
    assert sa.get(late["id"])["next_run_at"] > clock.t
    sa.set_enabled(late["id"], False)
    clock.advance(7200)
    assert sa.tick("A")["fired"] == 0

    once = sa.create(
        name="once", workflow_id="demo", kind="once", run_at=clock.t + 5, end_at=clock.t + 100
    )
    clock.advance(6)
    assert sa.tick("A")["fired"] == 1
    assert sa.get(once["id"])["next_run_at"] is None
    with pytest.raises(EngineError):
        sa.create(name="bad", workflow_id="demo", kind="interval", interval_s=5)
    with pytest.raises(EngineError):
        sa.create(name="bad", workflow_id="demo", kind="cron", cron_expr="nope")


# ------------------------------------------------------------------ events
def test_signal_subscription_triggers_and_dedupes(tmp_path: Path) -> None:
    e = make(tmp_path)
    e.create_workflow(
        wf(
            [
                {
                    "id": "m",
                    "type": "task",
                    "task": "data.map",
                    "inputs": {"fields": {"got": "$input.symbol"}},
                }
            ],
            id="reactor",
            input_schema={"symbol": {"type": "string"}},
        ),
        "t",
    )
    sub = e.create_subscription(
        name="on-signal",
        event_type="workflow.signal.price_alert",
        workflow_id="reactor",
        filter={"payload.level": "high"},
        inputs={"symbol": "$event.payload.symbol"},
        max_per_hour=2,
    )
    low = e.emit_signal("workflow.signal.price_alert", {"symbol": "EURUSD", "level": "low"}, "t")
    hi = e.emit_signal("workflow.signal.price_alert", {"symbol": "XAUUSD", "level": "high"}, "t")
    pump(e)
    assert e.dispatch_event(hi["id"], "again") == 0  # already delivered
    runs = e.list_executions("reactor")
    assert len(runs) == 1 and runs[0]["trigger"] == "event"
    assert runs[0]["status"] == "completed"
    assert e.event(low["id"])["deliveries"][0]["status"] == "filtered"
    assert e.event(hi["id"])["deliveries"][0]["execution_id"] == runs[0]["id"]
    for _ in range(3):
        e.emit_signal("workflow.signal.price_alert", {"symbol": "X", "level": "high"}, "t")
    pump(e)
    assert len(e.list_executions("reactor")) == 2  # max_per_hour=2
    with pytest.raises(EngineError):
        e.emit_signal("workflow.completed", {"workflow_id": "x", "execution_id": "y"}, "t")
    with pytest.raises(EngineError):
        e.create_subscription(name="x", event_type="anything.goes", workflow_id="reactor")
    e.set_subscription_enabled(sub["id"], False)


def test_event_loops_are_prevented(tmp_path: Path) -> None:
    e = make(tmp_path)
    e.create_workflow(
        wf(
            [
                {
                    "id": "emit",
                    "type": "emit_event",
                    "event_type": "workflow.signal.ping",
                    "payload": {"n": 1},
                }
            ],
            id="pinger",
        ),
        "t",
    )
    e.create_workflow(
        wf(
            [
                {
                    "id": "emit",
                    "type": "emit_event",
                    "event_type": "workflow.signal.ping",
                    "payload": {"n": 2},
                }
            ],
            id="ponger",
        ),
        "t",
    )
    e.create_subscription(name="self", event_type="workflow.signal.ping", workflow_id="pinger")
    e.create_subscription(name="other", event_type="workflow.signal.*", workflow_id="ponger")
    e.start("pinger", {})
    pump(e, rounds=200)
    pongs = e.list_executions("ponger")
    pings = e.list_executions("pinger")
    # pinger -> ponger -> pinger -> ponger stops at chain depth 3; neither
    # workflow is ever triggered by its own event.
    assert len(pongs) + len(pings) <= 5
    events = e.list_events(event_type="workflow.signal.ping", limit=50)
    assert max(ev["chain_depth"] for ev in events) <= 3
    reasons = {d["reason"] for ev in events for d in e.event(ev["id"])["deliveries"]}
    assert any("trigger itself" in r for r in reasons)
    assert any("chain deeper" in r for r in reasons)


# ---------------------------------------------------------------- adapters
def test_web_search_without_provider_is_a_structured_failure() -> None:
    from ai.web.research import ResearchStore
    from ai.web.search import SearchRouter
    from ai.workflows.context import ExecutionContext

    reg = build_registry(Capabilities(web=ResearchStore(SearchRouter([]), lambda u: {}, None)))
    task = reg.get("web.search")
    assert task is not None and reg.configured("web.search")
    ctx = ExecutionContext("w", 1, "e", "c", {}, {}, "s")
    with pytest.raises(TaskError) as exc:
        task.run(ctx, {"objective": "gold price", "mode": "quick"})
    assert exc.value.category == "not_configured"


def test_agents_adapter_reports_provider_failure_honestly() -> None:
    from ai.agents.engine import AgentModelError, Limits, Orchestrator
    from ai.agents.store import RunStore
    from ai.workflows.context import ExecutionContext

    class Down:
        async def complete(self, **kw: Any) -> dict[str, Any]:
            raise AgentModelError("not_configured", "no provider configured", retryable=False)

    reg = build_registry(Capabilities(agents=Orchestrator(RunStore(None), Down(), Limits())))
    task = reg.get("agents.run")
    assert task is not None
    ctx = ExecutionContext("w", 1, "e", "c", {}, {}, "s", idempotency_key="k")
    with pytest.raises(TaskError) as exc:
        task.run(ctx, {"objective": "Summarize the risks of leverage."})
    assert exc.value.category == "agent_failed"
    assert "run_id" in exc.value.details


def test_memory_adapters_round_trip_and_write_needs_approval(tmp_path: Path) -> None:
    from ai.memory.engine import MemoryEngine

    mem = MemoryEngine(f"sqlite:///{tmp_path / 'mem.db'}")
    e = make(tmp_path)
    caps_reg = build_registry(Capabilities(memory=mem))
    e.registry = caps_reg
    add = caps_reg.get("memory.add")
    assert add is not None and add.approval_required and not add.idempotent
    e.create_workflow(
        wf(
            [
                {
                    "id": "w",
                    "type": "task",
                    "task": "memory.add",
                    "inputs": {"owner_id": "local", "text": "gold reacts to real yields"},
                },
                {
                    "id": "r",
                    "type": "task",
                    "task": "memory.search",
                    "depends_on": ["w"],
                    "inputs": {"owner_id": "local", "query": "gold yields"},
                },
            ],
            outputs={"count": "$steps.r.output.count"},
        ),
        "t",
    )
    run, _ = e.start("demo", {})
    pump(e)
    assert e.execution(run["id"])["status"] == "waiting_approval"
    ap = e.list_approvals("pending", run["id"])[0]
    e.decide(ap["id"], "approve", "unauthenticated:me")
    pump(e)
    ex = e.execution(run["id"])
    assert ex["status"] == "completed" and ex["outputs"]["count"] >= 1


def test_live_trading_is_still_refused() -> None:
    from app.config.settings import Settings

    with pytest.raises(ValueError):
        Settings(live_trading_enabled=True)
    with pytest.raises(ValueError):
        Settings(workflow_trusted_networks="not-a-network")
