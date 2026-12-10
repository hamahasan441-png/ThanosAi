"""Resource requests and measured host capacity."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


class ComputeError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ResourceRequest:
    """Limits for one job. CPU seconds and memory become rlimits in the
    child; wall seconds is enforced by the parent with a kill."""

    cpu_seconds: float = 60.0
    memory_mb: int = 1024
    wall_seconds: float = 60.0
    gpus: int = 0
    max_output_mb: int = 32
    threads: int = 1

    def validate(self) -> ResourceRequest:
        if self.gpus:
            raise ComputeError(
                "gpu_unavailable",
                "no GPU is detected or supported on this deployment; GPU requests are refused",
            )
        checks = (
            (1 <= self.cpu_seconds <= 3600, "cpu_seconds must be 1..3600"),
            (128 <= self.memory_mb <= 65_536, "memory_mb must be 128..65536"),
            (1 <= self.wall_seconds <= 3600, "wall_seconds must be 1..3600"),
            (1 <= self.max_output_mb <= 256, "max_output_mb must be 1..256"),
            (1 <= self.threads <= 16, "threads must be 1..16"),
        )
        for ok, why in checks:
            if not ok:
                raise ComputeError("invalid_request", why)
        return self

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def _meminfo_mb() -> int | None:
    text = _read("/proc/meminfo")
    if text:
        for line in text.splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) // 1024
    try:
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2**20)
    except (ValueError, OSError, AttributeError):
        return None


def host_capacity() -> dict[str, Any]:
    """What this process can measure about its host. Unknown is reported as
    null, never guessed. GPUs are not detected and not supported."""
    try:
        cpus = len(os.sched_getaffinity(0))
    except AttributeError:
        cpus = os.cpu_count()
    cgroup_mem = _read("/sys/fs/cgroup/memory.max")
    cgroup_cpu = _read("/sys/fs/cgroup/cpu.max")
    limit_mb = None
    if cgroup_mem and cgroup_mem.isdigit():
        limit_mb = int(cgroup_mem) // 2**20
    cpu_quota = None
    if cgroup_cpu and not cgroup_cpu.startswith("max"):
        quota, period = cgroup_cpu.split()[:2]
        cpu_quota = round(int(quota) / int(period), 2)
    return {
        "cpus": cpus,
        "memory_mb": _meminfo_mb(),
        "cgroup_memory_limit_mb": limit_mb,
        "cgroup_cpu_quota": cpu_quota,
        "gpu": {
            "supported": False,
            "detected": None,
            "note": "GPUs are neither detected nor used; a job that requests one is refused",
        },
        "measured_by": "this API process (the worker host may differ)",
    }
