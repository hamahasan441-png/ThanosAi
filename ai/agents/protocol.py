"""Internal task and message contracts. Unstructured text cannot skip validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

MESSAGE_TYPES = frozenset(
    {
        "task_assignment",
        "task_acceptance",
        "progress",
        "result",
        "clarification",
        "dependency",
        "failure",
        "review_request",
        "approval_request",
        "cancellation",
    }
)
TRUST_LABELS = frozenset({"system", "user", "external", "agent", "tool", "verified"})


class ProtocolError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class Task:
    task_id: str
    parent_task_id: str | None
    objective: str
    description: str
    agent_id: str
    capabilities: tuple[str, ...]
    depends_on: tuple[str, ...]
    priority: int
    timeout_seconds: float
    output_format: str
    verification: str
    risk: str
    approval_required: bool
    kind: str
    status: str = "pending"
    error: str | None = None
    output: str | None = None
    model: str | None = None
    provider: str | None = None
    strategy: str | None = None
    retryable: bool = False
    attempts: int = 0
    approval_id: str | None = None
    blocked_reason: str | None = None


@dataclass
class WorkspaceItem:
    item_id: str
    trust: str
    text: str

    def __post_init__(self) -> None:
        if self.trust not in TRUST_LABELS:
            raise ProtocolError("bad_trust", "workspace trust label is invalid")
        if self.text == "":
            raise ProtocolError("empty_workspace", "workspace text cannot be empty")


@dataclass
class Approval:
    approval_id: str
    run_id: str
    task_id: str
    agent_id: str
    tool_id: str
    params: dict[str, object]
    reason: str
    status: str
    expires_at: str
    approver: str | None = None
    approver_authenticated: bool = False


@dataclass
class Run:
    run_id: str
    correlation_id: str
    objective: str
    mode: str
    strategy_reason: str
    status: str
    tasks: list[Task] = field(default_factory=list)
    messages: list[dict[str, object]] = field(default_factory=list)
    workspace: list[WorkspaceItem] = field(default_factory=list)
    consensus: str = "not_claimed"
    final: str | None = None
    idempotency_key: str | None = None
    created_at: str = ""
    replanned: bool = False


def make_message(
    *,
    message_id: str,
    sender: str,
    receiver: str,
    task_id: str,
    message_type: str,
    correlation_id: str,
    payload: str,
    priority: int = 0,
) -> dict[str, object]:
    if message_type not in MESSAGE_TYPES:
        raise ProtocolError("bad_message_type", "message type is not allowed")
    if not payload.strip():
        raise ProtocolError("empty_payload", "message payload cannot be empty")
    if not sender.strip() or not receiver.strip():
        raise ProtocolError("bad_route", "sender and receiver are required")
    return {
        "message_id": message_id,
        "sender": sender,
        "receiver": receiver,
        "task_id": task_id,
        "message_type": message_type,
        "timestamp": utc_now(),
        "correlation_id": correlation_id,
        "payload": payload,
        "priority": priority,
        "provenance": "thanos.agents",
    }
