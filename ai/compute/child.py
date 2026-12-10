"""Child side of an isolated job. Imports only the standard library before
the limits are applied; the job's module is imported afterwards.

Protocol: argv[1] is a JSON object of limits. stdin carries one pickle
``{"module", "attr", "args", "kwargs"}`` written by the parent (trusted
direction). stdout carries one pickle envelope ``{"ok", ...}``; the parent
unpickles it with an allowlist, never with ``pickle.loads``.
"""

from __future__ import annotations

import importlib
import json
import pickle
import resource
import socket
import sys
import time
from typing import Any

ALLOWED_PREFIXES = ("research.", "ai.compute.probes")


def _limits(lim: dict[str, Any]) -> None:
    mem = int(lim["memory_mb"]) * 2**20
    cpu = max(1, int(lim["cpu_seconds"] + 0.999))
    resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (16 * 2**20, 16 * 2**20))
    resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))


def _no_network() -> None:
    """Defence in depth only: refuses socket connections made through the
    socket module. It is not a network boundary (no namespace)."""

    def refuse(*_a: Any, **_k: Any) -> Any:
        raise PermissionError("network access is not available to compute jobs")

    socket.socket.connect = refuse  # type: ignore[method-assign]
    socket.socket.connect_ex = refuse  # type: ignore[method-assign]
    socket.socket.sendto = refuse  # type: ignore[method-assign]


def _usage() -> dict[str, float]:
    ru = resource.getrusage(resource.RUSAGE_SELF)
    return {"cpu_s": round(ru.ru_utime + ru.ru_stime, 3),
            "max_rss_mb": round(ru.ru_maxrss / 1024, 1)}


def _emit(envelope: dict[str, Any]) -> None:
    out = sys.stdout.buffer
    out.write(pickle.dumps(envelope, protocol=5))
    out.flush()


def main() -> None:
    lim = json.loads(sys.argv[1])
    _limits(lim)
    _no_network()
    t0 = time.monotonic()
    try:
        # The job is written by the parent over this process's own stdin pipe;
        # the trust runs parent to child. The parent never loads a child's
        # pickle without the allowlist in isolation._Unpickler.
        job = pickle.loads(sys.stdin.buffer.read())  # nosec B301
        module, attr = str(job["module"]), str(job["attr"])
        if not module.startswith(ALLOWED_PREFIXES):
            raise PermissionError(f"module {module} may not run compute jobs")
        mod = importlib.import_module(module)
        if attr not in getattr(mod, "__compute_jobs__", ()):
            raise PermissionError(f"{module}.{attr} is not a registered compute job")
        value = getattr(mod, attr)(*job.get("args", ()), **job.get("kwargs", {}))
        envelope = {"ok": True, "value": value}
    except MemoryError:
        envelope = {"ok": False, "kind": "memory_limit", "error": "MemoryError"}
    except BaseException as exc:  # noqa: BLE001 - reported to the parent
        text = f"{type(exc).__name__}: {exc}"[:500]
        kind = "memory_limit" if ("MemoryError" in text or "Cannot allocate memory" in text
                                  or "failed to map" in text) else "error"
        envelope = {"ok": False, "kind": kind, "error": text}
    envelope["usage"] = {**_usage(), "run_s": round(time.monotonic() - t0, 3)}
    try:
        _emit(envelope)
    except MemoryError:
        _emit({"ok": False, "kind": "memory_limit", "error": "MemoryError while returning"})


if __name__ == "__main__":
    main()
