"""Task registry.

A workflow task step names a task id. The id is looked up here; nothing is
imported from a definition string. Every task declares its schemas,
permissions, timeout, retry and idempotency behaviour, and whether it needs
an approval or reaches outside the process.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ai.workflows.context import ExecutionContext
from ai.workflows.contracts import FieldSpec

# Permissions a task may declare. Anything else is refused at registration.
PERMISSIONS = (
    "none",
    "model_call",
    "network_read",
    "memory_read",
    "memory_write",
    "engineering_read",
    "research_compute",
    # Phase 13: advance a paper account in the simulator. No broker access;
    # "trading" and "order_execution" stay forbidden below.
    "paper_trading",
)
# Never registrable: the workflow engine cannot be given these powers.
FORBIDDEN_PERMISSIONS = (
    "trading",
    "order_execution",
    "broker_settings",
    "shell",
    "code_execution",
    "source_write",
    "git_push",
    "security_policy",
)
_TASK_ID = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")


class TaskError(Exception):
    """A structured task failure. ``category`` decides whether it can be retried."""

    def __init__(
        self,
        category: str,
        message: str,
        *,
        code: str = "",
        retry_after_s: float | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.code = code or category
        self.retry_after_s = retry_after_s
        self.details = details or {}


@dataclass(frozen=True)
class Completed:
    output: dict[str, Any]
    # (event type, payload) pairs published when the step completes.
    events: tuple[tuple[str, dict[str, Any]], ...] = ()


@dataclass(frozen=True)
class Pending:
    """Work continues elsewhere; the engine polls ``external_ref`` later."""

    external_ref: dict[str, Any]
    poll_after_s: float = 5.0


Result = Completed | Pending
RunFn = Callable[[ExecutionContext, dict[str, Any]], Result]
PollFn = Callable[[ExecutionContext, dict[str, Any], dict[str, Any]], Result]


@dataclass(frozen=True)
class TaskSpec:
    id: str
    name: str
    description: str
    version: str
    capability: str
    input_schema: dict[str, FieldSpec]
    output_schema: dict[str, FieldSpec]
    permissions: tuple[str, ...]
    timeout_s: float
    retryable: bool
    # Safe to run again when an earlier attempt's outcome is unknown.
    idempotent: bool
    approval_required: bool
    external_access: tuple[str, ...]
    run: RunFn = field(repr=False, compare=False)
    poll: PollFn | None = field(default=None, repr=False, compare=False)

    def describe(self, configured: bool) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "capability": self.capability,
            "configured": configured,
            "input_schema": {k: v.model_dump() for k, v in self.input_schema.items()},
            "output_schema": {k: v.model_dump() for k, v in self.output_schema.items()},
            "permissions": list(self.permissions),
            "timeout_s": self.timeout_s,
            "retryable": self.retryable,
            "idempotent": self.idempotent,
            "approval_required": self.approval_required,
            "external_access": list(self.external_access),
            "pollable": self.poll is not None,
        }


class TaskRegistry:
    def __init__(self) -> None:
        self._tasks: dict[str, TaskSpec] = {}
        self._configured: dict[str, bool] = {}

    def register(self, spec: TaskSpec, *, configured: bool = True) -> None:
        if not _TASK_ID.match(spec.id):
            raise ValueError(f"task id {spec.id!r} must look like 'area.name'")
        if spec.id in self._tasks:
            raise ValueError(f"task {spec.id} is already registered")
        bad = [p for p in spec.permissions if p not in PERMISSIONS]
        if bad:
            raise ValueError(f"task {spec.id} declares refused permission(s) {bad}")
        if not spec.permissions:
            raise ValueError(f"task {spec.id} must declare its permissions")
        if "memory_write" in spec.permissions and not spec.approval_required:
            raise ValueError(f"task {spec.id} writes memory and must require approval")
        if spec.timeout_s <= 0:
            raise ValueError("timeout must be positive")
        self._tasks[spec.id] = spec
        self._configured[spec.id] = configured

    def get(self, task_id: str) -> TaskSpec | None:
        return self._tasks.get(task_id)

    def configured(self, task_id: str) -> bool:
        return self._configured.get(task_id, False)

    def ids(self) -> list[str]:
        return sorted(self._tasks)

    def describe(self) -> list[dict[str, Any]]:
        return [self._tasks[i].describe(self._configured[i]) for i in self.ids()]
