"""Identity: users, sessions, MFA, recovery codes and service tokens.

Session and service tokens are random 256-bit values shown to the client once.
Only their SHA-256 is stored, so a database read does not yield a usable token.
Passwords are scrypt hashes. TOTP secrets are encrypted with the SecretBox and
a used TOTP step is refused a second time.
"""

from __future__ import annotations

import json
import secrets
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy import select

from app.security import crypto
from app.security.rbac import (
    HUMAN_ROLES,
    PERMISSIONS,
    ROLE_RANK,
    SERVICE_FORBIDDEN,
    Denied,
    Principal,
    authorize,
    role_permissions,
)
from app.security.store import (
    SecRecoveryCode,
    SecServiceToken,
    SecSession,
    SecurityStore,
    SecUser,
)

SESSION_PREFIX = "thn_ses_"
SERVICE_PREFIX = "thn_svc_"
USERNAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789._-")
RECOVERY_CODES = 10


class IdentityError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _user_dict(u: SecUser) -> dict[str, Any]:
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name,
        "role": u.role,
        "status": u.status,
        "mfa_enabled": u.mfa_enabled,
        "locked": bool(u.locked_until and u.locked_until > time.time()),
        "failed_logins": u.failed_logins,
        "created_by": u.created_by,
        "created_at": u.created_at,
        "updated_at": u.updated_at,
    }


def _session_dict(s: SecSession, now: float) -> dict[str, Any]:
    state = "revoked" if s.revoked_at else ("expired" if s.expires_at <= now else "active")
    return {
        "id": s.id,
        "user_id": s.user_id,
        "device": s.device,
        "client": s.client,
        "mfa": s.mfa,
        "created_at": s.created_at,
        "last_seen_at": s.last_seen_at,
        "expires_at": s.expires_at,
        "revoked_at": s.revoked_at,
        "revoked_reason": s.revoked_reason,
        "state": state,
    }


class IdentityService:
    def __init__(
        self,
        store: SecurityStore,
        box: crypto.SecretBox | None,
        *,
        session_ttl_s: float = 8 * 3600,
        idle_timeout_s: float = 30 * 60,
        max_failed: int = 5,
        lockout_s: float = 15 * 60,
        service_max_ttl_s: float = 90 * 86400,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.box = box
        self.session_ttl_s = session_ttl_s
        self.idle_timeout_s = idle_timeout_s
        self.max_failed = max_failed
        self.lockout_s = lockout_s
        self.service_max_ttl_s = service_max_ttl_s
        self.clock = clock

    # ------------------------------------------------------------ users
    @staticmethod
    def _check_username(username: str) -> str:
        name = username.strip().lower()
        if not 3 <= len(name) <= 64 or not set(name) <= USERNAME_CHARS:
            raise IdentityError(
                "invalid_username", "username must be 3-64 of a-z, 0-9, dot, dash, underscore"
            )
        return name

    def user_count(self) -> int:
        return self.store.count(SecUser)

    def bootstrap_owner(self, username: str, password: str) -> dict[str, Any]:
        """Create the first owner. Refused once any user exists."""
        if self.user_count():
            raise IdentityError("already_bootstrapped", "users already exist", 409)
        return self._create(username, password, "owner", "bootstrap", "")

    def bootstrap_local_owner(self) -> dict[str, Any]:
        """Create the sole owner of an embedded (single-user) install with a
        random, unusable password that is never stored or returned. Refused
        once any user exists, exactly like ``bootstrap_owner``. The embedded app
        then signs in through ``issue_local_session``; no password is ever typed
        and no HTTP route can do this."""
        if self.user_count():
            raise IdentityError("already_bootstrapped", "users already exist", 409)
        password = secrets.token_urlsafe(48)
        return self._create("owner", password, "owner", "local_bootstrap", "THANOS owner")

    def issue_local_session(self, *, device: str = "", client: str = "") -> dict[str, Any]:
        """Mint a session for the embedded owner without a password. Only for a
        single-owner embedded install: refused unless there is exactly one active
        owner, and refused if that owner has MFA (then a password sign-in is
        required). It never bypasses MFA, and there is no HTTP route that reaches
        it: the embedded runtime calls it in process."""
        now = self.clock()
        with self.store.tx() as s:
            owners = s.scalars(
                select(SecUser).where(SecUser.role == "owner", SecUser.status == "active")
            ).all()
            if len(owners) != 1:
                raise IdentityError(
                    "not_single_owner", "a local session needs exactly one active owner", 409
                )
            u = owners[0]
            if u.mfa_enabled:
                raise IdentityError(
                    "mfa_enabled", "this owner has MFA; sign in with the password", 409
                )
            return self._new_session(s, u, now, mfa=False, device=device, client=client)

    def create_user(
        self, actor: Principal, username: str, password: str, role: str, display_name: str = ""
    ) -> dict[str, Any]:
        if role not in HUMAN_ROLES:
            raise IdentityError("invalid_role", f"role must be one of {', '.join(HUMAN_ROLES)}")
        authorize(actor, "identity:manage", {"target_role": role})
        return self._create(username, password, role, actor.id, display_name)

    def _create(
        self, username: str, password: str, role: str, created_by: str, display_name: str
    ) -> dict[str, Any]:
        name = self._check_username(username)
        try:
            pw_hash = crypto.hash_password(password)
        except crypto.CryptoError as exc:
            raise IdentityError("weak_password", str(exc)) from exc
        now = self.clock()
        with self.store.tx() as s:
            if s.scalars(select(SecUser).where(SecUser.username == name)).first():
                raise IdentityError("username_taken", "that username exists", 409)
            u = SecUser(
                username=name,
                display_name=display_name[:120],
                role=role,
                password_hash=pw_hash,
                created_by=created_by,
                created_at=now,
                updated_at=now,
            )
            s.add(u)
            s.flush()
            return _user_dict(u)

    def list_users(self) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            return [_user_dict(u) for u in s.scalars(select(SecUser).order_by(SecUser.created_at))]

    def get_user(self, user_id: str) -> dict[str, Any]:
        with self.store.tx() as s:
            u = s.get(SecUser, user_id)
            if u is None:
                raise IdentityError("not_found", "no such user", 404)
            return _user_dict(u)

    def set_role(self, actor: Principal, user_id: str, role: str) -> dict[str, Any]:
        if role not in HUMAN_ROLES:
            raise IdentityError("invalid_role", "unknown role")
        with self.store.tx() as s:
            u = s.get(SecUser, user_id)
            if u is None:
                raise IdentityError("not_found", "no such user", 404)
            authorize(
                actor,
                "identity:manage",
                {"target_role": u.role, "target_id": f"user:{u.id}", "self_escalation": True},
            )
            authorize(actor, "identity:manage", {"target_role": role})
            if u.role == "owner" and role != "owner":
                owners = s.scalars(
                    select(SecUser).where(SecUser.role == "owner", SecUser.status == "active")
                ).all()
                if len(owners) <= 1:
                    raise IdentityError(
                        "last_owner", "the last active owner cannot be demoted", 409
                    )
            u.role = role
            u.updated_at = self.clock()
            out = _user_dict(u)
        # A role change takes effect at once: existing sessions carry the old grant.
        self.revoke_user_sessions(user_id, "role changed")
        return out

    def set_status(self, actor: Principal, user_id: str, status: str) -> dict[str, Any]:
        if status not in ("active", "disabled"):
            raise IdentityError("invalid_status", "status must be active or disabled")
        with self.store.tx() as s:
            u = s.get(SecUser, user_id)
            if u is None:
                raise IdentityError("not_found", "no such user", 404)
            if f"user:{u.id}" == actor.id:
                raise IdentityError("self_change", "an identity cannot change its own status", 409)
            authorize(actor, "identity:manage", {"target_role": u.role})
            if u.role == "owner" and status == "disabled":
                owners = s.scalars(
                    select(SecUser).where(SecUser.role == "owner", SecUser.status == "active")
                ).all()
                if len(owners) <= 1:
                    raise IdentityError(
                        "last_owner", "the last active owner cannot be disabled", 409
                    )
            u.status = status
            if status == "active":
                u.failed_logins = 0
                u.locked_until = None
            u.updated_at = self.clock()
            out = _user_dict(u)
        if status == "disabled":
            self.revoke_user_sessions(user_id, "account disabled")
        return out

    def change_password(self, principal: Principal, old: str, new: str) -> None:
        uid = self._user_id(principal)
        with self.store.tx() as s:
            u = s.get(SecUser, uid)
            if u is None or not crypto.verify_password(old, u.password_hash):
                raise IdentityError("invalid_credentials", "current password is wrong", 401)
            try:
                u.password_hash = crypto.hash_password(new)
            except crypto.CryptoError as exc:
                raise IdentityError("weak_password", str(exc)) from exc
            u.updated_at = self.clock()
        self.revoke_user_sessions(uid, "password changed", keep=principal.session_id)

    @staticmethod
    def _user_id(principal: Principal) -> str:
        if principal.kind != "user" or not principal.id.startswith("user:"):
            raise IdentityError("not_a_user", "this operation needs a user session", 403)
        return principal.id.split(":", 1)[1]

    def _new_session(
        self, s: Any, u: SecUser, now: float, *, mfa: bool, device: str, client: str
    ) -> dict[str, Any]:
        """Create a session row for an already-authorised user inside the open
        transaction ``s`` and return its one-time token bundle. The caller has
        decided the user may sign in and owns the transaction."""
        raw = SESSION_PREFIX + crypto.token(32)
        sess = SecSession(
            user_id=u.id,
            token_hash=crypto.sha256_hex(raw),
            device=device[:120],
            client=client[:64],
            mfa=mfa,
            created_at=now,
            last_seen_at=now,
            expires_at=now + self.session_ttl_s,
        )
        s.add(sess)
        s.flush()
        return {
            "token": raw,
            "token_type": "bearer",
            "session_id": sess.id,
            "expires_at": sess.expires_at,
            "idle_timeout_s": self.idle_timeout_s,
            "user": _user_dict(u),
        }

    # ------------------------------------------------------------ login
    def login(
        self,
        username: str,
        password: str,
        *,
        totp: str | None = None,
        recovery_code: str | None = None,
        device: str = "",
        client: str = "",
    ) -> dict[str, Any]:
        """Return a new session token, or raise. Every failure looks the same
        to the caller except a lockout and a missing second factor."""
        now = self.clock()
        name = username.strip().lower()[:64]
        # Failure counters must be committed, so errors are raised after the
        # transaction rather than inside it (which would roll them back).
        error: IdentityError | None = None
        result: dict[str, Any] | None = None
        with self.store.tx() as s:
            u = s.scalars(select(SecUser).where(SecUser.username == name)).first()
            if u is None or u.status != "active":
                crypto.dummy_verify(password)
                error = IdentityError("invalid_credentials", "username or password is wrong", 401)
            elif u.locked_until and u.locked_until > now:
                error = IdentityError("locked", "too many failed attempts; try later", 429)
            elif not crypto.verify_password(password, u.password_hash):
                error = IdentityError("invalid_credentials", "username or password is wrong", 401)
                self._fail(u, now)
            else:
                mfa_ok = False
                if u.mfa_enabled:
                    if totp:
                        step = self._check_totp(u, totp, now)
                        if step is None:
                            error = IdentityError("invalid_mfa", "second factor is wrong", 401)
                        else:
                            u.mfa_last_step = step
                            mfa_ok = True
                    elif recovery_code:
                        if self._use_recovery(s, u.id, recovery_code, now):
                            mfa_ok = True
                        else:
                            error = IdentityError("invalid_mfa", "second factor is wrong", 401)
                    else:
                        error = IdentityError(
                            "mfa_required", "a TOTP code or recovery code is required", 401
                        )
                    if error is not None and error.code == "invalid_mfa":
                        self._fail(u, now)
                if error is None:
                    u.failed_logins = 0
                    u.locked_until = None
                    result = self._new_session(
                        s, u, now, mfa=mfa_ok, device=device, client=client
                    )
        if error is not None:
            raise error
        assert result is not None
        return result

    def _fail(self, u: SecUser, now: float) -> None:
        u.failed_logins += 1
        if u.failed_logins >= self.max_failed:
            u.locked_until = now + self.lockout_s
            u.failed_logins = 0

    def _check_totp(self, u: SecUser, code: str, now: float) -> int | None:
        if not u.mfa_secret_enc or self.box is None:
            return None
        secret = self.box.decrypt(u.mfa_secret_enc, aad=u.id.encode()).decode()
        step = crypto.totp_verify(secret, code, now)
        if step is None or step <= u.mfa_last_step:
            return None  # wrong, or a code that was already used
        return step

    def _use_recovery(self, s: Any, user_id: str, code: str, now: float) -> bool:
        h = crypto.sha256_hex(code.strip().replace("-", "").lower())
        rows = s.scalars(
            select(SecRecoveryCode).where(
                SecRecoveryCode.user_id == user_id, SecRecoveryCode.used_at.is_(None)
            )
        ).all()
        for r in rows:
            if crypto.equal(r.code_hash, h):
                r.used_at = now
                return True
        return False

    # ------------------------------------------------------------ sessions
    def resolve(self, raw: str) -> Principal | None:
        """Bearer token to principal, or None. Expired, idle, revoked and
        disabled identities all resolve to None."""
        if not raw or len(raw) > 200:
            return None
        now = self.clock()
        h = crypto.sha256_hex(raw)
        if raw.startswith(SESSION_PREFIX):
            with self.store.tx() as s:
                sess = s.scalars(select(SecSession).where(SecSession.token_hash == h)).first()
                if sess is None or sess.revoked_at or sess.expires_at <= now:
                    return None
                if now - sess.last_seen_at > self.idle_timeout_s:
                    sess.revoked_at = now
                    sess.revoked_reason = "idle timeout"
                    return None
                u = s.get(SecUser, sess.user_id)
                if u is None or u.status != "active":
                    return None
                if now - sess.last_seen_at > 30:
                    sess.last_seen_at = now
                return Principal(
                    id=f"user:{u.id}",
                    kind="user",
                    role=u.role,
                    permissions=role_permissions(u.role),
                    name=u.username,
                    session_id=sess.id,
                    attributes={"mfa": sess.mfa},
                )
        if raw.startswith(SERVICE_PREFIX):
            with self.store.tx() as s:
                t = s.scalars(
                    select(SecServiceToken).where(SecServiceToken.token_hash == h)
                ).first()
                if t is None or t.revoked_at or t.expires_at <= now:
                    return None
                if not t.last_used_at or now - t.last_used_at > 30:
                    t.last_used_at = now
                perms = frozenset(json.loads(t.permissions)) - SERVICE_FORBIDDEN
                return Principal(
                    id=f"service:{t.id}",
                    kind="service",
                    role="service",
                    permissions=perms,
                    name=t.name,
                )
        return None

    def logout(self, principal: Principal) -> None:
        if principal.session_id:
            self.revoke_session(principal, principal.session_id, "logout")

    def revoke_session(self, actor: Principal, session_id: str, reason: str) -> dict[str, Any]:
        now = self.clock()
        with self.store.tx() as s:
            sess = s.get(SecSession, session_id)
            if sess is None:
                raise IdentityError("not_found", "no such session", 404)
            own = actor.id == f"user:{sess.user_id}"
            if not own:
                u = s.get(SecUser, sess.user_id)
                authorize(actor, "identity:manage", {"target_role": u.role if u else "owner"})
            if not sess.revoked_at:
                sess.revoked_at = now
                sess.revoked_reason = reason[:200]
            return _session_dict(sess, now)

    def revoke_user_sessions(self, user_id: str, reason: str, keep: str | None = None) -> int:
        now = self.clock()
        n = 0
        with self.store.tx() as s:
            for sess in s.scalars(
                select(SecSession).where(
                    SecSession.user_id == user_id, SecSession.revoked_at.is_(None)
                )
            ):
                if sess.id != keep:
                    sess.revoked_at = now
                    sess.revoked_reason = reason[:200]
                    n += 1
        return n

    def list_sessions(
        self, user_id: str | None = None, active_only: bool = True
    ) -> list[dict[str, Any]]:
        now = self.clock()
        with self.store.tx() as s:
            q = select(SecSession)
            if user_id:
                q = q.where(SecSession.user_id == user_id)
            if active_only:
                q = q.where(SecSession.revoked_at.is_(None), SecSession.expires_at > now)
            rows = s.scalars(q.order_by(SecSession.created_at.desc()).limit(500)).all()
            return [_session_dict(r, now) for r in rows]

    # ------------------------------------------------------------ MFA
    def _need_box(self) -> crypto.SecretBox:
        if self.box is None:
            raise IdentityError(
                "mfa_unavailable", "MFA needs THANOS_SECRET_KEYS to encrypt TOTP secrets", 503
            )
        return self.box

    def mfa_begin(self, principal: Principal) -> dict[str, Any]:
        box = self._need_box()
        uid = self._user_id(principal)
        secret = crypto.totp_secret()
        with self.store.tx() as s:
            u = s.get(SecUser, uid)
            if u is None:
                raise IdentityError("not_found", "no such user", 404)
            if u.mfa_enabled:
                raise IdentityError("mfa_enabled", "MFA is already on; disable it first", 409)
            u.mfa_secret_enc = box.encrypt(secret.encode(), aad=u.id.encode())
            u.mfa_last_step = 0
            u.updated_at = self.clock()
            name = u.username
        return {"secret": secret, "uri": crypto.totp_uri(secret, name)}

    def mfa_confirm(self, principal: Principal, code: str) -> dict[str, Any]:
        self._need_box()
        uid = self._user_id(principal)
        now = self.clock()
        codes = [secrets.token_hex(5) for _ in range(RECOVERY_CODES)]
        with self.store.tx() as s:
            u = s.get(SecUser, uid)
            if u is None or not u.mfa_secret_enc:
                raise IdentityError("mfa_not_started", "start MFA enrolment first", 409)
            if u.mfa_enabled:
                raise IdentityError("mfa_enabled", "MFA is already on", 409)
            step = self._check_totp(u, code, now)
            if step is None:
                raise IdentityError("invalid_mfa", "code is wrong", 401)
            u.mfa_last_step = step
            u.mfa_enabled = True
            u.updated_at = now
            for old in s.scalars(select(SecRecoveryCode).where(SecRecoveryCode.user_id == uid)):
                s.delete(old)
            for c in codes:
                s.add(SecRecoveryCode(user_id=uid, code_hash=crypto.sha256_hex(c), created_at=now))
        return {"mfa_enabled": True, "recovery_codes": codes}

    def mfa_disable(self, principal: Principal, password: str) -> dict[str, Any]:
        uid = self._user_id(principal)
        with self.store.tx() as s:
            u = s.get(SecUser, uid)
            if u is None or not crypto.verify_password(password, u.password_hash):
                raise IdentityError("invalid_credentials", "password is wrong", 401)
            u.mfa_enabled = False
            u.mfa_secret_enc = None
            u.mfa_last_step = 0
            u.updated_at = self.clock()
            for old in s.scalars(select(SecRecoveryCode).where(SecRecoveryCode.user_id == uid)):
                s.delete(old)
        return {"mfa_enabled": False}

    def recovery_codes_left(self, user_id: str) -> int:
        return self.store.count(
            SecRecoveryCode, SecRecoveryCode.user_id == user_id, SecRecoveryCode.used_at.is_(None)
        )

    def rewrap_secrets(self) -> int:
        """Re-encrypt TOTP secrets under the active key after a key rotation."""
        box = self._need_box()
        n = 0
        with self.store.tx() as s:
            for u in s.scalars(select(SecUser).where(SecUser.mfa_secret_enc.is_not(None))):
                if box.key_id(u.mfa_secret_enc) != box.active:
                    u.mfa_secret_enc = box.rewrap(u.mfa_secret_enc, aad=u.id.encode())
                    n += 1
        return n

    # ------------------------------------------------------------ service tokens
    def issue_service_token(
        self, actor: Principal, name: str, permissions: list[str], ttl_s: float
    ) -> dict[str, Any]:
        authorize(actor, "identity:manage")
        perms = sorted(set(permissions))
        bad = [p for p in perms if p not in PERMISSIONS]
        if bad:
            raise IdentityError("unknown_permission", f"unknown permissions: {', '.join(bad)}")
        forbidden = [p for p in perms if p in SERVICE_FORBIDDEN]
        if forbidden:
            raise IdentityError(
                "forbidden_permission", f"a service token cannot hold: {', '.join(forbidden)}", 403
            )
        beyond = [p for p in perms if not actor.can(p)]
        if beyond:
            raise Denied("self_grant", f"cannot grant permissions you lack: {', '.join(beyond)}")
        if not 60 <= ttl_s <= self.service_max_ttl_s:
            raise IdentityError(
                "invalid_ttl", f"ttl must be 60..{int(self.service_max_ttl_s)} seconds"
            )
        now = self.clock()
        raw = SERVICE_PREFIX + crypto.token(32)
        with self.store.tx() as s:
            t = SecServiceToken(
                name=name.strip()[:80] or "service",
                token_hash=crypto.sha256_hex(raw),
                permissions=json.dumps(perms),
                created_by=actor.id,
                created_at=now,
                expires_at=now + ttl_s,
            )
            s.add(t)
            s.flush()
            return {
                "id": t.id,
                "name": t.name,
                "token": raw,
                "permissions": perms,
                "expires_at": t.expires_at,
            }

    def list_service_tokens(self) -> list[dict[str, Any]]:
        now = self.clock()
        with self.store.tx() as s:
            return [
                {
                    "id": t.id,
                    "name": t.name,
                    "permissions": json.loads(t.permissions),
                    "created_by": t.created_by,
                    "created_at": t.created_at,
                    "expires_at": t.expires_at,
                    "revoked_at": t.revoked_at,
                    "last_used_at": t.last_used_at,
                    "state": "revoked"
                    if t.revoked_at
                    else ("expired" if t.expires_at <= now else "active"),
                }
                for t in s.scalars(
                    select(SecServiceToken).order_by(SecServiceToken.created_at.desc())
                )
            ]

    def revoke_service_token(self, actor: Principal, token_id: str) -> None:
        authorize(actor, "identity:manage")
        with self.store.tx() as s:
            t = s.get(SecServiceToken, token_id)
            if t is None:
                raise IdentityError("not_found", "no such token", 404)
            t.revoked_at = t.revoked_at or self.clock()


def rank(role: str | None) -> int:
    return ROLE_RANK.get(role or "", -1)
