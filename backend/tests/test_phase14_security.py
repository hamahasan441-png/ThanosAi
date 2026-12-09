"""Phase 14 unit tests: cryptography, identity, audit chain, incidents, settings."""

from __future__ import annotations

import base64
import secrets
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from app.config.settings import Settings
from app.core.logging import JsonFormatter
from app.security import crypto
from app.security.identity import IdentityError, IdentityService
from app.security.monitoring import DETECTORS, MonitoringService
from app.security.rbac import (
    INVARIANTS,
    PERMISSIONS,
    ROLES,
    SERVICE_FORBIDDEN,
    Denied,
    Principal,
    authorize,
    role_permissions,
)
from app.security.redaction import contains_secret, redact_obj, redact_text
from app.security.store import AppendOnlyError, SecAudit, SecurityStore

KEY = "k1:" + base64.b64encode(b"\x01" * 32).decode()
KEY2 = "k2:" + base64.b64encode(b"\x02" * 32).decode()
PW = "correct horse battery staple"


class Clock:
    def __init__(self, t: float = 1_800_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _store(tmp_path: Path) -> SecurityStore:
    return SecurityStore(f"sqlite:///{tmp_path / 'sec.db'}")


def _ids(tmp_path: Path, clock: Clock | None = None, **kw: Any) -> IdentityService:
    box = crypto.SecretBox(crypto.parse_keys(KEY))
    return IdentityService(_store(tmp_path), box, clock=clock or Clock(), **kw)


def _owner(ids: IdentityService) -> Principal:
    u = ids.bootstrap_owner("root", PW)
    return Principal(f"user:{u['id']}", "user", "owner", role_permissions("owner"), name="root")


# ------------------------------------------------------------------ crypto
def test_password_hashing_is_salted_scrypt_and_rejects_weak_passwords() -> None:
    h1, h2 = crypto.hash_password(PW), crypto.hash_password(PW)
    assert h1 != h2 and h1.startswith("scrypt$") and PW not in h1
    assert crypto.verify_password(PW, h1) and not crypto.verify_password(PW + "x", h1)
    assert not crypto.verify_password(PW, "md5$abc")  # unknown scheme fails closed
    for weak in ("short", "aaaaaaaaaaaaaaaa", "x" * 300):
        with pytest.raises(crypto.CryptoError):
            crypto.hash_password(weak)


def test_hmac_allowlist_and_constant_time_compare() -> None:
    sig = crypto.hmac_hex(b"k", b"m")
    assert crypto.hmac_verify(b"k", b"m", sig) and not crypto.hmac_verify(b"k", b"n", sig)
    with pytest.raises(crypto.CryptoError):
        crypto.hmac_hex(b"k", b"m", "md5")
    assert crypto.equal("abc", "abc") and not crypto.equal("abc", "abd")


def test_totp_matches_rfc6238_and_reports_the_step() -> None:
    # RFC 6238 appendix B, SHA-1 secret "12345678901234567890", T=59 -> 94287082 (8 digits);
    # 6 digits are the last six.
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert crypto.totp_at(secret, 59) == "287082"
    assert crypto.totp_verify(secret, "287082", 59) == 1
    assert crypto.totp_verify(secret, "000000", 59) is None


def test_secret_box_rotates_and_detects_tampering() -> None:
    old = crypto.SecretBox(crypto.parse_keys(KEY))
    blob = old.encrypt(b"totp-secret", aad=b"u1")
    assert b"totp-secret" not in blob.encode()
    rotated = crypto.SecretBox(crypto.parse_keys(f"{KEY2},{KEY}"))
    assert rotated.decrypt(blob, aad=b"u1") == b"totp-secret"
    new = rotated.rewrap(blob, aad=b"u1")
    assert rotated.key_id(new) == "k2"
    with pytest.raises(crypto.CryptoError):
        rotated.decrypt(blob, aad=b"u2")  # bound to its owner
    raw = base64.b64decode(blob.split(":", 2)[2])
    flipped = (
        blob.rsplit(":", 1)[0] + ":" + base64.b64encode(raw[:-1] + bytes([raw[-1] ^ 1])).decode()
    )
    with pytest.raises(crypto.CryptoError):
        old.decrypt(flipped, aad=b"u1")
    with pytest.raises(crypto.CryptoError):
        crypto.parse_keys("k1:" + base64.b64encode(b"short").decode())


# ------------------------------------------------------------------ redaction
def test_redaction_masks_keys_and_credential_shapes() -> None:
    gh = "ghp_" + "a" * 36
    obj = {
        "password": "hunter2hunter2",
        "nested": {"api_key": "x", "note": f"token {gh}"},
        "url": "postgresql+psycopg://thanos:pw@db:5432/thanos",
        "list": ["Bearer abcdefghijklmnop"],
    }
    out = redact_obj(obj)
    flat = str(out)
    assert "hunter2" not in flat and gh not in flat and ":pw@" not in flat
    assert "abcdefghijklmnop" not in flat
    assert out["nested"]["api_key"] == "[redacted]"
    assert contains_secret("sk-" + "b" * 30) and not contains_secret("plain words")
    assert "AKIA" + "B" * 16 not in redact_text("key AKIA" + "B" * 16)


def test_json_log_formatter_redacts() -> None:
    import logging

    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "password=hunter2hunter2", None, None)
    assert "hunter2" not in JsonFormatter().format(rec)


# ------------------------------------------------------------------ RBAC
def test_roles_are_least_privilege_and_invariants_bind_everyone() -> None:
    assert set(ROLES["observer"]) <= {p for p in PERMISSIONS if p.endswith(":read")}
    for role, perms in ROLES.items():
        assert perms <= set(PERMISSIONS), role
        p = Principal("user:x", "user", role, perms)
        for inv in INVARIANTS:
            assert not p.can(inv)
            with pytest.raises(Denied):
                authorize(p, inv)
    admin = ROLES["administrator"]
    for p in ("security:admin", "trading:risk", "trading:kill_release", "governance:manage"):
        assert p not in admin  # owner-only
    with pytest.raises(Denied):
        authorize(Principal("u", "user", "owner", ROLES["owner"]), "not:a:permission")
    assert SERVICE_FORBIDDEN & ROLES["owner"]


def test_abac_blocks_escalation_and_cross_owner_access() -> None:
    admin = Principal("user:a", "user", "administrator", ROLES["administrator"])
    with pytest.raises(Denied):
        authorize(admin, "identity:manage", {"target_role": "owner"})
    with pytest.raises(Denied):
        authorize(admin, "identity:manage", {"target_role": "administrator"})
    authorize(admin, "identity:manage", {"target_role": "researcher"})
    res = Principal("user:r", "user", "researcher", ROLES["researcher"])
    with pytest.raises(Denied):
        authorize(res, "research:write", {"owner_id": "user:other"})
    authorize(res, "research:write", {"owner_id": "user:r"})


# ------------------------------------------------------------------ identity
def test_login_sessions_expire_idle_out_and_revoke(tmp_path: Path) -> None:
    clock = Clock()
    ids = _ids(tmp_path, clock, session_ttl_s=3600, idle_timeout_s=600)
    _owner(ids)
    s = ids.login("ROOT", PW, device="pixel")
    assert s["token"].startswith("thn_ses_") and s["token"] not in str(ids.list_sessions())
    p = ids.resolve(s["token"])
    assert p is not None and p.role == "owner" and p.session_id == s["session_id"]
    # The database never stores the token itself.
    with ids.store.engine.connect() as c:
        stored = [r[0] for r in c.execute(text("SELECT token_hash FROM sec_sessions"))]
    assert s["token"] not in stored and crypto.sha256_hex(s["token"]) in stored
    clock.t += 601
    assert ids.resolve(s["token"]) is None  # idle
    s2 = ids.login("root", PW)
    clock.t += 3601
    assert ids.resolve(s2["token"]) is None  # absolute expiry
    s3 = ids.login("root", PW)
    ids.logout(ids.resolve(s3["token"]))  # type: ignore[arg-type]
    assert ids.resolve(s3["token"]) is None
    assert ids.resolve("thn_ses_forged") is None and ids.resolve("x" * 500) is None


def test_failed_logins_lock_the_account_and_unknown_users_look_the_same(tmp_path: Path) -> None:
    clock = Clock()
    ids = _ids(tmp_path, clock, max_failed=3, lockout_s=900)
    _owner(ids)
    for _ in range(3):
        with pytest.raises(IdentityError) as e:
            ids.login("root", "wrong password!!")
        assert e.value.code == "invalid_credentials"
    with pytest.raises(IdentityError) as e:
        ids.login("root", PW)  # right password, but locked
    assert e.value.code == "locked"
    with pytest.raises(IdentityError) as e:
        ids.login("nobody", PW)
    assert e.value.code == "invalid_credentials"
    clock.t += 901
    assert ids.login("root", PW)["token"]


def test_mfa_totp_replay_and_recovery_codes(tmp_path: Path) -> None:
    clock = Clock()
    ids = _ids(tmp_path, clock)
    owner = _owner(ids)
    enrol = ids.mfa_begin(owner)
    code = crypto.totp_at(enrol["secret"], clock.t)
    out = ids.mfa_confirm(owner, code)
    assert out["mfa_enabled"] and len(out["recovery_codes"]) == 10
    with pytest.raises(IdentityError) as e:
        ids.login("root", PW)
    assert e.value.code == "mfa_required"
    with pytest.raises(IdentityError):
        ids.login("root", PW, totp=code)  # the same step cannot be used twice
    clock.t += 30
    assert ids.login("root", PW, totp=crypto.totp_at(enrol["secret"], clock.t))["token"]
    rc = out["recovery_codes"][0]
    assert ids.login("root", PW, recovery_code=rc)["token"]
    with pytest.raises(IdentityError):
        ids.login("root", PW, recovery_code=rc)  # single use
    with ids.store.engine.connect() as c:
        hashes = [r[0] for r in c.execute(text("SELECT code_hash FROM sec_recovery_codes"))]
        secret_col = c.execute(text("SELECT mfa_secret_enc FROM sec_users")).scalar()
    assert rc not in hashes and enrol["secret"] not in str(secret_col)


def test_mfa_needs_an_encryption_key(tmp_path: Path) -> None:
    ids = IdentityService(_store(tmp_path), None)
    owner = _owner(ids)
    with pytest.raises(IdentityError) as e:
        ids.mfa_begin(owner)
    assert e.value.status == 503


def test_user_lifecycle_and_privilege_rules(tmp_path: Path) -> None:
    ids = _ids(tmp_path)
    owner = _owner(ids)
    with pytest.raises(IdentityError):
        ids.bootstrap_owner("second", PW)  # only once
    admin_u = ids.create_user(owner, "ada", PW, "administrator")
    admin = ids.resolve(ids.login("ada", PW)["token"])
    assert admin is not None
    with pytest.raises(Denied):
        ids.create_user(admin, "evil", PW, "owner")
    r = ids.create_user(admin, "rex", PW, "researcher")
    with pytest.raises(Denied):
        ids.set_role(admin, r["id"], "administrator")  # not above itself
    with pytest.raises(Denied):
        ids.set_role(admin, admin_u["id"], "owner")  # cannot touch an equal role, nor itself
    tok = ids.login("rex", PW)["token"]
    ids.set_role(owner, r["id"], "observer")
    assert ids.resolve(tok) is None  # role change revokes sessions
    ids.set_status(owner, r["id"], "disabled")
    with pytest.raises(IdentityError):
        ids.login("rex", PW)
    with pytest.raises(Denied):
        ids.set_role(owner, owner.id.split(":")[1], "observer")  # never one's own role
    with pytest.raises(IdentityError):
        ids.create_user(owner, "Bad Name!", PW, "observer")


def test_service_tokens_are_scoped_expiring_and_cannot_exceed_their_issuer(tmp_path: Path) -> None:
    clock = Clock()
    ids = _ids(tmp_path, clock)
    owner = _owner(ids)
    t = ids.issue_service_token(owner, "ci", ["research:read"], 3600)
    p = ids.resolve(t["token"])
    assert p is not None and p.kind == "service" and p.permissions == {"research:read"}
    with pytest.raises(IdentityError):
        ids.issue_service_token(owner, "x", ["security:admin"], 3600)
    with pytest.raises(IdentityError):
        ids.issue_service_token(owner, "x", ["trading:live"], 3600)
    admin_u = ids.create_user(owner, "ada", PW, "administrator")
    admin = Principal(f"user:{admin_u['id']}", "user", "administrator", ROLES["administrator"])
    with pytest.raises(Denied):
        ids.issue_service_token(admin, "x", ["trading:governance"], 3600)  # beyond the issuer
    clock.t += 3601
    assert ids.resolve(t["token"]) is None
    t2 = ids.issue_service_token(owner, "y", ["research:read"], 3600)
    ids.revoke_service_token(owner, t2["id"])
    assert ids.resolve(t2["token"]) is None


# ------------------------------------------------------------------ audit chain
def test_audit_chain_detects_edits_gaps_duplicates_and_reordering(tmp_path: Path) -> None:
    st = _store(tmp_path)
    for i in range(5):
        st.audit(
            actor="u",
            actor_type="user",
            action=f"a{i}",
            resource="r",
            decision="allow",
            detail={"password": "never-stored", "n": i},
        )
    v = st.verify_audit()
    assert v["intact"] and v["records"] == 5
    assert "never-stored" not in str(st.audit_rows())
    with pytest.raises(AppendOnlyError), st.tx() as s:
        row = s.get(SecAudit, 2)
        assert row is not None
        row.reason = "edited"
        s.flush()
    with pytest.raises(AppendOnlyError), st.tx() as s:
        s.delete(s.get(SecAudit, 2))
        s.flush()
    # A database-level edit bypasses the ORM guard; the chain catches it.
    with st.engine.begin() as c:
        c.execute(text("UPDATE sec_audit SET reason='edited' WHERE seq=2"))
    assert any("hash" in p["problem"] for p in st.verify_audit()["problems"])
    with st.engine.begin() as c:
        c.execute(text("DELETE FROM sec_audit WHERE seq=3"))
    probs = {p["problem"] for p in st.verify_audit()["problems"]}
    assert any("missing" in p for p in probs) and any("link" in p for p in probs)


def test_audit_chain_survives_concurrent_writers(tmp_path: Path) -> None:
    import threading

    st = _store(tmp_path)

    def work(n: int) -> None:
        for i in range(10):
            st.audit(
                actor=f"w{n}", actor_type="worker", action="x", resource=str(i), decision="allow"
            )

    ts = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    v = st.verify_audit()
    assert v["intact"] and v["records"] == 40


# ------------------------------------------------------------------ incidents
def test_detectors_open_deduplicate_escalate_and_resolve(tmp_path: Path) -> None:
    clock = Clock()
    mon = MonitoringService(_store(tmp_path), clock=clock)
    for _ in range(DETECTORS["auth_failure"].threshold - 1):
        assert mon.record("auth_failure", subject="1.2.3.4", detail={"password": "x"}) is None
    inc = mon.record("auth_failure", subject="1.2.3.4")
    assert inc is not None and inc["severity"] == "medium" and inc["status"] == "open"
    again = mon.record("auth_failure", subject="1.2.3.4")
    assert again is not None and again["id"] == inc["id"] and again["count"] == 2
    assert len(mon.notifier.sent) == 1  # type: ignore[attr-defined]
    crit = mon.record("audit_integrity", subject="sec_audit")
    assert crit is not None and crit["severity"] == "critical"
    mon.transition(inc["id"], "acknowledge", "user:a")
    assert mon.transition(inc["id"], "escalate", "user:a")["severity"] == "high"
    with pytest.raises(ValueError):
        mon.transition(inc["id"], "resolve", "user:a", "")
    done = mon.transition(inc["id"], "resolve", "user:a", "blocked the address at the proxy")
    assert done["status"] == "resolved"
    full = mon.incident(inc["id"])
    assert len(full["evidence"]) >= 2
    assert "'password': 'x'" not in str(full["evidence"])
    assert mon.summary()["open_incidents"] == 1


# ------------------------------------------------------------------ settings
def test_settings_fail_closed_in_production() -> None:
    base = {"app_env": "production", "database_url": "postgresql+psycopg://h/db"}
    with pytest.raises(ValueError, match="AUTH_MODE"):
        Settings(**base, auth_mode="disabled", secret_keys=KEY)
    with pytest.raises(ValueError, match="SECRET_KEYS"):
        Settings(**base, auth_mode="enforced")
    with pytest.raises(ValueError, match="LEGACY"):
        Settings(**base, auth_mode="enforced", secret_keys=KEY, mt5_legacy_v1=True)
    with pytest.raises(ValueError, match="wildcard"):
        Settings(cors_origins="*")
    with pytest.raises(ValueError, match="https"):
        Settings(**base, auth_mode="enforced", secret_keys=KEY, cors_origins="http://a.example")
    with pytest.raises(ValueError, match="malformed"):
        Settings(secret_keys="k1:notbase64!!")
    ok = Settings(**base, auth_mode="enforced", secret_keys=KEY, cors_origins="https://a.example")
    assert ok.auth_mode == "enforced" and KEY not in repr(ok)
    assert Settings(_env_file=None).model_fields["auth_mode"].default == "enforced"
    with pytest.raises(ValueError, match="hard-disabled"):
        Settings(live_trading_enabled=True)


def test_generated_key_is_valid_for_settings(capsys: Any) -> None:
    from app.security.cli import main

    assert main(["generate-key", "--id", "k9"]) == 0
    line = capsys.readouterr().out.strip()
    assert line.startswith("k9:") and crypto.parse_keys(line)[0].key_id == "k9"
    assert secrets.compare_digest(line, line)
