"""Admission quotas per principal.

The ledger is the durable record of what was started: for Infinity cycles,
the workflow executions, whose inputs carry the principal and the CPU
seconds charged at admission. A run is charged its upper bound when it is
admitted (jobs x CPU seconds per job), because a killed child cannot
report what it used. Nothing is refunded; quotas are conservative.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

# Workflow terminal states; every other state still holds a run slot.
TERMINAL = frozenset({"completed", "failed", "cancelled", "timed_out"})
DAY_S = 86_400.0


@dataclass(frozen=True)
class QuotaPolicy:
    max_active: int
    cpu_seconds_per_day: float

    def as_dict(self) -> dict[str, Any]:
        return {"max_active_runs": self.max_active,
                "cpu_seconds_per_day": self.cpu_seconds_per_day}


@dataclass(frozen=True)
class Usage:
    active: int
    charged_cpu_s_24h: float
    runs_24h: int

    def as_dict(self) -> dict[str, Any]:
        return {"active_runs": self.active,
                "charged_cpu_seconds_24h": round(self.charged_cpu_s_24h, 1),
                "runs_24h": self.runs_24h}


@dataclass(frozen=True)
class Decision:
    admitted: bool
    code: str
    reason: str
    usage: Usage


def usage_of(entries: Iterable[dict[str, Any]], principal: str, now: float) -> Usage:
    """``entries``: dicts with ``principal``, ``status``, ``created_at`` and
    ``charge_cpu_s``."""
    active = runs = 0
    charged = 0.0
    for e in entries:
        if e.get("principal") != principal:
            continue
        if e.get("status") not in TERMINAL:
            active += 1
        if now - float(e.get("created_at") or 0) <= DAY_S:
            runs += 1
            charged += float(e.get("charge_cpu_s") or 0)
    return Usage(active, charged, runs)


def admit(policy: QuotaPolicy, usage: Usage, charge_cpu_s: float) -> Decision:
    if usage.active >= policy.max_active:
        return Decision(False, "compute_quota_active",
                        f"{usage.active} runs are still active; the limit is {policy.max_active}",
                        usage)
    if usage.charged_cpu_s_24h + charge_cpu_s > policy.cpu_seconds_per_day:
        return Decision(
            False, "compute_quota_cpu",
            f"this run would charge {charge_cpu_s:g} CPU s; {usage.charged_cpu_s_24h:g} of "
            f"{policy.cpu_seconds_per_day:g} were charged in the last 24 h",
            usage,
        )
    return Decision(True, "admitted", "within quota", usage)
