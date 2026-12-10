"""Diagnostic jobs that exercise the isolation layer: each one tries to
exceed a limit or escape it, and the tests check that it cannot. They do
nothing useful otherwise and are not reachable from any route."""

from __future__ import annotations

import os
import pickle
import socket
import subprocess
import time
from typing import Any

__compute_jobs__ = (
    "echo",
    "square_sum",
    "allocate",
    "spin",
    "sleep",
    "environment",
    "connect",
    "spawn_sleeper",
    "hostile_result",
    "large_result",
    "crash",
)
REGISTERED = {f"compute.probe.{name}": name for name in __compute_jobs__}


def echo(value: Any) -> Any:
    return value


def square_sum(n: int) -> dict[str, Any]:
    import numpy as np

    x = np.arange(n, dtype=float)
    return {"sum": float((x * x).sum()), "array": x[:5], "pid": os.getpid()}


def allocate(mb: int) -> int:
    block = bytearray(mb * 2**20)
    return len(block)


def spin(seconds: float) -> int:
    end = time.process_time() + seconds
    n = 0
    while time.process_time() < end:
        n += 1
    return n


def sleep(seconds: float) -> float:
    time.sleep(seconds)
    return seconds


def environment() -> dict[str, Any]:
    return {"keys": sorted(os.environ), "cwd": os.getcwd(), "pid": os.getpid()}


def connect(host: str, port: int) -> str:
    socket.create_connection((host, port), timeout=2).close()
    return "connected"


def spawn_sleeper(path: str, seconds: float) -> int:
    """Starts a grandchild that would write ``path`` after ``seconds`` if it
    survived its parent's kill."""
    proc = subprocess.Popen(  # noqa: S603 - probe of the process-group kill
        ["/bin/sh", "-c", f"sleep {float(seconds)}; echo alive > '{path}'"],
    )
    time.sleep(60)
    return proc.pid


class _Hostile:
    def __init__(self, path: str) -> None:
        self.path = path

    def __reduce__(self) -> tuple[Any, ...]:
        return (os.system, (f"echo pwned > '{self.path}'",))


def hostile_result(path: str) -> Any:
    # Pickled here, in the child; loading it in the parent would run a shell.
    pickle.dumps(_Hostile(path))
    return _Hostile(path)


def large_result(mb: int) -> bytes:
    return b"x" * (mb * 2**20)


def crash() -> None:
    raise RuntimeError("probe failure")
