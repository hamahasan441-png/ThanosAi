"""Infinity compute jobs (M13). The only Infinity function that runs in an
isolated child process: one (question, method) experiment, with no store
access. The child gets the arrays it needs and returns the raw result; the
parent writes every record."""

from __future__ import annotations

from typing import Any

__compute_jobs__ = ("experiment",)
JOB_ID = "infinity.experiment"


def experiment(*args: Any) -> dict[str, Any]:
    from research.infinity.engine import experiment as run

    return run(*args)


def register() -> None:
    from ai.compute.isolation import register_job

    register_job(JOB_ID, __name__, "experiment")
