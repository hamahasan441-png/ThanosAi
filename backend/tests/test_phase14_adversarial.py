"""Phase 14 adversarial, property and fuzz tests.

Inputs come from Hypothesis. Each property states what must hold for every
input: forged credentials never authenticate, malformed input never causes an
unhandled error, tampering is always detected and secrets never survive
redaction. Nothing here touches production infrastructure."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import text
from test_phase14_api import LOCAL, PW, Env

from app.security import crypto
from app.security.identity import IdentityService
from app.security.mt5_keys import Mt5KeyService, sign_v2
from app.security.provider_guard import ProposalRejected, validate_tool_proposal
from app.security.redaction import contains_secret, redact_text
from app.security.store import AUDIT_FIELDS, SecurityStore, audit_hash
from research.trading.mt5 import BridgeRefused

KEY = "k1:" + base64.b64encode(b"\x09" * 32).decode()
BOX = crypto.SecretBox(crypto.parse_keys(KEY))
FAST = settings(
    max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)


@pytest.fixture(scope="module")
def ids(tmp_path_factory: Any) -> IdentityService:
    d = tmp_path_factory.mktemp("adv")
    svc = IdentityService(SecurityStore(f"sqlite:///{d / 'sec.db'}"), BOX)
    svc.bootstrap_owner("root", PW)
    return svc


@pytest.fixture(scope="module")
def keys(tmp_path_factory: Any) -> tuple[Mt5KeyService, dict[str, Any]]:
    d = tmp_path_factory.mktemp("mt5")
    svc = Mt5KeyService(SecurityStore(f"sqlite:///{d / 'sec.db'}"), BOX)
    return svc, svc.issue("user:root", "mt5-test")


# ------------------------------------------------------------------ credentials
@FAST
@given(st.text(max_size=300))
def test_no_forged_token_ever_authenticates(ids: IdentityService, raw: str) -> None:
    assert ids.resolve(raw) is None
    assert ids.resolve("thn_ses_" + raw) is None
    assert ids.resolve("thn_svc_" + raw) is None


@settings(max_examples=25, deadline=None)
@given(st.text(min_size=1, max_size=64), st.text(min_size=1, max_size=128))
def test_wrong_passwords_never_log_in(ids: IdentityService, user: str, pw: str) -> None:
    from app.security.identity import IdentityError

    if user.strip().lower() == "root" and pw == PW:
        return
    with pytest.raises(IdentityError):
        ids.login(user, pw)


def test_unknown_users_cost_a_password_hash_too(ids: IdentityService, monkeypatch: Any) -> None:
    """User enumeration by timing: an unknown name still runs scrypt."""
    from app.security import identity as mod

    calls = {"n": 0}
    real = crypto.dummy_verify

    def counted(*a: Any, **k: Any) -> Any:
        calls["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(crypto, "dummy_verify", counted)
    with pytest.raises(mod.IdentityError):
        ids.login("no-such-user", "whatever password")
    assert calls["n"] == 1


# ------------------------------------------------------------------ MT5 signature parsing
@FAST
@given(st.text(max_size=400), st.binary(max_size=200))
def test_bridge_header_fuzz_only_ever_refuses(
    keys: tuple[Mt5KeyService, dict[str, Any]], header: str, body: bytes
) -> None:
    svc, _ = keys
    with pytest.raises(BridgeRefused):
        svc.verify(body, header)
    with pytest.raises(BridgeRefused):
        svc.verify(body, "v2 " + header)


@FAST
@given(st.binary(min_size=1, max_size=200), st.integers(0, 255), st.data())
def test_any_change_to_a_signed_body_is_refused(
    keys: tuple[Mt5KeyService, dict[str, Any]], body: bytes, flip: int, data: Any
) -> None:
    svc, k = keys
    now = 1_800_000_000
    nonce = data.draw(st.from_regex(r"[a-f0-9]{16}", fullmatch=True))
    hdr = sign_v2(k["kid"], k["secret"], body, now, nonce)
    i = data.draw(st.integers(0, len(body) - 1))
    changed = bytearray(body)
    changed[i] ^= flip or 1
    with pytest.raises(BridgeRefused) as e:
        svc.verify(bytes(changed), hdr, now=now)
    assert e.value.code == "bad_signature"


# ------------------------------------------------------------------ model output
json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=40),
    lambda inner: (
        st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=12), inner, max_size=4)
    ),
    max_leaves=20,
)


@FAST
@given(json_values)
def test_tool_proposal_fuzz_is_refused_or_cleaned(proposal: Any) -> None:
    allowed = ("workspace.read", "workspace.write", "web.fetch")
    try:
        out = validate_tool_proposal(proposal, allowed)
    except ProposalRejected:
        return
    assert out["tool"] in allowed and out["trust"] == "untrusted_model_proposal"


@FAST
@given(
    st.sampled_from(["sk-", "sk-or-v1-", "xai-", "ghp_", "AKIA"]),
    st.text("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", min_size=36, max_size=60),
    st.text(max_size=60),
    st.text(max_size=60),
)
def test_credentials_never_survive_redaction(prefix: str, tail: str, pre: str, post: str) -> None:
    secret = prefix + (tail[:16] if prefix == "AKIA" else tail)
    out = redact_text(f"{pre} {secret} {post}")
    assert secret not in out
    assert contains_secret(secret)


# ------------------------------------------------------------------ encryption and audit
@FAST
@given(st.binary(max_size=500), st.binary(max_size=40), st.data())
def test_secret_box_round_trips_and_detects_every_bit_flip(
    plain: bytes, aad: bytes, data: Any
) -> None:
    blob = BOX.encrypt(plain, aad=aad)
    assert BOX.decrypt(blob, aad=aad) == plain
    kid, _, b64 = blob.split(":", 2)[0:3] if blob.count(":") >= 2 else ("", "", "")
    raw = bytearray(base64.b64decode(blob.split(":", 2)[2]))
    i = data.draw(st.integers(0, len(raw) - 1))
    raw[i] ^= 1 << data.draw(st.integers(0, 7))
    forged = ":".join(blob.split(":", 2)[:2]) + ":" + base64.b64encode(bytes(raw)).decode()
    with pytest.raises(crypto.CryptoError):
        BOX.decrypt(forged, aad=aad)
    del kid, b64


@settings(max_examples=60, deadline=None)
@given(st.sampled_from(AUDIT_FIELDS), st.text(min_size=1, max_size=20))
def test_any_audit_field_change_breaks_the_hash(field: str, value: str) -> None:
    row = {
        "seq": 7,
        "at": 1.5,
        "actor": "user:a",
        "actor_type": "user",
        "action": "x",
        "resource": "r",
        "decision": "allow",
        "reason": "",
        "request_id": "",
        "correlation_id": "",
        "detail": "{}",
        "prev_hash": "0" * 64,
    }
    row = {k: row.get(k, "") for k in AUDIT_FIELDS}
    h = audit_hash(row)
    changed = dict(row)
    changed[field] = (value + "!") if isinstance(row[field], str) else row[field] + 1
    if changed[field] == row[field]:
        return
    assert audit_hash(changed) != h


# ------------------------------------------------------------------ HTTP surface
@pytest.fixture(scope="module")
def env(tmp_path_factory: Any) -> Env:
    return Env(tmp_path_factory.mktemp("http"))


@settings(max_examples=60, deadline=None, suppress_health_check=list(HealthCheck))
@given(st.text(max_size=80), st.text(max_size=80))
def test_login_fuzz_never_errors(env: Env, user: str, pw: str) -> None:
    res = env.client.post("/api/v1/identity/login", json={"username": user, "password": pw})
    assert res.status_code in (401, 422, 423, 429), res.status_code


@settings(max_examples=60, deadline=None, suppress_health_check=list(HealthCheck))
@given(st.binary(max_size=2000))
def test_raw_body_fuzz_never_errors(env: Env, body: bytes) -> None:
    for path in ("/api/v1/identity/login", "/api/v1/governance/kill", "/api/v1/trading/mt5/bridge"):
        res = env.client.post(
            path,
            content=body,
            headers={"Content-Type": "application/json", **env.h("operator", "idem-fuzz-0001")},
        )
        assert res.status_code < 500, (path, res.status_code)


def test_injection_and_traversal_payloads(env: Env) -> None:
    c = env.client
    for name in ("root' OR '1'='1", "root\x00", "../../etc/passwd", "root;--", "ROOT  "):
        r = c.post("/api/v1/identity/login", json={"username": name, "password": "x' OR 1=1 --"})
        assert r.status_code in (401, 422), name
    for bid in ("..%2F..%2Fetc%2Fpasswd", "%2e%2e", "x" * 300, "' OR 1=1 --"):
        r = c.post(
            f"/api/v1/recovery/backups/{bid}/verify",
            headers=env.h("owner", "idem-trav-" + str(abs(hash(bid)) % 10**8).zfill(8)),
            json={},
        )
        assert r.status_code in (404, 409, 422), (bid, r.status_code)
    deep: Any = {}
    for _ in range(3000):
        deep = {"a": deep}
    r = c.post(
        "/api/v1/governance/kill",
        headers=env.h("operator", "idem-deep-0001"),
        content=json.dumps({"scope": "global", "engaged": True, "reason": "x" * 10, "x": 1})[:-1]
        + ', "nested": '
        + json.dumps(deep)
        + "}",
    )
    assert r.status_code in (400, 413, 422), r.status_code
    # Privilege escalation through extra body fields is refused by the strict models.
    r = c.post(
        "/api/v1/identity/password",
        headers=env.h("observer"),
        json={"current_password": PW, "new_password": PW + "!", "role": "owner"},
    )
    assert r.status_code == 422
    me = c.get("/api/v1/identity/me", headers=env.h("observer")).json()
    assert me["role"] == "observer"


def test_session_tokens_are_bound_to_their_kind(env: Env) -> None:
    """A session token presented with a service prefix (and the reverse) fails."""
    tok = env.tokens["owner"]
    swapped = tok.replace("thn_ses_", "thn_svc_", 1)
    r = env.client.get("/api/v1/identity/me", headers={"Authorization": f"Bearer {swapped}"})
    assert r.status_code == 401
    with env.sec.store.engine.connect() as conn:
        hashes = [x[0] for x in conn.execute(text("SELECT token_hash FROM sec_sessions"))]
    for h in hashes:
        r = env.client.get("/api/v1/identity/me", headers={"Authorization": f"Bearer {h}"})
        assert r.status_code == 401  # a stolen hash is not a token
    assert LOCAL[0] == "127.0.0.1"


def test_no_secret_reaches_the_logs(tmp_path: Path, caplog: Any) -> None:
    import logging

    caplog.set_level(logging.DEBUG)
    env = Env(tmp_path)
    env.client.post("/api/v1/identity/login", json={"username": "root", "password": PW})
    env.client.post("/api/v1/identity/login", json={"username": "root", "password": "wrong" * 3})
    env.call(
        "POST",
        "/api/v1/identity/service-tokens",
        headers=env.h("owner", "idem-log-0001"),
        json={"name": "ci", "permissions": ["research:read"], "ttl_s": 3600},
    )
    logged = caplog.text
    assert PW not in logged
    assert "thn_ses_" not in logged and "thn_svc_" not in logged
    for tok in env.tokens.values():
        assert tok not in logged
