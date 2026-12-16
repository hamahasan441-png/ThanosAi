"""WP0: the embedded owner signs in with no typed password (local session).

The embedded flavour has no login screen. The in-process backend bootstraps
the sole owner with a random, discarded password and mints a normal session for
it through the Chaquopy bridge. HTTP on 127.0.0.1 stays authenticated — there is
no route that mints a session without credentials — and MFA is never bypassed.
"""

from __future__ import annotations

import json
import logging
import socket
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from app.embedded import Bridge, EmbeddedServer, build_settings, local_session
from app.security.identity import IdentityError
from app.security.runtime import build_security
from app.security.store import SecUser

PASSWORD = "correct horse battery staple 42"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _call(port: int, method: str, path: str, token: str | None = None) -> int:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/v1{path}", method=method,
        headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 - loopback test server
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


@contextmanager
def _security(settings: Any) -> Iterator[Any]:
    rt = build_security(settings)
    try:
        yield rt
    finally:
        if rt.store is not None:
            rt.store.engine.dispose()


def test_local_session_bootstraps_a_single_owner_with_no_typed_password(tmp_path: Path) -> None:
    bundle = local_session(build_settings(tmp_path))
    assert bundle["token"].startswith("thn_ses_")
    assert bundle["token_type"] == "bearer"
    assert bundle["user"]["username"] == "owner"
    assert bundle["user"]["role"] == "owner"
    assert bundle["user"]["created_by"] == "local_bootstrap"

    # The owner is created exactly once; a second call reuses it (no new user).
    second = local_session(build_settings(tmp_path))
    assert second["user"]["id"] == bundle["user"]["id"]
    assert second["session_id"] != bundle["session_id"]
    with _security(build_settings(tmp_path)) as rt:
        assert rt.identity.user_count() == 1


def test_the_minted_token_resolves_to_the_owner_principal(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    bundle = local_session(settings)
    with _security(build_settings(tmp_path)) as rt:
        principal = rt.identity.resolve(bundle["token"])
        assert principal is not None
        assert principal.role == "owner"
        assert principal.name == "owner"
        # A nonsense token resolves to nobody.
        assert rt.identity.resolve("thn_ses_not_a_real_token") is None


def test_loopback_http_still_needs_a_session_even_with_no_login(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    port = _free_port()
    srv = EmbeddedServer(settings, port)
    try:
        assert srv.start()["state"] == "running"
        # Other apps can reach loopback, so every route still needs a session.
        assert _call(port, "GET", "/observatory/snapshot") == 401
        token = local_session(build_settings(tmp_path))["token"]
        assert _call(port, "GET", "/observatory/snapshot", token=token) == 200
    finally:
        srv.stop()


def test_mfa_blocks_the_local_session_so_the_password_path_is_required(tmp_path: Path) -> None:
    local_session(build_settings(tmp_path))  # bootstraps the owner
    with _security(build_settings(tmp_path)) as rt:
        from sqlalchemy import select
        with rt.store.tx() as s:
            u = s.scalars(select(SecUser).where(SecUser.role == "owner")).first()
            u.mfa_enabled = True
    with pytest.raises(IdentityError) as err:
        local_session(build_settings(tmp_path))
    assert err.value.code == "mfa_enabled"
    # The bridge turns the refusal into JSON, never an exception.
    reply = json.loads(Bridge().local_session(str(tmp_path)))
    assert reply == {"ok": False, "code": "mfa_enabled",
                     "message": "this owner has MFA; sign in with the password"}


def test_more_than_one_owner_is_refused_as_json(tmp_path: Path) -> None:
    local_session(build_settings(tmp_path))  # one owner
    with _security(build_settings(tmp_path)) as rt:
        rt.identity._create("owner2", PASSWORD, "owner", "test", "")  # a second owner
    reply = json.loads(Bridge().local_session(str(tmp_path)))
    assert reply["ok"] is False and reply["code"] == "not_single_owner"


def test_the_bridge_returns_the_token_but_never_logs_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        raw = Bridge().local_session(str(tmp_path))
    reply = json.loads(raw)
    assert reply["ok"] is True
    token = reply["token"]
    assert token.startswith("thn_ses_")
    # The token is handed back to the caller once, and appears in no log record.
    assert all(token not in record.getMessage() for record in caplog.records)


def test_the_validator_still_aborts_on_live_trading(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        build_settings(tmp_path, live_trading_enabled=True)
