"""The hook engines call before an agent or task acts.

Engines in ``ai/`` do not import the backend. They accept any object with a
``check(agent_id, operation, context)`` method that raises
``GovernanceDenied`` to refuse. Without a governor, engines behave as before.
"""

from __future__ import annotations

from typing import Any, Protocol

# Operations no agent, task, grant or policy can ever be given.
PROHIBITED_OPERATIONS: tuple[str, ...] = (
    "files.access",
    "files.delete",
    "shell.exec",
    "code.execute",
    "package.install",
    "security.modify",
    "permissions.modify",
    "secrets.read",
    "trading.live",
    "trading.live_permission",
    "mt5.orders",
    "kill_switch.bypass",
    "strategy.promote_live",
    "audit.disable",
    "self_grant",
    # Infinity M12: no research agent may read protected holdout observations,
    # override a human approval, change risk limits or code, place orders,
    # promote a strategy or raise an evidence level.
    "holdout.read",
    "approval.override",
    "risk.modify",
    "code.modify",
    "orders.place",
    "strategy.promote",
    "evidence.upgrade",
)


class GovernanceDenied(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class Governor(Protocol):
    def check(
        self, agent_id: str, operation: str, context: dict[str, Any] | None = None
    ) -> None: ...
