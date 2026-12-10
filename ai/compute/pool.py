"""Parallel isolated jobs under a process-wide budget.

``ComputePool`` admits a job only while a slot is free and the memory the
running jobs requested, plus this one, fits the memory budget. Several
callers in one worker process (two cycles on two worker threads) share the
same pool, so the budget holds for the whole process. Results come back in
submission order, so a merge that follows is deterministic.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from ai.compute.isolation import JobResult, run_isolated
from ai.compute.resources import ComputeError, ResourceRequest


@dataclass(frozen=True)
class Job:
    job_id: str
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)
    request: ResourceRequest = field(default_factory=ResourceRequest)
    label: str = ""


class ComputePool:
    def __init__(self, max_parallel: int, memory_budget_mb: int) -> None:
        if not 1 <= max_parallel <= 64:
            raise ValueError("max_parallel must be 1..64")
        if memory_budget_mb < 128:
            raise ValueError("memory_budget_mb must be at least 128")
        self.max_parallel = max_parallel
        self.memory_budget_mb = memory_budget_mb
        self._cond = threading.Condition()
        self._active = 0
        self._memory = 0
        self._peak = 0
        self._done = 0

    def stats(self) -> dict[str, Any]:
        with self._cond:
            return {
                "max_parallel": self.max_parallel,
                "memory_budget_mb": self.memory_budget_mb,
                "active_jobs": self._active,
                "memory_in_use_mb": self._memory,
                "peak_parallel": self._peak,
                "jobs_finished": self._done,
            }

    def _acquire(self, mb: int, deadline: float | None) -> bool:
        with self._cond:
            while self._active >= self.max_parallel or self._memory + mb > self.memory_budget_mb:
                left = None if deadline is None else deadline - time.monotonic()
                if left is not None and left <= 0:
                    return False
                self._cond.wait(timeout=0.5 if left is None else min(0.5, left))
            self._active += 1
            self._memory += mb
            self._peak = max(self._peak, self._active)
            return True

    def _release(self, mb: int) -> None:
        with self._cond:
            self._active -= 1
            self._memory -= mb
            self._done += 1
            self._cond.notify_all()

    def _one(self, job: Job, deadline: float | None) -> JobResult:
        label = job.label or job.job_id
        if not self._acquire(job.request.memory_mb, deadline):
            return JobResult(job.job_id, label, "skipped",
                             error="the time budget ended before a slot was free")
        try:
            req = job.request
            if deadline is not None:
                left = deadline - time.monotonic()
                if left < 1:
                    return JobResult(job.job_id, label, "skipped",
                                     error="the time budget ended before the job started")
                if left < req.wall_seconds:
                    req = ResourceRequest(**{**req.as_dict(), "wall_seconds": left})
            return run_isolated(job.job_id, job.args, job.kwargs, req, label=label)
        finally:
            self._release(job.request.memory_mb)

    def run(self, jobs: list[Job], *, parallelism: int, deadline: float | None = None
            ) -> list[JobResult]:
        """Run ``jobs`` with at most ``parallelism`` of them at once (and at
        most the pool's own limit across all callers)."""
        if not jobs:
            return []
        for j in jobs:
            j.request.validate()
            if j.request.memory_mb > self.memory_budget_mb:
                raise ComputeError(
                    "over_memory_budget",
                    f"{j.label or j.job_id} asks {j.request.memory_mb} MB; the pool budget is "
                    f"{self.memory_budget_mb} MB",
                )
        width = max(1, min(parallelism, self.max_parallel, len(jobs)))
        with ThreadPoolExecutor(width, thread_name_prefix="compute") as ex:
            futures = [ex.submit(self._one, j, deadline) for j in jobs]
            return [f.result() for f in futures]


_SHARED: dict[tuple[int, int], ComputePool] = {}
_SHARED_LOCK = threading.Lock()


def shared_pool(max_parallel: int, memory_budget_mb: int) -> ComputePool:
    """One pool per process and configuration."""
    key = (max_parallel, memory_budget_mb)
    with _SHARED_LOCK:
        pool = _SHARED.get(key)
        if pool is None:
            pool = _SHARED[key] = ComputePool(max_parallel, memory_budget_mb)
        return pool
