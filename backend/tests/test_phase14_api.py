"""Phase 14 API tests with authentication enforced.

Covers the route security inventory, authentication, the role matrix,
idempotency, rate limits, request size, CORS, response headers and the MT5
bridge signature v2."""

from __future__ import annotations

import base64
import json
import re
import secrets
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config.settings import Settings
from app.main import create_app
from app.security.enforcement import enforce
from app.security.mt5_keys import sign_v2
from app.security.rbac import ROLES
from app.security.route_policy import DOCS_ROUTES, POLICY, lookup
from research.trading.mt5 import PROTOCOL, sign

KEY = "k1:" + base64.b64encode(b"\x07" * 32).decode()
PW = "correct horse battery staple"
LOCAL = ("127.0.0.1", 50000)
PREFIX = "/api/v1"
DENIED = {"forbidden", "invariant", "unknown_permission"}


def _settings(tmp_path: Path, **kw: Any) -> Settings:
    base: dict[str, Any] = {
        "auth_mode": "enforced",
        "security_url": f"sqlite:///{tmp_path / 'sec.db'}",
        "secret_keys": KEY,
        "research_data_path": str(tmp_path / "research"),
        "backup_path": str(tmp_path / "backups"),
        "rate_limit_per_minute": 100_000,
        "rate_limit_auth_per_minute": 1000,
    }
    return Settings(**(base | kw))


def _app(tmp_path: Path, **kw: Any) -> Any:
    return create_app(_settings(tmp_path, **kw))


class Env:
    """An enforced app with one user per role."""

    def __init__(self, tmp_path: Path, **kw: Any) -> None:
        # Route sweeps open GET /observatory/stream once per role; a short stream keeps them fast.
        kw.setdefault("observatory_stream_seconds", 1)
        self.app = _app(tmp_path, **kw)
        self.sec = self.app.state.security
        self.client = TestClient(self.app, client=LOCAL)
        ids = self.sec.identity
        root = ids.bootstrap_owner("root", PW)
        owner = ids.resolve(ids.login("root", PW)["token"])
        self.tokens = {"owner": ids.login("root", PW)["token"]}
        self.ids = {"owner": root["id"]}
        for role in ("administrator", "operator", "researcher", "observer"):
            u = ids.create_user(owner, role[:5] + "user", PW, role)
            self.ids[role] = u["id"]
            self.tokens[role] = ids.login(role[:5] + "user", PW)["token"]

    def h(self, role: str, idem: str | None = None) -> dict[str, str]:
        out = {"Authorization": f"Bearer {self.tokens[role]}"}
        if idem:
            out["Idempotency-Key"] = idem
        return out

    def call(self, method: str, path: str, headers: dict[str, str] | None = None, **kw: Any) -> Any:
        if method in ("GET", "DELETE") and "json" not in kw:
            return self.client.request(method, path, headers=headers or {}, **kw)
        kw.setdefault("json", {})
        return self.client.request(method, path, headers=headers or {}, **kw)


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def _served(app: Any) -> dict[tuple[str, str], Any]:
    """Every (method, policy path) the app serves, with its effective route."""
    out: dict[tuple[str, str], Any] = {}
    for ctx in iter_route_contexts(app.routes):
        for method in ctx.methods or ():
            if method == "HEAD":
                continue
            if (method, ctx.path) in DOCS_ROUTES:
                out[(method, ctx.path)] = ctx
                continue
            assert ctx.path.startswith(PREFIX), ctx.path
            out[(method, ctx.path[len(PREFIX) :])] = ctx
    return out


def _concrete(path: str) -> str:
    return PREFIX + re.sub(r"\{[^}]+\}", "x", path)


def _code(res: Any) -> str:
    try:
        return res.json()["error"]["code"]
    except Exception:
        return ""


# ------------------------------------------------------------------ inventory
def test_route_inventory_equals_the_policy_table(tmp_path: Path) -> None:
    app = _app(tmp_path)
    served = _served(app)
    missing = set(served) - set(POLICY)
    stale = set(POLICY) - set(served)
    assert not missing, f"routes without a security policy: {sorted(missing)}"
    assert not stale, f"policies for routes that do not exist: {sorted(stale)}"
    # Every API route runs the enforcement dependency; docs routes are the only exception.
    for key, ctx in served.items():
        if key in DOCS_ROUTES:
            continue
        calls = {d.call for d in ctx._effective_route.dependant.dependencies}
        assert enforce in calls, key


def test_policy_table_is_internally_consistent() -> None:
    from app.security.rbac import PERMISSIONS

    for (method, path), r in POLICY.items():
        assert r.auth in ("public", "authenticated", "bridge"), (method, path)
        if r.auth == "authenticated":
            assert r.permission == "self" or r.permission in PERMISSIONS, (method, path)
        if method != "GET" and r.auth == "authenticated":
            assert r.mutation in ("write", "admin", "compute"), (method, path)
            assert r.audit, f"mutation without audit: {method} {path}"
        if method == "GET":
            assert r.mutation == "read", (method, path)
    public = {k for k, r in POLICY.items() if r.auth == "public"}
    assert (
        public
        == {
            ("GET", "/health"),
            ("GET", "/ready"),
            ("POST", "/identity/login"),
        }
        | DOCS_ROUTES
    )
    assert [k for k, r in POLICY.items() if r.auth == "bridge"] == [("POST", "/trading/mt5/bridge")]
    # Owner-only and security-changing operations always need an idempotency key.
    for k, r in POLICY.items():
        if r.permission in ("security:admin", "identity:manage", "governance:manage") and (
            k[0] != "GET"
        ):
            assert r.idempotency_required, k
    assert lookup("GET", "/not/a/route") is None


def test_a_route_without_a_policy_is_denied(tmp_path: Path) -> None:
    from fastapi import Depends

    app = _app(tmp_path)
    app.add_api_route("/api/v1/zz-new", lambda: {"ok": True}, dependencies=[Depends(enforce)])
    res = TestClient(app, client=LOCAL).get("/api/v1/zz-new")
    assert res.status_code == 403 and _code(res) == "no_route_policy"


# ------------------------------------------------------------------ authentication
def test_every_non_public_route_refuses_requests_without_a_valid_token(env: Env) -> None:
    forged = {"Authorization": "Bearer thn_ses_" + "a" * 43}
    basic = {"Authorization": "Basic " + base64.b64encode(b"root:" + PW.encode()).decode()}
    cookie = {"Cookie": f"session={env.tokens['owner']}; token={env.tokens['owner']}"}
    variants = ({}, forged, basic, cookie)
    checked = 0
    for i, ((method, path), r) in enumerate(POLICY.items()):
        if r.auth != "authenticated":
            continue
        # One credential variant per route keeps the per-address limit out of the way.
        hdr = variants[i % len(variants)]
        res = env.call(method, _concrete(path), headers=hdr)
        assert res.status_code == 401, (method, path, hdr.keys(), res.status_code)
        assert _code(res) == "unauthenticated"
        checked += 1
    assert checked >= 300
    with env.sec.store.engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM sec_audit WHERE reason='unauthenticated'"))
        assert n.scalar() >= checked


def test_role_matrix_denies_every_route_the_role_lacks(env: Env) -> None:
    denied = 0
    for role, perms in ROLES.items():
        for (method, path), r in POLICY.items():
            if r.auth != "authenticated" or r.permission == "self":
                continue
            url = _concrete(path)
            res = env.call(method, url, headers=env.h(role))
            if r.permission not in perms:
                assert res.status_code == 403 and _code(res) in DENIED, (role, method, path)
                denied += 1
            elif method == "GET":
                assert res.status_code not in (401, 429), (role, method, path)
                assert not (res.status_code == 403 and _code(res) in DENIED), (role, path)
    assert denied > 200
    # Read-only users can change nothing.
    obs = ROLES["observer"]
    assert all(p.endswith(":read") for p in obs)


def test_service_tokens_follow_their_scope(env: Env) -> None:
    res = env.call(
        "POST",
        "/api/v1/identity/service-tokens",
        headers=env.h("owner", "idem-svc-0001"),
        json={"name": "reader", "permissions": ["research:read"], "ttl_s": 3600},
    )
    assert res.status_code == 201, res.text
    tok = res.json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert env.client.get("/api/v1/identity/me", headers=h).json()["kind"] == "service"
    assert env.client.get("/api/v1/identity/users", headers=h).status_code == 403
    # The response held the token once; the idempotency record does not keep it.
    with env.sec.store.engine.connect() as c:
        rows = [r[0] for r in c.execute(text("SELECT response FROM sec_idempotency"))]
    assert all(tok not in (x or "") for x in rows)
    again = env.call(
        "POST",
        "/api/v1/identity/service-tokens",
        headers=env.h("owner", "idem-svc-0001"),
        json={"name": "reader", "permissions": ["research:read"], "ttl_s": 3600},
    )
    assert again.status_code == 409 and _code(again) == "idempotency_secret_withheld"


def test_login_logout_and_failure_monitoring_over_http(tmp_path: Path) -> None:
    env = Env(tmp_path, rate_limit_auth_per_minute=8)
    c = env.client
    bad = c.post("/api/v1/identity/login", json={"username": "root", "password": "nope nope nope"})
    assert bad.status_code == 401 and _code(bad) == "invalid_credentials"
    ok = c.post("/api/v1/identity/login", json={"username": "root", "password": PW})
    assert ok.status_code == 200 and ok.json()["token"].startswith("thn_ses_")
    h = {"Authorization": f"Bearer {ok.json()['token']}"}
    me = c.get("/api/v1/identity/me", headers=h).json()
    assert me["role"] == "owner" and "token" not in json.dumps(me)
    assert c.post("/api/v1/identity/logout", headers=h).status_code == 200
    assert c.get("/api/v1/identity/me", headers=h).status_code == 401
    # Brute force is rate-limited per address before the lockout even matters.
    codes = [
        c.post("/api/v1/identity/login", json={"username": "x", "password": "y" * 12}).status_code
        for _ in range(10)
    ]
    assert 429 in codes
    with env.sec.store.engine.connect() as conn:
        kinds = {r[0] for r in conn.execute(text("SELECT kind FROM sec_events"))}
        login_rows = conn.execute(
            text("SELECT decision, detail FROM sec_audit WHERE action='identity.login'")
        ).all()
    assert {"auth_failure", "rate_limited"} <= kinds
    assert {d for d, _ in login_rows} == {"allow", "deny"}
    assert PW not in str(login_rows)


def test_role_change_by_api_records_escalation_and_revokes_sessions(env: Env) -> None:
    h_admin = env.h("administrator", "idem-role-0001")
    res = env.call(
        "POST",
        f"/api/v1/identity/users/{env.ids['observer']}/role",
        headers=h_admin,
        json={"role": "owner"},
    )
    assert res.status_code == 403
    with env.sec.store.engine.connect() as c:
        kinds = [r[0] for r in c.execute(text("SELECT kind FROM sec_events"))]
    assert "privilege_escalation" in kinds
    res = env.call(
        "POST",
        f"/api/v1/identity/users/{env.ids['observer']}/role",
        headers=env.h("owner", "idem-role-0002"),
        json={"role": "researcher"},
    )
    assert res.status_code == 200, res.text
    assert env.client.get("/api/v1/identity/me", headers=env.h("observer")).status_code == 401


# ------------------------------------------------------------------ idempotency
def test_idempotency_is_required_replayed_and_bound_to_the_body(env: Env) -> None:
    url = "/api/v1/identity/users"
    body = {"username": "neo", "password": PW, "role": "observer"}
    res = env.call("POST", url, headers=env.h("owner"), json=body)
    assert res.status_code == 428 and _code(res) == "idempotency_key_required"
    res = env.call("POST", url, headers=env.h("owner", "bad key!"), json=body)
    assert res.status_code == 428
    first = env.call("POST", url, headers=env.h("owner", "idem-user-0001"), json=body)
    assert first.status_code == 201, first.text
    second = env.call("POST", url, headers=env.h("owner", "idem-user-0001"), json=body)
    assert second.status_code == 201 and second.json() == first.json()
    assert second.headers.get("idempotent-replayed") == "true"
    other = env.call(
        "POST", url, headers=env.h("owner", "idem-user-0001"), json=body | {"username": "trin"}
    )
    assert other.status_code == 409 and _code(other) == "idempotency_key_reused"
    users = env.client.get(url, headers=env.h("owner")).json()["users"]
    assert [u["username"] for u in users].count("neo") == 1
    # Keys are per identity: the same key from another identity is a new request.
    mine = env.call(
        "POST",
        url,
        headers=env.h("administrator", "idem-user-0001"),
        json=body | {"username": "morpheus"},
    )
    assert mine.status_code == 201


def test_a_failing_handler_releases_its_idempotency_key(env: Env, monkeypatch: Any) -> None:
    ids = env.sec.identity

    def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("database fell over")

    monkeypatch.setattr(ids, "create_user", boom)
    client = TestClient(env.app, client=LOCAL, raise_server_exceptions=False)
    body = {"username": "neo", "password": PW, "role": "observer"}
    h = env.h("owner", "idem-boom-0001")
    assert client.post("/api/v1/identity/users", headers=h, json=body).status_code == 500
    monkeypatch.undo()
    res = client.post("/api/v1/identity/users", headers=h, json=body)
    assert res.status_code == 201, res.text


# ------------------------------------------------------------------ transport
def test_rate_limit_per_identity(tmp_path: Path) -> None:
    env = Env(tmp_path, rate_limit_per_minute=10)
    codes = [
        env.client.get("/api/v1/identity/me", headers=env.h("observer")).status_code
        for _ in range(12)
    ]
    assert codes[:10] == [200] * 10 and codes[-1] == 429
    assert env.client.get("/api/v1/identity/me", headers=env.h("owner")).status_code == 200


def test_body_size_limits(tmp_path: Path) -> None:
    env = Env(tmp_path, max_request_bytes=65536)
    big = b"{" + b" " * 70000 + b"}"
    res = env.client.post(
        "/api/v1/identity/login", content=big, headers={"Content-Type": "application/json"}
    )
    assert res.status_code == 413 and _code(res) == "too_large"

    def chunks() -> Any:
        yield b'{"username": "root", "password": "'
        for _ in range(5):
            yield b"a" * 20000
        yield b'"}'

    res = env.client.post(
        "/api/v1/identity/login", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert res.status_code == 413


def test_cors_allowlist_and_security_headers(tmp_path: Path) -> None:
    env = Env(tmp_path, cors_origins="https://app.example")
    c = env.client
    pre = {"Origin": "https://app.example", "Access-Control-Request-Method": "POST"}
    ok = c.options("/api/v1/identity/me", headers=pre)
    assert ok.status_code == 204
    assert ok.headers["access-control-allow-origin"] == "https://app.example"
    assert "allow-credentials" not in str(ok.headers).lower()
    bad = c.options("/api/v1/identity/me", headers=pre | {"Origin": "https://evil.example"})
    assert bad.status_code == 403 and "access-control-allow-origin" not in bad.headers
    res = c.get("/api/v1/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in res.headers
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in res.headers["content-security-policy"]
    assert res.headers["cache-control"] == "no-store"
    assert "strict-transport-security" not in res.headers  # development
    cid = c.get("/api/v1/health", headers={"X-Correlation-Id": "abc-123"})
    assert cid.headers.get("x-correlation-id") == "abc-123"
    evil = c.get("/api/v1/health", headers={"X-Correlation-Id": "<script>" + "a" * 300})
    assert "<script>" not in evil.headers.get("x-correlation-id", "")


def test_production_hides_docs_and_sends_hsts(tmp_path: Path) -> None:
    app = _app(
        tmp_path,
        app_env="production",
        database_url="postgresql+psycopg://h.invalid/db",
        cors_origins="https://app.example",
    )
    c = TestClient(app, client=LOCAL)
    assert c.get("/api/v1/docs").status_code == 404
    assert c.get("/api/v1/openapi.json").status_code == 404
    res = c.get("/api/v1/health")
    assert res.status_code == 200 and "strict-transport-security" in res.headers


def test_enforced_without_a_security_database_fails_closed(tmp_path: Path) -> None:
    s = Settings(
        auth_mode="enforced",
        research_data_path=str(tmp_path / "r"),
        security_url=None,
        database_url=None,
    )
    c = TestClient(create_app(s), client=LOCAL)
    res = c.get("/api/v1/identity/me", headers={"Authorization": "Bearer thn_ses_x"})
    assert res.status_code == 503 and _code(res) == "security_not_configured"
    assert c.get("/api/v1/trading/status").status_code == 503
    assert c.get("/api/v1/health").status_code == 200


# ------------------------------------------------------------------ audit over HTTP
def test_mutations_are_audited_and_the_chain_verifies(env: Env) -> None:
    eng = env.call(
        "POST",
        "/api/v1/governance/kill",
        headers=env.h("operator", "idem-kill-0001"),
        json={"scope": "global", "engaged": True, "reason": "drill drill"},
    )
    assert eng.status_code == 200, eng.text
    rel = env.call(
        "POST",
        "/api/v1/governance/kill",
        headers=env.h("operator", "idem-kill-0002"),
        json={"scope": "global", "engaged": False, "reason": "drill over"},
    )
    assert rel.status_code == 403  # releasing needs governance:manage
    v = env.client.get("/api/v1/audit/verify", headers=env.h("owner")).json()
    assert v["intact"] is True and v["records"] >= 2, v
    rows = env.client.get("/api/v1/audit", headers=env.h("owner")).json()["records"]
    actions = {r["action"] for r in rows}
    assert "POST /governance/kill" in actions
    assert env.client.get("/api/v1/audit", headers=env.h("observer")).status_code == 403


# ------------------------------------------------------------------ MT5 bridge v2
def _hello(tid: str, mid: str = "s1-1", seq: int = 1) -> bytes:
    return json.dumps(
        {
            "protocol": PROTOCOL,
            "terminal_id": tid,
            "session_id": "s1",
            "message_id": mid,
            "seq": seq,
            "kind": "hello",
            "sent_at_ms": int(time.time() * 1000),
            "payload": {"build": 4000, "name": "MetaTrader 5"},
        }
    ).encode()


def test_bridge_v2_signature_replay_staleness_revocation_and_binding(env: Env) -> None:
    c = env.client
    issued = env.call(
        "POST",
        "/api/v1/security/mt5/keys",
        headers=env.h("owner", "idem-mt5k-0001"),
        json={"terminal_id": "mt5-test"},
    )
    assert issued.status_code == 201, issued.text
    kid, secret = issued.json()["kid"], issued.json()["secret"]
    listed = c.get("/api/v1/security/mt5/keys", headers=env.h("owner")).text
    assert secret not in listed
    with env.sec.store.engine.connect() as conn:
        dump = str(conn.execute(text("SELECT * FROM sec_mt5_keys")).all())
        idem = str(conn.execute(text("SELECT response FROM sec_idempotency")).all())
    assert secret not in dump and secret not in idem

    def post(body: bytes, header: str) -> Any:
        return c.post(
            "/api/v1/trading/mt5/bridge", content=body, headers={"X-Thanos-Signature": header}
        )

    now = int(time.time())
    body = _hello("mt5-test")
    hdr = sign_v2(kid, secret, body, now, secrets.token_hex(8))
    assert post(body, hdr).status_code == 200
    rep = post(body, hdr)
    assert rep.status_code == 409 and _code(rep) == "replay"
    stale = sign_v2(kid, secret, body, now - 3600, secrets.token_hex(8))
    assert _code(post(body, stale)) == "stale_timestamp"
    wrong = sign_v2(kid, "0" * 64, body, now, secrets.token_hex(8))
    assert _code(post(body, wrong)) == "bad_signature"
    other = _hello("someone-else")
    mis = post(other, sign_v2(kid, secret, other, now, secrets.token_hex(8)))
    assert mis.status_code == 403 and _code(mis) == "terminal_mismatch"
    # A v1 signature is refused when legacy v1 is off (the default).
    assert _code(post(body, sign("x" * 32, body))) == "bad_signature"
    rv = env.call(
        "POST",
        f"/api/v1/security/mt5/keys/{kid}/revoke",
        headers=env.h("owner", "idem-mt5r-0001"),
        json={"reason": "terminal retired"},
    )
    assert rv.status_code == 200, rv.text
    gone = post(body, sign_v2(kid, secret, body, now, secrets.token_hex(8)))
    assert _code(gone) == "revoked_key"
    with env.sec.store.engine.connect() as conn:
        kinds = {r[0] for r in conn.execute(text("SELECT kind FROM sec_events"))}
    assert {"replay", "invalid_signature"} <= kinds
    # A remote address is refused before any signature check.
    remote = TestClient(env.app, client=("203.0.113.9", 5000))
    res = remote.post(
        "/api/v1/trading/mt5/bridge", content=body, headers={"X-Thanos-Signature": hdr}
    )
    assert res.status_code == 403 and _code(res) == "untrusted_client"


def test_workflow_decisions_are_recorded_under_the_authenticated_identity() -> None:
    from types import SimpleNamespace

    from app.api.v1.workflows import _decider
    from app.core.errors import AppError
    from app.security.rbac import Principal

    settings = SimpleNamespace(workflow_trusted_networks="")
    app = SimpleNamespace(state=SimpleNamespace(settings=settings))

    def req(principal: Any, host: str) -> Any:
        return SimpleNamespace(
            state=SimpleNamespace(principal=principal), client=SimpleNamespace(host=host), app=app
        )

    user = Principal("user:u1", "user", "operator", frozenset({"workflow:approve"}), name="op")
    # Authenticated: the identity is recorded, not the name in the body, from any address.
    assert _decider(req(user, "203.0.113.9"), "mallory") == "user:u1"
    # Local development without authentication: labelled, loopback only.
    dev = Principal("insecure_dev", "insecure_dev", None, frozenset(), name="dev")
    assert _decider(req(dev, "127.0.0.1"), "bob") == "unauthenticated:bob@127.0.0.1"
    with pytest.raises(AppError):
        _decider(req(dev, "203.0.113.9"), "bob")
    # Discovery promotion and pattern review use the same rule.
    from app.security.enforcement import acting_identity

    assert acting_identity(req(user, "203.0.113.9"), "mallory") == "user:u1"
    assert acting_identity(req(dev, "127.0.0.1"), "bob") == "unauthenticated:bob"
