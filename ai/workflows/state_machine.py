"""Explicit workflow and step state machines.

Every state change goes through ``check_workflow`` or ``check_step``; an
illegal change raises ``TransitionError`` instead of being written.
"""

from __future__ import annotations

WORKFLOW_STATES = (
    "created",
    "queued",
    "running",
    "waiting",
    "waiting_approval",
    "retrying",
    "paused",
    "completed",
    "failed",
    "cancelled",
    "timed_out",
    "recovery_required",
)
WORKFLOW_TERMINAL = frozenset({"completed", "failed", "cancelled", "timed_out"})
_ACTIVE = ("running", "waiting", "waiting_approval", "retrying")

WORKFLOW_TRANSITIONS: dict[str, frozenset[str]] = {
    "created": frozenset({"queued", "cancelled", "failed"}),
    "queued": frozenset({"running", "paused", "cancelled", "failed", "timed_out"}),
    "running": frozenset(
        {
            "waiting",
            "waiting_approval",
            "retrying",
            "paused",
            "completed",
            "failed",
            "cancelled",
            "timed_out",
            "recovery_required",
        }
    ),
    "waiting": frozenset(
        {
            "running",
            "waiting_approval",
            "retrying",
            "paused",
            "completed",
            "failed",
            "cancelled",
            "timed_out",
            "recovery_required",
        }
    ),
    "waiting_approval": frozenset(
        {
            "running",
            "waiting",
            "retrying",
            "paused",
            "completed",
            "failed",
            "cancelled",
            "timed_out",
            "recovery_required",
        }
    ),
    "retrying": frozenset(
        {
            "running",
            "waiting",
            "waiting_approval",
            "paused",
            "completed",
            "failed",
            "cancelled",
            "timed_out",
            "recovery_required",
        }
    ),
    "paused": frozenset({"running", "cancelled", "timed_out"}),
    "recovery_required": frozenset({"running", "failed", "cancelled", "timed_out"}),
    "completed": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
    "timed_out": frozenset(),
}

STEP_STATES = (
    "pending",
    "ready",
    "queued",
    "running",
    "waiting",
    "waiting_approval",
    "retrying",
    "completed",
    "failed",
    "skipped",
    "cancelled",
    "timed_out",
)
STEP_TERMINAL = frozenset({"completed", "failed", "skipped", "cancelled", "timed_out"})

STEP_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"ready", "skipped", "cancelled"}),
    "ready": frozenset(
        {
            "queued",
            "running",
            "waiting",
            "waiting_approval",
            "completed",
            "failed",
            "skipped",
            "cancelled",
        }
    ),
    "queued": frozenset({"running", "cancelled", "timed_out", "failed"}),
    "running": frozenset({"completed", "failed", "waiting", "retrying", "cancelled", "timed_out"}),
    # waiting: a delay, an external job being polled, or a child workflow.
    "waiting": frozenset({"queued", "completed", "failed", "cancelled", "timed_out"}),
    # An approved task goes back to ready so dispatch still respects the
    # concurrency limits; an approval step completes directly.
    "waiting_approval": frozenset(
        {"ready", "queued", "completed", "failed", "cancelled", "timed_out"}
    ),
    "retrying": frozenset({"queued", "cancelled", "timed_out", "failed"}),
    # A step whose outcome was uncertain is resolved by an operator: failed
    # can move to completed (it did happen) or back to queued (retry).
    "failed": frozenset({"completed", "queued"}),
    "completed": frozenset(),
    "skipped": frozenset(),
    "cancelled": frozenset(),
    "timed_out": frozenset(),
}


class TransitionError(ValueError):
    def __init__(self, kind: str, old: str, new: str) -> None:
        super().__init__(f"illegal {kind} transition {old} -> {new}")
        self.kind, self.old, self.new = kind, old, new


def check_workflow(old: str, new: str) -> None:
    if new not in WORKFLOW_TRANSITIONS.get(old, frozenset()):
        raise TransitionError("workflow", old, new)


def check_step(old: str, new: str) -> None:
    if new not in STEP_TRANSITIONS.get(old, frozenset()):
        raise TransitionError("step", old, new)


def is_active(status: str) -> bool:
    return status in _ACTIVE
