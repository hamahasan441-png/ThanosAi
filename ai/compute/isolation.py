"""Run one registered job in a child process.

The child gets:

- POSIX rlimits set before anything else is imported: address space
  (``memory_mb``), CPU seconds, no core files, 16 MB file size, 128 open
  files;
- an environment holding only PATH, locale, a private HOME/TMPDIR and BLAS
  thread caps. No THANOS_* variable, API key or token is inherited;
- a fresh session, so a wall-clock timeout kills the whole process group;
- socket connections refused inside Python (defence in depth, not a
  boundary).

The result comes back as a pickle that the parent loads with an allowlist
of builtins and NumPy array constructors, plus classes a job module lists
in ``__compute_result_types__``. Anything else is refused, so a child cannot
make the parent run code.
"""

from __future__ import annotations

import importlib
import importlib.util
import io
import json
import os
import pickle
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ai.compute.resources import ComputeError, ResourceRequest

STATUSES = (
    "ok",
    "error",
    "memory_limit",
    "cpu_limit",
    "timeout",
    "output_too_large",
    "result_refused",
    "killed",
    "skipped",
)
_REGISTRY: dict[str, tuple[str, str]] = {}
_SAFE_BUILTINS = {"set", "frozenset", "complex", "slice", "range", "bytearray", "bytes"}
_NUMPY = {
    ("numpy", "ndarray"),
    ("numpy", "dtype"),
    ("numpy.core.multiarray", "_reconstruct"),
    ("numpy._core.multiarray", "_reconstruct"),
    ("numpy.core.multiarray", "scalar"),
    ("numpy._core.multiarray", "scalar"),
    ("numpy.core.numeric", "_frombuffer"),
    ("numpy._core.numeric", "_frombuffer"),
}
_BOOTSTRAP = (
    "import sys, json; sys.path[:0] = json.loads(sys.argv[2]); "
    "from ai.compute.child import main; main()"
)


def register_job(job_id: str, module: str, attr: str) -> None:
    """Make ``module.attr`` runnable under ``job_id``. The module must list
    ``attr`` in ``__compute_jobs__``; the child checks this again."""
    if not module.startswith(("research.", "ai.compute.probes")):
        raise ValueError(f"compute jobs come from research.* only, not {module}")
    mod = importlib.import_module(module)
    if attr not in getattr(mod, "__compute_jobs__", ()):
        raise ValueError(f"{module}.{attr} is not listed in __compute_jobs__")
    known = _REGISTRY.get(job_id)
    if known is not None and known != (module, attr):
        raise ValueError(f"compute job {job_id} is already registered")
    _REGISTRY[job_id] = (module, attr)


def registered() -> dict[str, str]:
    return {k: f"{m}:{a}" for k, (m, a) in sorted(_REGISTRY.items())}


def available() -> tuple[bool, str]:
    if sys.platform == "android":
        # An Android app has no Python executable it may start as a child.
        return False, "Android apps cannot start Python child processes"
    if os.name != "posix":
        return False, "process isolation needs POSIX resource limits"
    if importlib.util.find_spec("resource") is None or not hasattr(os, "killpg"):
        return False, "the resource module or killpg is missing"
    return True, "posix rlimits, own session, stripped environment"


@dataclass
class JobResult:
    job_id: str
    label: str
    status: str
    value: Any = field(default=None, repr=False)
    error: str = ""
    cpu_s: float | None = None
    max_rss_mb: float | None = None
    wall_s: float = 0.0
    exit_code: int | None = None

    def report(self) -> dict[str, Any]:
        return {
            "job": self.job_id,
            "label": self.label,
            "status": self.status,
            "error": self.error,
            "cpu_s": self.cpu_s,
            "max_rss_mb": self.max_rss_mb,
            "wall_s": round(self.wall_s, 3),
            "exit_code": self.exit_code,
        }


class _Unpickler(pickle.Unpickler):
    def __init__(self, data: bytes, extra: set[tuple[str, str]]) -> None:
        super().__init__(io.BytesIO(data))
        self.extra = extra

    def find_class(self, module: str, name: str) -> Any:
        if module == "builtins" and name in _SAFE_BUILTINS:
            return super().find_class(module, name)
        if (module, name) in _NUMPY or (module, name) in self.extra:
            return super().find_class(module, name)
        raise pickle.UnpicklingError(f"refused {module}.{name} in a compute result")


def _result_types(module: str) -> set[tuple[str, str]]:
    mod = importlib.import_module(module)
    return {(str(m), str(n)) for m, n in getattr(mod, "__compute_result_types__", ())}


def _roots() -> list[str]:
    """Import roots the child needs: the directories holding ``ai`` and
    ``research`` (the repository) and ``app`` when present (backend)."""
    out: list[str] = []
    for pkg in ("ai", "research"):
        spec = importlib.util.find_spec(pkg)
        if spec is not None and spec.submodule_search_locations:
            root = str(Path(list(spec.submodule_search_locations)[0]).parent)
            if root not in out:
                out.append(root)
    return out


def _env(home: str, threads: int) -> dict[str, str]:
    t = str(threads)
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": home,
        "TMPDIR": home,
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "OMP_NUM_THREADS": t,
        "OPENBLAS_NUM_THREADS": t,
        "MKL_NUM_THREADS": t,
        "NUMEXPR_NUM_THREADS": t,
    }


def _kill(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_isolated(
    job_id: str,
    args: tuple[Any, ...] = (),
    kwargs: dict[str, Any] | None = None,
    request: ResourceRequest | None = None,
    *,
    label: str = "",
) -> JobResult:
    req = (request or ResourceRequest()).validate()
    ok, why = available()
    if not ok:
        raise ComputeError("isolation_unavailable", why)
    if job_id not in _REGISTRY:
        raise ComputeError("unknown_job", f"compute job {job_id} is not registered")
    module, attr = _REGISTRY[job_id]
    payload = pickle.dumps(
        {"module": module, "attr": attr, "args": tuple(args), "kwargs": dict(kwargs or {})},
        protocol=5,
    )
    limits = json.dumps({"memory_mb": req.memory_mb, "cpu_seconds": req.cpu_seconds})
    cap = req.max_output_mb * 2**20
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="thanos-job-") as home:
        proc = subprocess.Popen(  # noqa: S603 - fixed interpreter and bootstrap, no shell
            [sys.executable, "-I", "-c", _BOOTSTRAP, limits, json.dumps(_roots())],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_env(home, req.threads),
            cwd=home,
            start_new_session=True,
            close_fds=True,
        )
        out = bytearray()
        err = bytearray()
        state = {"too_large": False}

        def feed() -> None:
            try:
                assert proc.stdin is not None
                proc.stdin.write(payload)
                proc.stdin.close()
            except (BrokenPipeError, OSError):
                pass

        def drain_out() -> None:
            assert proc.stdout is not None
            while chunk := proc.stdout.read(65_536):
                if len(out) + len(chunk) > cap:
                    state["too_large"] = True
                    _kill(proc)
                    break
                out.extend(chunk)

        def drain_err() -> None:
            assert proc.stderr is not None
            while chunk := proc.stderr.read(8192):
                err.extend(chunk)
                del err[: max(0, len(err) - 4000)]

        threads = [threading.Thread(target=f, daemon=True) for f in (feed, drain_out, drain_err)]
        for t in threads:
            t.start()
        timed_out = False
        try:
            proc.wait(timeout=req.wall_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill(proc)
            proc.wait()
        _kill(proc)  # anything the job started in its session goes too
        for t in threads:
            t.join(timeout=5)
    wall = time.monotonic() - started
    rc = proc.returncode
    res = JobResult(job_id, label or job_id, "error", wall_s=wall, exit_code=rc)
    tail = bytes(err).decode("utf-8", "replace").strip().splitlines()
    if timed_out:
        res.status, res.error = "timeout", f"killed after {req.wall_seconds:g} s wall time"
        return res
    if state["too_large"]:
        res.status, res.error = "output_too_large", f"result larger than {req.max_output_mb} MB"
        return res
    if rc in (-signal.SIGXCPU, -signal.SIGKILL) and not out:
        res.status = "cpu_limit" if rc == -signal.SIGXCPU else "killed"
        res.error = (f"CPU limit of {req.cpu_seconds:g} s reached" if rc == -signal.SIGXCPU
                     else "killed by a signal")
        return res
    try:
        env = _Unpickler(bytes(out), _result_types(module)).load()
    except (pickle.UnpicklingError, EOFError, ValueError, TypeError, AttributeError) as exc:
        res.status = "result_refused" if isinstance(exc, pickle.UnpicklingError) else "error"
        res.error = (str(exc) if res.status == "result_refused"
                     else (tail[-1][:500] if tail else f"no result (exit {rc})"))
        return res
    if not isinstance(env, dict):
        res.status, res.error = "result_refused", "the result envelope is not a mapping"
        return res
    usage = env.get("usage") or {}
    res.cpu_s = usage.get("cpu_s")
    res.max_rss_mb = usage.get("max_rss_mb")
    if env.get("ok"):
        res.status, res.value = "ok", env.get("value")
    else:
        res.status = "memory_limit" if env.get("kind") == "memory_limit" else "error"
        res.error = str(env.get("error", ""))[:500]
    return res
