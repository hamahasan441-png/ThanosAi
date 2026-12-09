"""Trade lifecycle state machine (Phase 13 section 10).

Every transition is checked against this table and recorded as an
immutable event. ``submitted_to_simulator`` is reachable only from
``risk_approved``, and ``risk_approved`` only from ``risk_check``, so no
path skips the risk engine. ``unknown`` is never treated as a fill: it
leaves only through an explicit reconciliation with evidence.
"""

from __future__ import annotations

STATES = (
    "created",
    "risk_check",
    "risk_approved",
    "submitted_to_simulator",
    "accepted",
    "partially_filled",
    "filled",
    "position_open",
    "exit_requested",
    "closed",
    "rejected",
    "cancelled",
    "expired",
    "failed",
    "unknown",
)

TRANSITIONS: dict[str, set[str]] = {
    "created": {"risk_check", "cancelled"},
    "risk_check": {"risk_approved", "rejected"},
    "risk_approved": {"submitted_to_simulator", "cancelled", "expired"},
    "submitted_to_simulator": {"accepted", "rejected", "expired", "unknown"},
    "accepted": {"partially_filled", "filled", "cancelled", "expired", "unknown"},
    "partially_filled": {"filled", "position_open", "cancelled"},
    "filled": {"position_open"},
    "position_open": {"exit_requested"},
    "exit_requested": {"closed", "unknown", "failed"},
    # Reconciliation only: the store requires evidence for these.
    "unknown": {"position_open", "rejected", "closed", "failed"},
    "closed": set(),
    "rejected": set(),
    "cancelled": set(),
    "expired": set(),
    "failed": set(),
}
TERMINAL = frozenset(s for s, nxt in TRANSITIONS.items() if not nxt)
RECONCILE_FROM = frozenset({"unknown"})


class TransitionError(ValueError):
    pass


def check(current: str | None, target: str) -> None:
    if target not in STATES:
        raise TransitionError(f"unknown state {target}")
    if current is None:
        if target != "created":
            raise TransitionError("a trade starts in created")
        return
    if target not in TRANSITIONS[current]:
        raise TransitionError(f"cannot move a trade from {current} to {target}")


def path_ok(history: list[str]) -> bool:
    """True if a recorded history is a legal path from ``created``."""
    prev: str | None = None
    for s in history:
        try:
            check(prev, s)
        except TransitionError:
            return False
        prev = s
    return True
