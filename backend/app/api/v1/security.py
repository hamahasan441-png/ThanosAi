"""Phase 14 APIs: identity, security, audit, incidents, governance, recovery.

Route permissions are enforced by the route policy table before a handler
runs (``app/security/route_policy.py``). Handlers add the attribute checks
that need the resource (role rank, ownership, self-grant).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.core.governance import GovernanceDenied
from app.core.errors import AppError
from app.security.backup import BackupError
from app.security.identity import IdentityError
from app.security.provider_guard import BREAKERS
from app.security.rbac import PERMISSIONS, ROLES, Denied, Principal, authorize
from app.security.recovery import RecoveryRefused
from app.security.runtime import SecurityRuntime
from research.trading.mt5 import BridgeRefused

identity_router = APIRouter(prefix="/identity")
security_router = APIRouter(prefix="/security")
audit_router = APIRouter(prefix="/audit")
incidents_router = APIRouter(prefix="/incidents")
governance_router = APIRouter(prefix="/governance")
recovery_router = APIRouter(prefix="/recovery")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _sec(request: Request) -> SecurityRuntime:
    rt: SecurityRuntime | None = getattr(request.app.state, "security", None)
    if rt is None or not rt.configured:
        raise AppError(
            "security_not_configured",
            "the security store is not configured (THANOS_SECURITY_URL or THANOS_DATABASE_URL)",
            503,
        )
    return rt


def _who(request: Request) -> Principal:
    p = getattr(request.state, "principal", None)
    if p is None or not p.authenticated:
        raise AppError("unauthenticated", "authentication required", 401)
    return p


def _rid(request: Request) -> str:
    return str(getattr(request.state, "request_id", ""))


@contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except IdentityError as exc:
        raise AppError(exc.code, exc.message, exc.status) from None
    except Denied as exc:
        raise AppError(exc.code, str(exc), 403) from None
    except GovernanceDenied as exc:
        raise AppError(exc.code, exc.message, 403) from None
    except RecoveryRefused as exc:
        status = {"rate_bounded": 429, "unknown_action": 404}.get(exc.code, 409)
        raise AppError(exc.code, str(exc), status) from None
    except BackupError as exc:
        status = {"not_configured": 503, "not_found": 404}.get(exc.code, 409)
        raise AppError(exc.code, str(exc), status) from None
    except BridgeRefused as exc:
        raise AppError(
            exc.code, str(exc), 503 if exc.code == "bridge_not_configured" else 422
        ) from None
    except KeyError as exc:
        raise AppError("not_found", f"not found: {str(exc)[:80]}", 404) from None
    except ValueError as exc:
        raise AppError("invalid", str(exc)[:500], 422) from None


# ================================================================== identity
class LoginIn(_In):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    totp: str | None = Field(default=None, max_length=10)
    recovery_code: str | None = Field(default=None, max_length=32)
    device: str = Field(default="", max_length=120)
    client: str = Field(default="", max_length=64)


@identity_router.post("/login")
def login(body: LoginIn, request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.identity is not None
    try:
        out = rt.identity.login(
            body.username,
            body.password,
            totp=body.totp,
            recovery_code=body.recovery_code,
            device=body.device,
            client=body.client,
        )
    except IdentityError as exc:
        subject = body.username.strip().lower()[:64]
        rt.record(
            "account_locked" if exc.code == "locked" else "auth_failure",
            subject=subject,
            actor=subject,
            request_id=_rid(request),
            detail={"code": exc.code},
        )
        rt.audit(
            actor=subject,
            actor_type="user",
            action="identity.login",
            resource=f"user:{subject}",
            decision="deny",
            reason=exc.code,
            request_id=_rid(request),
        )
        raise AppError(exc.code, exc.message, exc.status) from None
    rt.audit(
        actor=f"user:{out['user']['id']}",
        actor_type="user",
        action="identity.login",
        resource=f"session:{out['session_id']}",
        decision="allow",
        request_id=_rid(request),
        detail={"device": body.device, "client": body.client, "mfa": out["user"]["mfa_enabled"]},
    )
    return out


@identity_router.post("/logout")
def logout(request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        rt.identity.logout(who)
    return {"logged_out": True}


@identity_router.get("/me")
def me(request: Request) -> dict[str, Any]:
    who = _who(request)
    out: dict[str, Any] = {
        "id": who.id,
        "kind": who.kind,
        "name": who.name,
        "role": who.role,
        "permissions": sorted(who.permissions),
        "session_id": who.session_id,
        "mfa": bool(who.attributes.get("mfa")),
    }
    rt = getattr(request.app.state, "security", None)
    if who.kind == "user" and rt is not None and rt.identity is not None:
        uid = who.id.split(":", 1)[1]
        with _guard():
            out["user"] = rt.identity.get_user(uid)
            out["recovery_codes_left"] = rt.identity.recovery_codes_left(uid)
    return out


class PasswordIn(_In):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


@identity_router.post("/password")
def change_password(body: PasswordIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        rt.identity.change_password(who, body.current_password, body.new_password)
    return {"changed": True, "other_sessions_revoked": True}


@identity_router.post("/mfa/enroll")
def mfa_enroll(request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        return rt.identity.mfa_begin(who)


class CodeIn(_In):
    code: str = Field(min_length=6, max_length=10)


@identity_router.post("/mfa/confirm")
def mfa_confirm(body: CodeIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        return rt.identity.mfa_confirm(who, body.code)


class PasswordOnlyIn(_In):
    password: str = Field(min_length=1, max_length=256)


@identity_router.post("/mfa/disable")
def mfa_disable(body: PasswordOnlyIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        return rt.identity.mfa_disable(who, body.password)


@identity_router.get("/sessions")
def sessions(request: Request, all_users: bool = Query(default=False)) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        if all_users:
            authorize(who, "identity:manage")
            return {"sessions": rt.identity.list_sessions()}
        if who.kind != "user":
            return {"sessions": []}
        return {"sessions": rt.identity.list_sessions(who.id.split(":", 1)[1])}


class ReasonIn(_In):
    reason: str = Field(default="revoked", min_length=1, max_length=200)


@identity_router.post("/sessions/{session_id}/revoke")
def revoke_session(session_id: str, body: ReasonIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        return rt.identity.revoke_session(who, session_id[:32], body.reason)


@identity_router.get("/roles")
def roles(request: Request) -> dict[str, Any]:
    return {
        "roles": {r: sorted(p) for r, p in ROLES.items()},
        "permissions": PERMISSIONS,
        "note": "no role can enable live trading, place orders, disable audit or grant itself",
    }


@identity_router.get("/users")
def users(request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.identity is not None
    return {"users": rt.identity.list_users()}


class UserIn(_In):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    role: Literal["observer", "researcher", "operator", "administrator", "owner"]
    display_name: str = Field(default="", max_length=120)


@identity_router.post("/users", status_code=201)
def create_user(body: UserIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        return rt.identity.create_user(
            who, body.username, body.password, body.role, body.display_name
        )


@identity_router.get("/users/{user_id}")
def get_user(user_id: str, request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.identity is not None
    with _guard():
        out = rt.identity.get_user(user_id[:32])
        out["sessions"] = rt.identity.list_sessions(out["id"])
        return out


class RoleIn(_In):
    role: Literal["observer", "researcher", "operator", "administrator", "owner"]


@identity_router.post("/users/{user_id}/role")
def set_role(user_id: str, body: RoleIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    try:
        with _guard():
            return rt.identity.set_role(who, user_id[:32], body.role)
    except AppError as exc:
        if exc.code in ("forbidden", "self_grant"):
            rt.record(
                "privilege_escalation",
                subject=who.id,
                actor=who.id,
                request_id=_rid(request),
                detail={"target": user_id[:32], "role": body.role, "code": exc.code},
            )
        raise


class StatusIn(_In):
    status: Literal["active", "disabled"]


@identity_router.post("/users/{user_id}/status")
def set_status(user_id: str, body: StatusIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        return rt.identity.set_status(who, user_id[:32], body.status)


@identity_router.get("/service-tokens")
def service_tokens(request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.identity is not None
    return {"tokens": rt.identity.list_service_tokens()}


class ServiceTokenIn(_In):
    name: str = Field(min_length=1, max_length=80)
    permissions: list[str] = Field(min_length=1, max_length=40)
    ttl_s: int = Field(ge=60, le=90 * 86400)


@identity_router.post("/service-tokens", status_code=201)
def issue_service_token(body: ServiceTokenIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        return rt.identity.issue_service_token(who, body.name, body.permissions, body.ttl_s)


@identity_router.post("/service-tokens/{token_id}/revoke")
def revoke_service_token(token_id: str, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.identity is not None
    with _guard():
        rt.identity.revoke_service_token(who, token_id[:32])
    return {"revoked": token_id[:32]}


# ================================================================== security
@security_router.get("/overview")
def overview(request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.identity is not None and rt.monitor is not None and rt.store is not None
    audit = rt.store.verify_audit()
    users = rt.identity.list_users()
    return {
        "auth_mode": rt.settings.auth_mode,
        "environment": rt.settings.app_env,
        "live_trading": "hard_disabled",
        "encryption_keys": "configured" if rt.box else "not_configured",
        "users": len(users),
        "users_mfa": sum(1 for u in users if u["mfa_enabled"]),
        "active_sessions": len(rt.identity.list_sessions()),
        "audit": {k: audit[k] for k in ("intact", "records", "head", "verified_at")},
        "incidents": rt.monitor.summary(),
        "agent_kill": rt.agents.kill_state() if rt.agents else None,
        "providers": BREAKERS.views(),
        "cors_origins": [o for o in rt.settings.cors_origins.split(",") if o.strip()],
        "max_request_bytes": rt.settings.max_request_bytes,
    }


@security_router.get("/routes")
def routes(request: Request) -> dict[str, Any]:
    from app.security.route_policy import matrix

    return {"routes": matrix()}


@security_router.get("/config")
def config(request: Request) -> dict[str, Any]:
    return _sec(request).config_integrity()


@security_router.post("/config/snapshot", status_code=201)
def snapshot_config(request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    return rt.snapshot_config(who.id)


@security_router.get("/providers")
def providers(request: Request) -> dict[str, Any]:
    from app.services.ai_gateway import provider_status

    rows = []
    for p in provider_status(request.app.state.settings):
        rows.append({k: v for k, v in p.items() if "key" not in k.lower() or isinstance(v, bool)})
    return {
        "providers": rows,
        "circuit_breakers": BREAKERS.views(),
        "outbound_redaction": "on",
        "tool_proposals": (
            "validated against agent allowlist and argument schema; never executed by a provider"
        ),
    }


@security_router.get("/workers")
def workers(request: Request) -> dict[str, Any]:
    wf = getattr(request.app.state, "workflows", None)
    if wf is None:
        return {"status": "not_configured", "workers": []}
    st = wf.engine.system_status()
    return {"status": "ok", **st}


@security_router.post("/keys/rewrap")
def rewrap(request: Request) -> dict[str, Any]:
    rt = _sec(request)
    if rt.box is None:
        raise AppError("not_configured", "THANOS_SECRET_KEYS is not set", 503)
    assert rt.identity is not None and rt.mt5_keys is not None
    with _guard():
        return {
            "active_key": rt.box.active,
            "mfa_secrets_rewrapped": rt.identity.rewrap_secrets(),
            "bridge_keys_rewrapped": rt.mt5_keys.rewrap(),
        }


@security_router.get("/events")
def events(
    request: Request,
    kind: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.monitor is not None
    return {"events": rt.monitor.events(limit, kind)}


@security_router.get("/mt5/keys")
def mt5_keys(request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.mt5_keys is not None
    return {
        "configured": rt.mt5_keys.configured,
        "window_s": rt.mt5_keys.window_s,
        "keys": rt.mt5_keys.list(),
    }


class Mt5KeyIn(_In):
    terminal_id: str = Field(min_length=1, max_length=64)
    ttl_s: int | None = Field(default=None, ge=3600, le=366 * 86400)
    rotate: bool = False


@security_router.post("/mt5/keys", status_code=201)
def issue_mt5_key(body: Mt5KeyIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.mt5_keys is not None
    with _guard():
        if body.rotate:
            return rt.mt5_keys.rotate(who.id, body.terminal_id)
        return rt.mt5_keys.issue(who.id, body.terminal_id, body.ttl_s)


@security_router.post("/mt5/keys/{kid}/revoke")
def revoke_mt5_key(kid: str, body: ReasonIn, request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.mt5_keys is not None
    with _guard():
        return rt.mt5_keys.revoke(kid[:32], body.reason)


# ================================================================== audit
@audit_router.get("")
def audit_list(
    request: Request,
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
    action: str | None = Query(default=None, max_length=120),
    actor: str | None = Query(default=None, max_length=120),
) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.store is not None
    return {"records": rt.store.audit_rows(after=after, limit=limit, action=action, actor=actor)}


@audit_router.get("/verify")
def audit_verify(request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.store is not None
    res = rt.store.verify_audit()
    if not res["intact"]:
        rt.record("audit_integrity", subject="sec_audit", detail={"problems": res["problems"][:10]})
    return res | {
        "trust": "hash chain detects edits, deletions inside the chain and reordering; "
        "it does not stop a database owner from rewriting the tail. "
        "See docs/PHASE14_SECURITY_ARCHITECTURE.md."
    }


# ================================================================== incidents
@incidents_router.get("")
def incident_list(
    request: Request, status: str | None = Query(default=None, max_length=16)
) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.monitor is not None
    return {"incidents": rt.monitor.incidents(status)}


@incidents_router.get("/summary")
def incident_summary(request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.monitor is not None
    return rt.monitor.summary()


@incidents_router.get("/{incident_id}")
def incident_get(incident_id: str, request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.monitor is not None
    with _guard():
        return rt.monitor.incident(incident_id[:32])


class NoteIn(_In):
    note: str = Field(default="", max_length=4000)


@incidents_router.post("/{incident_id}/{action}")
def incident_action(
    incident_id: str,
    action: Literal["acknowledge", "escalate", "resolve"],
    body: NoteIn,
    request: Request,
) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.monitor is not None
    with _guard():
        return rt.monitor.transition(incident_id[:32], action, who.id, body.note)


# ================================================================== governance
@governance_router.get("/agents")
def agent_list(request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.agents is not None
    return {"agents": rt.agents.list(), "kill": rt.agents.kill_state()}


@governance_router.get("/agents/{agent_id}")
def agent_get(agent_id: str, request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.agents is not None
    pol, version = rt.agents.effective(agent_id[:120])
    if pol is None:
        raise AppError("not_found", "no such agent", 404)
    return {
        "policy": pol.as_dict(),
        "version": version,
        "declared": rt.agents.declared(agent_id).as_dict(),  # type: ignore[union-attr]
        "grants": rt.agents.grants(agent_id[:120]),
    }


class PolicyIn(_In):
    operations: list[str] | None = Field(default=None, max_length=50)
    tools: list[str] | None = Field(default=None, max_length=50)
    calls_per_day: int | None = Field(default=None, ge=0)
    seconds_per_day: float | None = Field(default=None, ge=0)
    timeout_s: float | None = Field(default=None, ge=0)
    max_retries: int | None = Field(default=None, ge=0)
    reason: str = Field(min_length=5, max_length=2000)


@governance_router.put("/agents/{agent_id}")
def agent_publish(agent_id: str, body: PolicyIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.agents is not None
    if who.kind not in ("user", "insecure_dev"):
        raise AppError("self_grant", "only a human user can change an agent policy", 403)
    data = body.model_dump(exclude_none=True)
    reason = data.pop("reason")
    with _guard():
        return rt.agents.publish(agent_id[:120], data, who.id, reason)


class GrantIn(_In):
    capability: str = Field(min_length=1, max_length=120)
    ttl_s: int = Field(ge=60, le=30 * 86400)
    reason: str = Field(min_length=5, max_length=2000)


@governance_router.post("/agents/{agent_id}/grants", status_code=201)
def agent_grant(agent_id: str, body: GrantIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.agents is not None
    kind = "user" if who.kind == "insecure_dev" else who.kind
    try:
        with _guard():
            return rt.agents.grant(
                agent_id[:120], body.capability, body.ttl_s, who.id, kind, body.reason
            )
    except AppError as exc:
        if exc.code in ("prohibited", "self_grant"):
            rt.record(
                "privilege_escalation",
                subject=agent_id[:120],
                actor=who.id,
                request_id=_rid(request),
                detail={"capability": body.capability, "code": exc.code},
            )
        raise


@governance_router.post("/grants/{grant_id}/revoke")
def grant_revoke(grant_id: str, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.agents is not None
    with _guard():
        return rt.agents.revoke_grant(grant_id[:32], who.id)


class KillIn(_In):
    scope: Literal["global", "agent"]
    target: str = Field(default="*", max_length=120)
    engaged: bool
    reason: str = Field(min_length=5, max_length=2000)


@governance_router.post("/kill")
def agent_kill(body: KillIn, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.agents is not None
    if not body.engaged:
        # Engaging is an operator action; releasing needs governance:manage.
        with _guard():
            authorize(who, "governance:manage")
    with _guard():
        out = rt.agents.set_kill(body.scope, body.target, body.engaged, who.id, body.reason)
    rt.record(
        "kill_switch_change",
        subject=f"agents:{body.scope}:{body.target}",
        actor=who.id,
        request_id=_rid(request),
        detail={"engaged": body.engaged},
        severity="medium" if not body.engaged else "low",
    )
    return out


@governance_router.get("/usage")
def agent_usage(
    request: Request, day: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.agents is not None
    return {"usage": rt.agents.usage(day)}


@governance_router.get("/trading")
def trading_governance(request: Request) -> dict[str, Any]:
    tr = getattr(request.app.state, "trading", None)
    if tr is None or tr.governance is None:
        return {"status": "not_configured", "live_trading": "hard_disabled", "order_path": "none"}
    return {"status": "ok", **tr.governance.status()}


class TradingCheckIn(_In):
    package_version: str = Field(min_length=8, max_length=64)
    risk_profile: str = Field(min_length=3, max_length=80)
    instrument: str | None = Field(default=None, max_length=32)
    mode: Literal["paper", "live"] = "paper"


@governance_router.post("/trading/check")
def trading_check(body: TradingCheckIn, request: Request) -> dict[str, Any]:
    """Evaluate without acting. ``mode=live`` is accepted only to show the refusal."""
    tr = getattr(request.app.state, "trading", None)
    if tr is None or tr.governance is None:
        raise AppError("not_configured", "trading is not configured", 503)
    who = _who(request)
    d = tr.governance.evaluate(
        "check",
        package_version_id=body.package_version,
        risk_profile=body.risk_profile,
        instrument=body.instrument,
        feed=None,
        actor=who.id,
        mode=body.mode,
    )
    if body.mode != "paper":
        rt = getattr(request.app.state, "security", None)
        if rt is not None:
            rt.record(
                "live_trading_attempt", subject=who.id, actor=who.id, request_id=_rid(request)
            )
    return d.as_dict()


# ================================================================== recovery
@recovery_router.get("/actions")
def recovery_actions(request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.recovery is not None
    return {"actions": rt.recovery.list()}


@recovery_router.get("/runs")
def recovery_runs(
    request: Request, action: str | None = Query(default=None, max_length=64)
) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.recovery is not None
    return {"runs": rt.recovery.runs(action=action)}


@recovery_router.post("/actions/{action_id}/run")
def recovery_run(action_id: str, request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.recovery is not None
    a = rt.recovery.actions.get(action_id[:64])
    if a is not None:
        with _guard():
            authorize(who, a.permission)
    with _guard():
        return rt.recovery.run(action_id[:64], who.id)


@recovery_router.get("/health")
def recovery_health(request: Request) -> dict[str, Any]:
    from app.security.recovery import stuck_report

    wf = getattr(request.app.state, "workflows", None)
    out: dict[str, Any] = {"circuit_breakers": BREAKERS.views()}
    if wf is None:
        out["workflows"] = "not_configured"
    else:
        out["workflows"] = "ok"
        out["dead_letters"] = len(wf.engine.dead_letters(500))
        out |= stuck_report(wf.engine)
    return out


@recovery_router.get("/backups")
def backups(request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.backups is not None
    return rt.backups.status()


@recovery_router.post("/backups", status_code=201)
def backup_create(request: Request) -> dict[str, Any]:
    rt, who = _sec(request), _who(request)
    assert rt.backups is not None
    with _guard():
        out = rt.backups.create(who.id)
    if out["status"] != "verified":
        rt.record("backup_failed", subject=out["id"], actor=who.id, detail=out)
    return out


@recovery_router.post("/backups/{backup_id}/verify")
def backup_verify(backup_id: str, request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.backups is not None
    with _guard():
        return rt.backups.verify(backup_id[:32])


@recovery_router.post("/backups/{backup_id}/restore-test")
def backup_restore_test(backup_id: str, request: Request) -> dict[str, Any]:
    rt = _sec(request)
    assert rt.backups is not None
    with _guard():
        out = rt.backups.restore_test(backup_id[:32])
    if out["status"] != "restore_tested":
        rt.record("backup_failed", subject=backup_id[:32], detail=out)
    return out


ROUTERS = (
    identity_router,
    security_router,
    audit_router,
    incidents_router,
    governance_router,
    recovery_router,
)
