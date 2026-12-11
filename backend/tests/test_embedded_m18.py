"""Infinity M18: THANOS in one process for the Android app's embedded runtime."""

from __future__ import annotations

import json
import socket
import stat
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from ai.compute import isolation
from app.embedded import PROVIDER_KEYS, EmbeddedError, EmbeddedServer, build_settings, create_owner

PASSWORD = "correct horse battery staple 42"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _call(port: int, method: str, path: str, body: dict | None = None,
          token: str | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/v1{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json",
                 **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 - loopback test server
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_settings_are_production_with_enforced_auth_and_local_sqlite(tmp_path: Path) -> None:
    s = build_settings(tmp_path)
    assert s.app_env == "production" and s.auth_mode == "enforced"
    assert s.database_url == f"sqlite:///{tmp_path.resolve() / 'thanos.db'}"
    assert s.memory_url and s.memory_url.startswith("sqlite:///")
    assert s.redis_url is None and s.sandbox_runtime == "disabled"
    assert s.live_trading_enabled is False
    for sub in ("research", "imports", "backups", "state"):
        assert (tmp_path / sub).is_dir()


def test_the_key_ring_is_made_once_private_and_never_replaced(tmp_path: Path) -> None:
    first = build_settings(tmp_path).secret_keys.get_secret_value()
    key_file = tmp_path / "secret_keys"
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    assert build_settings(tmp_path).secret_keys.get_secret_value() == first
    key_file.write_text("")
    with pytest.raises(EmbeddedError, match="empty"):
        build_settings(tmp_path)
    key_file.write_text("not-a-key")
    with pytest.raises(ValueError, match="THANOS_SECRET_KEYS is malformed"):
        build_settings(tmp_path)


def test_only_provider_keys_are_accepted_and_they_stay_secret(tmp_path: Path) -> None:
    with pytest.raises(EmbeddedError, match="auth_mode"):
        build_settings(tmp_path, {"auth_mode": "disabled"})
    s = build_settings(tmp_path, {"anthropic_api_key": "sk-test-123", "openai_api_key": "  "})
    assert s.anthropic_api_key.get_secret_value() == "sk-test-123"
    assert s.openai_api_key is None  # blank means not configured
    assert "sk-test-123" not in repr(s) and "sk-test-123" not in str(s.model_dump())
    assert set(PROVIDER_KEYS) <= set(type(s).model_fields)


def test_the_validator_still_refuses_live_trading(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        build_settings(tmp_path, live_trading_enabled=True)


def test_loopback_only() -> None:
    with pytest.raises(EmbeddedError, match="loopback"):
        EmbeddedServer(object(), 8765, host="0.0.0.0")  # type: ignore[arg-type]  # noqa: S104


def test_process_isolation_is_refused_on_android(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "android")
    ok, why = isolation.available()
    assert ok is False and "Android" in why


def test_server_runs_api_worker_and_owner_login_then_stops(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    port = _free_port()
    srv = EmbeddedServer(settings, port)
    try:
        st = srv.start()
        assert st["state"] == "running", st
        assert {"thanos-api", "thanos-worker", "thanos-heal"} <= set(st["threads"])
        code, _ = _call(port, "GET", "/health")
        assert code == 200
        code, body = _call(port, "GET", "/observatory/snapshot")
        assert code == 401
        made = create_owner(settings, "owner", PASSWORD)
        assert made["role"] == "owner"
        code, body = _call(port, "POST", "/identity/login",
                           {"username": "owner", "password": PASSWORD, "client": "test"})
        assert code == 200, body
        token = body["token"]
        snap: dict = {}
        for _ in range(100):  # the worker registers its heartbeat on its first tick
            code, snap = _call(port, "GET", "/observatory/snapshot", token=token)
            assert code == 200, snap
            if any(w["alive"] for w in snap["workers"]):
                break
            time.sleep(0.1)
        assert any(w["alive"] for w in snap["workers"]), snap
        assert snap["live_trading"] == "disabled"
    finally:
        st = srv.stop()
    assert st["state"] == "stopped" and st["threads"] == []
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1).close()


def test_restart_keeps_the_owner_and_refuses_a_second_one(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    create_owner(settings, "owner", PASSWORD)
    again = build_settings(tmp_path)
    with pytest.raises(Exception, match="(?i)exist|already|refused"):
        create_owner(again, "someone", PASSWORD)
    port = _free_port()
    srv = EmbeddedServer(again, port)
    try:
        assert srv.start()["state"] == "running"
        code, body = _call(port, "POST", "/identity/login",
                           {"username": "owner", "password": PASSWORD})
        assert code == 200, body
    finally:
        srv.stop()


def test_a_busy_port_is_reported_as_failed_not_running(tmp_path: Path) -> None:
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        port = busy.getsockname()[1]
        srv = EmbeddedServer(build_settings(tmp_path), port)
        st = srv.start(timeout=20)
        assert st["state"] == "failed" and str(port) in st["error"], st
        assert srv.stop()["state"] == "failed"


def test_bridge_speaks_json_and_never_echoes_a_key(tmp_path: Path) -> None:
    from app.embedded import Bridge

    b = Bridge()
    home = str(tmp_path)
    assert json.loads(b.has_owner(home)) == {"ok": True, "owner": False}
    weak = json.loads(b.create_owner(home, "owner", "short"))
    assert weak["ok"] is False and weak["code"] != "error", weak
    assert json.loads(b.create_owner(home, "owner", PASSWORD)) == {"ok": True, "username": "owner"}
    again = json.loads(b.create_owner(home, "other", PASSWORD))
    assert again == {"ok": False, "code": "already_bootstrapped", "message": "users already exist"}
    assert json.loads(b.has_owner(home))["owner"] is True

    bad = json.loads(b.start(home, _free_port(), json.dumps({"auth_mode": "disabled"})))
    assert bad["state"] == "failed" and "auth_mode" in bad["error"]
    assert json.loads(b.start(home, _free_port(), "[1]"))["state"] == "failed"

    port = _free_port()
    keys = {"anthropic_api_key": "sk-secret-xyz", "gemini_api_key": ""}
    raw = b.start(home, port, json.dumps(keys))
    try:
        assert "sk-secret-xyz" not in raw
        st = json.loads(raw)
        assert st["state"] == "running" and st["providers"] == ["anthropic_api_key"], st
        assert json.loads(b.status())["state"] == "running"
        code, _ = _call(port, "GET", "/health")
        assert code == 200
    finally:
        assert json.loads(b.stop())["state"] == "stopped"
