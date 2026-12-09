"""Roles, permissions and the safety invariants no role can override.

Authorization is default-deny. A permission not listed for a role is refused.
Attribute rules (``authorize``) narrow what a role may do to a given resource;
they never widen it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PERMISSIONS: dict[str, str] = {
    "system:read": "provider list, market catalogue, workflow system status",
    "research:read": "read datasets, studies, reports and experiments",
    "research:write": "create experiments, run studies, start research jobs",
    "data:acquire": "start or resume data acquisitions and imports",
    "ai:invoke": "call a model provider through the gateway",
    "agents:read": "read agent runs and catalogue",
    "agents:run": "start, retry or cancel agent runs",
    "agents:approve": "decide agent tool approvals",
    "agents:configure": "change an agent's model strategy",
    "memory:read": "search and read memories",
    "memory:write": "add, archive, promote, import or delete memories",
    "web:read": "read stored web research",
    "web:fetch": "fetch public pages and run web research",
    "engineering:read": "read projects, runs and reviews",
    "engineering:run": "register projects, run plans, tests and sandboxed checks",
    "engineering:approve": "approve, apply or roll back source changes",
    "workflow:read": "read workflows, runs, events and dead letters",
    "workflow:define": "create or change workflow definitions and schedules",
    "workflow:run": "start, pause, resume or cancel workflow runs",
    "workflow:approve": "decide workflow approvals and resolve uncertain steps",
    "trading:read": "read trading state, telemetry and the trading journal",
    "trading:strategy": "register and evaluate strategy packages",
    "trading:simulate": "run the execution simulator",
    "trading:paper": "create, start, pause, resume, stop and review paper accounts",
    "trading:kill": "engage a kill switch",
    "trading:kill_release": "release an engaged kill switch",
    "trading:risk": "publish a new risk profile version",
    "trading:mt5_admin": "pair terminals, request data, declare symbol specs",
    "trading:governance": "mark holdout reservations compromised",
    "security:read": "security overview, sessions overview, API status",
    "security:admin": "rotate keys, change security configuration snapshots",
    "identity:manage": "create users, change roles, revoke sessions and tokens",
    "audit:read": "read the security audit trail",
    "incidents:read": "read security incidents",
    "incidents:manage": "acknowledge, escalate and resolve incidents",
    "governance:read": "read agent permissions and trading governance",
    "governance:manage": "publish agent policies, grant capabilities, release agent kills",
    "governance:kill": "engage an agent kill switch (global or per agent)",
    "recovery:read": "read recovery actions and runs",
    "recovery:run": "run an allowlisted recovery action",
    "backup:run": "create, verify and test-restore backups",
}

_READ = {
    "system:read",
    "research:read",
    "agents:read",
    "memory:read",
    "web:read",
    "engineering:read",
    "workflow:read",
    "trading:read",
    "governance:read",
}

ROLES: dict[str, frozenset[str]] = {
    "observer": frozenset(_READ),
    "researcher": frozenset(
        _READ
        | {
            "research:write",
            "data:acquire",
            "ai:invoke",
            "agents:run",
            "memory:write",
            "web:fetch",
            "workflow:run",
            "trading:strategy",
            "trading:simulate",
        }
    ),
    "operator": frozenset(
        _READ
        | {
            "workflow:run",
            "workflow:approve",
            "trading:paper",
            "trading:simulate",
            "trading:kill",
            "governance:kill",
            "security:read",
            "incidents:read",
            "incidents:manage",
            "recovery:read",
        }
    ),
    "administrator": frozenset(
        _READ
        | {
            "research:write",
            "data:acquire",
            "ai:invoke",
            "agents:run",
            "agents:approve",
            "agents:configure",
            "memory:write",
            "web:fetch",
            "engineering:run",
            "engineering:approve",
            "workflow:define",
            "workflow:run",
            "workflow:approve",
            "trading:strategy",
            "trading:simulate",
            "trading:paper",
            "trading:kill",
            "trading:mt5_admin",
            "governance:kill",
            "security:read",
            "identity:manage",
            "audit:read",
            "incidents:read",
            "incidents:manage",
            "recovery:read",
            "recovery:run",
            "backup:run",
        }
    ),
    # Every ordinary permission. The invariants below still apply.
    "owner": frozenset(PERMISSIONS),
}
ROLE_RANK = {"observer": 0, "researcher": 1, "operator": 1, "administrator": 2, "owner": 3}
HUMAN_ROLES = tuple(ROLES)
# Service tokens may carry a subset of these, never the security-changing ones.
SERVICE_FORBIDDEN = frozenset(
    {
        "security:admin",
        "identity:manage",
        "governance:manage",
        "trading:risk",
        "trading:kill_release",
        "engineering:approve",
    }
)

# Actions that do not exist as a permission and that no role, token, agent or
# configuration can be given. They are checked by name wherever someone tries.
INVARIANTS = (
    "live_trading",
    "order_execution",
    "broker_settings",
    "disable_audit",
    "self_grant",
    "modify_security_policy_by_agent",
    "bypass_kill_switch",
)


@dataclass(frozen=True)
class Principal:
    id: str  # "user:<id>", "service:<id>", "insecure-dev", "bridge:<terminal>", ...
    kind: str  # user | service | worker | agent | bridge | insecure_dev | anonymous
    role: str | None
    permissions: frozenset[str]
    name: str = ""
    session_id: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def authenticated(self) -> bool:
        return self.kind != "anonymous"

    def can(self, permission: str) -> bool:
        if permission in INVARIANTS:
            return False
        return permission in self.permissions


ANONYMOUS = Principal("anonymous", "anonymous", None, frozenset())


def role_permissions(role: str) -> frozenset[str]:
    if role not in ROLES:
        raise ValueError(f"unknown role {role!r}")
    return ROLES[role]


class Denied(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def authorize(
    principal: Principal, permission: str, resource: dict[str, Any] | None = None
) -> None:
    """Raise ``Denied`` unless ``principal`` may do ``permission`` on ``resource``."""
    if permission in INVARIANTS:
        raise Denied("invariant", f"{permission} is prohibited for every identity in this build")
    if permission not in PERMISSIONS:
        raise Denied("unknown_permission", f"{permission} is not a permission")
    if not principal.can(permission):
        raise Denied("forbidden", f"{principal.kind} lacks {permission}")
    res = resource or {}
    # Attribute rules: they only narrow.
    if permission == "identity:manage":
        target_role = res.get("target_role")
        if target_role is not None and principal.role != "owner":
            if target_role == "owner" or ROLE_RANK.get(target_role, 9) >= ROLE_RANK.get(
                principal.role or "", -1
            ):
                raise Denied("forbidden", "only an owner may assign or manage this role")
        if (
            res.get("target_id")
            and res.get("target_id") == principal.id
            and res.get("self_escalation")
        ):
            raise Denied("self_grant", "an identity cannot change its own role")
    if (
        res.get("owner_id")
        and principal.kind == "user"
        and principal.role
        not in (
            "owner",
            "administrator",
        )
    ):
        if res["owner_id"] != principal.id:
            raise Denied("forbidden", "the resource belongs to another identity")
