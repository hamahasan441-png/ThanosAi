"""Pillar 1 (CP-044): work survives Android killing the app's process.

On the phone, one process owns the database. When Android kills it, a step
that was running keeps a lease in the database that nothing will renew. The
first start of the next process releases those leases at once, and the
engine's ordinary rules decide what happens: an idempotent step is retried,
a step that may have acted is never repeated and its run waits for a person.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest

from ai.workflows.adapters import Capabilities, build_registry
from ai.workflows.contracts import FieldSpec
from ai.workflows.engine import WorkflowEngine
from ai.workflows.registry import Completed, TaskSpec
from ai.workflows.storage import Store

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"


def _spec(task_id: str, run: Any, **kw: Any) -> TaskSpec:
    base: dict[str, Any] = {
        "id": task_id, "name": task_id, "description": f"test task {task_id}",
        "version": "1", "capability": "test",
        "input_schema": {"text": FieldSpec(type="string", required=False, default="")},
        "output_schema": {}, "permissions": ("none",), "timeout_s": 30,
        "retryable": True, "idempotent": True, "approval_required": False,
        "external_access": (), "run": run,
    }
    base.update(kw)
    return TaskSpec(**base)


def _echo(ctx: Any, inputs: dict[str, Any]) -> Completed:
    return Completed({"attempt": ctx.attempt})


class _FrozenClock:
    t = 1_800_000_000.0

    def __call__(self) -> float:
        return self.t


def _engine(tmp_path: Path, clock: Any) -> WorkflowEngine:
    reg = build_registry(Capabilities())
    reg.register(_spec("test.safe", _echo))
    reg.register(_spec("test.unsafe", _echo, idempotent=False))
    return WorkflowEngine(Store(f"sqlite:///{tmp_path / 'wf.db'}"), reg, clock=clock)


def test_release_retries_safe_steps_and_never_repeats_consequential_ones(tmp_path: Path) -> None:
    clock = _FrozenClock()  # no time passes: the leases have NOT expired on their own
    e = _engine(tmp_path, clock)
    e.create_workflow({"id": "demo", "name": "Demo", "steps": [
        {"id": "s", "type": "task", "task": "test.safe"},
        {"id": "u", "type": "task", "task": "test.unsafe"},
    ]}, "t")
    run, _ = e.start("demo", {})
    e.advance(run["id"], "w")
    dead = [e.claim(f"{run['id']}:s", "dead-process"), e.claim(f"{run['id']}:u", "dead-process")]
    assert all(dead)
    # The ordinary reconcile would wait for the 60 s lease.
    assert e.reconcile("new-process")["leases_expired"] == 0

    out = e.release_dead_process_leases("new-process")

    assert out == {"released": 2, "retrying": 1, "needs_review": 1}
    st = {s["step_id"]: s["status"] for s in e.steps(run["id"])}
    assert st == {"s": "retrying", "u": "failed"}
    # The dead process's late result is discarded, and the run waits for a person.
    assert e.finish(dead[0], result=Completed({"late": True})) == "discarded"
    e.advance(run["id"], "w")
    assert e.execution(run["id"])["status"] == "recovery_required"
    # Running it again finds nothing more to release.
    assert e.release_dead_process_leases("new-process")["released"] == 0


def test_release_leaves_the_live_workers_own_leases_alone(tmp_path: Path) -> None:
    e = _engine(tmp_path, _FrozenClock())
    e.create_workflow({"id": "demo", "name": "Demo", "steps": [
        {"id": "s", "type": "task", "task": "test.safe"}]}, "t")
    run, _ = e.start("demo", {})
    e.advance(run["id"], "w")
    mine = e.claim(f"{run['id']}:s", "live")
    assert mine is not None
    assert e.release_dead_process_leases("live")["released"] == 0
    assert e.finish(mine, result=Completed({"ok": True})) != "discarded"


# ---------------------------------------------------------------- real kill

_PATCH = textwrap.dedent('''
    import os, time
    from pathlib import Path
    from ai.workflows.contracts import FieldSpec
    from ai.workflows.registry import Completed, TaskSpec
    import app.services.workflow_runtime as wr

    MARK = Path(os.environ["THANOS_TEST_MARK"])

    def slow(ctx, inputs):
        MARK.mkdir(parents=True, exist_ok=True)
        (MARK / f"attempt{ctx.attempt}").write_text(str(os.getpid()))
        if ctx.attempt == 1:
            time.sleep(600)  # the process is killed in here
        return Completed({"attempt": ctx.attempt, "pid": os.getpid()})

    _orig = wr.build_registry

    def build_registry(caps):
        reg = _orig(caps)
        reg.register(TaskSpec(
            id="test.slow", name="slow", description="sleeps on its first attempt",
            version="1", capability="test",
            input_schema={"text": FieldSpec(type="string", required=False, default="")},
            output_schema={}, permissions=("none",), timeout_s=900, retryable=True,
            idempotent=True, approval_required=False, external_access=(), run=slow))
        return reg

    wr.build_registry = build_registry
''')

_FIRST = _PATCH + textwrap.dedent('''
    import sys
    from app.embedded import EmbeddedServer, build_settings
    srv = EmbeddedServer(build_settings(sys.argv[1]), int(sys.argv[2]))
    st = srv.start()
    assert st["state"] == "running", st
    eng = srv.workflows.engine
    eng.create_workflow({"id": "longjob", "name": "Long job", "steps": [
        {"id": "work", "type": "task", "task": "test.slow",
         "retry": {"max_attempts": 3, "initial_delay_s": 0.2, "jitter": False}}]}, "t")
    run, _ = eng.start("longjob", {})
    print(run["id"], flush=True)
    time.sleep(3600)
''')


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(cond: Any, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.1)
    return bool(cond())


@pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="needs POSIX SIGKILL")
def test_a_killed_process_resumes_its_running_step_on_the_next_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, mark = tmp_path / "home", tmp_path / "mark"
    script = tmp_path / "first.py"
    script.write_text(_FIRST)
    env = {**os.environ, "THANOS_TEST_MARK": str(mark),
           "PYTHONPATH": os.pathsep.join([str(BACKEND), str(ROOT)])}
    proc = subprocess.Popen([sys.executable, str(script), str(home), str(_free_port())],
                            cwd=BACKEND, env=env, stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout is not None
        run_id = proc.stdout.readline().strip()
        assert run_id, "the first process did not start the run"
        assert _wait(lambda: (mark / "attempt1").exists(), 60), "the step never started"
    finally:
        proc.send_signal(signal.SIGKILL)  # what Android does to a background app
        proc.wait(10)
    assert proc.returncode == -signal.SIGKILL

    # The next process: same data directory, a fresh Python process's first start.
    import app.services.workflow_runtime as wr
    from app.embedded import EmbeddedServer, build_settings

    monkeypatch.setenv("THANOS_TEST_MARK", str(mark))
    # monkeypatch restores the real registry builder after the test.
    monkeypatch.setattr(wr, "build_registry", wr.build_registry)
    exec(compile(_PATCH, "patch", "exec"), {})  # noqa: S102 - the test's own task, as above
    srv = EmbeddedServer(build_settings(home), _free_port(), recover_dead_process=True)
    started = time.monotonic()
    try:
        st = srv.start()
        assert st["state"] == "running", st
        assert st["recovered"] == {"released": 1, "retrying": 1, "needs_review": 0}
        eng = srv.workflows.engine
        assert _wait(lambda: eng.execution(run_id)["status"] == "completed", 30), (
            eng.execution(run_id), eng.steps(run_id))
        took = time.monotonic() - started
    finally:
        srv.stop()
    step = eng.steps(run_id)[0]
    assert step["attempt"] == 2
    assert (mark / "attempt2").read_text() == str(os.getpid())
    # Well inside the 60 s lease the old process held: no waiting it out.
    assert took < eng.lease_s / 2, took


def test_resources_are_measured_and_unknown_is_none_not_zero(tmp_path: Path, monkeypatch) -> None:
    from app import embedded

    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.bin").write_bytes(b"x" * 3000)
    (tmp_path / "b.bin").write_bytes(b"y" * 1000)
    got = embedded.resources(tmp_path)
    assert got["data_bytes"] == 4000
    assert got["cpu_seconds"] >= 0
    assert got["threads"] >= 1
    assert got["disk_free_bytes"] and got["disk_free_bytes"] > 0
    if Path("/proc/self/status").exists():
        assert got["memory_bytes"] and got["memory_bytes"] > 1_000_000

    real = Path.read_text

    def no_proc(self, *a, **k):
        if str(self) == "/proc/self/status":
            raise OSError("not exposed")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", no_proc)
    assert embedded.resources(tmp_path)["memory_bytes"] is None
