"""THANOS in one process, for the Android app's embedded runtime (Infinity M18).

The user has no server and no computer, so the app runs the backend itself:
the API on 127.0.0.1, the workflow worker and the self-healing loop as threads
of one process, every store in SQLite under the app's private directory, and
no Redis (the worker reads the outbox table).

Nothing here relaxes a control. The settings are production settings:
enforced authentication, AES keys required, live trading refused by the same
validator. Loopback is reachable by other apps on the same phone, so every
route still needs a session. The AES keys are generated once with
``secrets`` and kept in a 0600 file in the private directory; the app
excludes that directory from backup and device transfer.

Provider keys come from the app's Keystore-encrypted storage and are passed
in memory, never through the environment, a file or a log. Only the names in
``PROVIDER_KEYS`` are accepted, so the app cannot change any other setting.
"""

from __future__ import annotations

import base64
import logging
import os
import secrets
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from app.config.settings import Settings

log = logging.getLogger("thanos.embedded")

PROVIDER_KEYS = (
    "anthropic_api_key",
    "openai_api_key",
    "gemini_api_key",
    "xai_api_key",
    "openrouter_api_key",
    "brave_search_api_key",
)
_KEY_FILE = "secret_keys"


class EmbeddedError(Exception):
    pass


def _secret_keys(home: Path) -> str:
    """The AES key ring, created once. An unreadable or damaged file is an
    error, never silently replaced: data encrypted under it would be lost."""
    path = home / _KEY_FILE
    if path.exists():
        raw = path.read_text(encoding="ascii").strip()
        if not raw:
            raise EmbeddedError("the key file is empty; restore it or clear the app's data")
        return raw
    key = f"k{secrets.token_hex(3)}:{base64.b64encode(secrets.token_bytes(32)).decode()}"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(key)
    return key


def build_settings(home: str | Path, provider_keys: Mapping[str, str] | None = None,
                   **overrides: Any) -> Settings:
    """Production settings rooted in ``home`` (the app's private files dir).
    ``overrides`` exist for tests; the app passes none."""
    root = Path(home).resolve()
    for sub in ("research", "imports", "backups", "state"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    unknown = set(provider_keys or {}) - set(PROVIDER_KEYS)
    if unknown:
        raise EmbeddedError(f"not a provider key setting: {', '.join(sorted(unknown))}")
    keys = {k: SecretStr(v) for k, v in (provider_keys or {}).items() if v and v.strip()}
    db = f"sqlite:///{root / 'thanos.db'}"
    values: dict[str, Any] = {
        "app_env": "production",
        "auth_mode": "enforced",
        "database_url": db,
        "memory_url": f"sqlite:///{root / 'memory.db'}",
        "secret_keys": SecretStr(_secret_keys(root)),
        "research_data_path": str(root / "research"),
        "quant_import_path": str(root / "imports"),
        "backup_path": str(root / "backups"),
        "web_state_path": str(root / "state" / "web.json"),
        "agent_state_path": str(root / "state" / "agents.json"),
        # No Docker on a phone: the engineering sandbox and the M16 gate say so.
        "sandbox_runtime": "disabled",
        # A phone: fewer parallel workers than a server.
        "workflow_concurrency": 2,
        "research_parallel": 2,
        "research_max_jobs": 1,
        # No paid search key on the phone: keyless providers, in this order.
        "web_search_providers": "duckduckgo,wikipedia,openalex",
        "web_search_per_hour": 60,
        # OpenAI has no server default base URL; a key on the phone needs one.
        "openai_base_url": "https://api.openai.com/v1",
        # Model lists the owner chooses in the app (Providers screen).
        "model_selection_path": str(root / "state" / "models.json"),
        **keys,
    }
    values.update(overrides)
    # _env_file=None: nothing on the device's filesystem outside home is read.
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def create_owner(settings: Settings, username: str, password: str) -> dict[str, Any]:
    """The first owner, exactly as ``python -m app.security.cli bootstrap-owner``
    does it: refused once any user exists, and audited."""
    from app.security.runtime import build_security

    rt = build_security(settings)
    try:
        if rt.store is None or rt.identity is None:
            raise EmbeddedError(f"security store not configured: {rt.error}")
        user = rt.identity.bootstrap_owner(username, password)
        rt.audit(actor="embedded", actor_type="operator", action="identity.bootstrap_owner",
                 resource=f"user:{user['id']}", decision="allow")
        return {"created": user["username"], "role": user["role"], "id": user["id"]}
    finally:
        _release(rt)


def local_session(settings: Settings, *, device: str = "phone",
                  client: str = "embedded") -> dict[str, Any]:
    """The embedded owner's session, minted without a typed password (WP0).

    On first use it bootstraps the sole owner (random, discarded password),
    then issues a session for it. The settings are the same enforced-auth
    production settings as a server: this removes only the typed password on a
    single-user phone, never the session. The token is returned to the caller
    and never written to a log."""
    from app.security.runtime import build_security

    rt = build_security(settings)
    try:
        if rt.store is None or rt.identity is None:
            raise EmbeddedError(f"security store not configured: {rt.error}")
        if not rt.identity.user_count():
            user = rt.identity.bootstrap_local_owner()
            rt.audit(actor="embedded", actor_type="operator",
                     action="identity.bootstrap_local_owner",
                     resource=f"user:{user['id']}", decision="allow")
        bundle = rt.identity.issue_local_session(device=device, client=client)
        rt.audit(actor="embedded", actor_type="operator", action="identity.local_session",
                 resource=f"session:{bundle['session_id']}", decision="allow")
        return bundle
    finally:
        _release(rt)


def _release(rt: Any) -> None:
    # A one-off security runtime: close its database connections now rather
    # than leaving them to the garbage collector.
    if rt.store is not None:
        rt.store.engine.dispose()


class EmbeddedServer:
    """The API, the worker and self-healing in this process. ``start`` returns
    once the socket listens or the start failed; ``status`` says which."""

    def __init__(self, settings: Settings, port: int, host: str = "127.0.0.1", *,
                 recover_dead_process: bool = False) -> None:
        if host not in ("127.0.0.1", "::1"):
            raise EmbeddedError("the embedded server listens on loopback only")
        self.settings = settings
        self.host = host
        self.port = port
        self.state = "stopped"
        self.error = ""
        # Pillar 1 (CP-044): True only for the first start in a new process,
        # when every step still leased in the database belongs to a process
        # Android killed. See WorkflowEngine.release_dead_process_leases.
        self.recover_dead_process = recover_dead_process
        self.recovered: dict[str, Any] | None = None
        self.workflows: Any = None
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._server: Any = None

    def start(self, timeout: float = 60.0) -> dict[str, Any]:
        if self.state in ("starting", "running"):
            return self.status()
        self.state, self.error = "starting", ""
        self._stop.clear()
        try:
            self._start(timeout)
        except Exception as exc:  # reported to the app, then the caller decides
            log.exception("embedded start failed")
            self.error = (str(exc) if isinstance(exc, EmbeddedError)
                          else f"{type(exc).__name__}: {exc}")[:500]
            self.state = "failed"
            self._halt()
        return self.status()

    def _start(self, timeout: float) -> None:
        import uvicorn

        from ai.workflows.worker import Worker
        from app.core.version import APP_VERSION
        from app.main import create_app
        from app.security.runtime import build_security
        from app.services.workflow_runtime import build_workflows, worker_capabilities

        settings = self.settings
        app = create_app(settings)
        caps = worker_capabilities(settings)
        runtime = build_workflows(settings, caps)
        if runtime is None:
            raise EmbeddedError("workflows are not configured")
        if caps.infinity is not None:
            # M25: programme admission reads the infinity.cycle ledger too.
            caps.infinity.workflows = runtime.engine
        security = build_security(settings)
        if security.agents is None:
            raise EmbeddedError("no security store: the worker cannot check agent permissions")
        security.agents.register_tasks(runtime.registry)
        runtime.engine.governor = security.agents
        if caps.infinity is not None:
            caps.infinity.governor = security.agents
        worker = Worker(runtime.engine, None, concurrency=settings.workflow_concurrency,
                        version=APP_VERSION)
        self.workflows = runtime
        if self.recover_dead_process:
            self.recovered = runtime.engine.release_dead_process_leases(worker.worker_id)
            if self.recovered["released"]:
                log.warning("resumed after a process restart: %s", self.recovered)

        config = uvicorn.Config(app, host=self.host, port=self.port, log_level="warning",
                                access_log=False, lifespan="off", server_header=False)
        self._server = uvicorn.Server(config)
        self._spawn("thanos-api", self._serve)
        self._spawn("thanos-worker", worker.run_forever, self._stop)
        if security.recovery is not None:
            self._spawn("thanos-heal", _self_heal, security, worker.worker_id, self._stop)
        if not _wait(lambda: self._server.started or not self._threads[0].is_alive(), timeout):
            raise EmbeddedError("the API did not start in time")
        if not self._server.started:
            where = f"{self.host}:{self.port}"
            raise EmbeddedError(self.error or f"the API could not listen on {where}")
        self.state = "running"

    def _serve(self) -> None:
        # uvicorn exits with SystemExit when it cannot bind; keep that in this
        # thread and report it through status() instead.
        try:
            self._server.run()
        except SystemExit as exc:
            self.error = f"the API could not listen on {self.host}:{self.port} (exit {exc.code})"

    def _spawn(self, name: str, target: Any, *args: Any) -> None:
        t = threading.Thread(target=target, args=args, name=name, daemon=True)
        t.start()
        self._threads.append(t)

    def _halt(self, timeout: float = 30.0) -> None:
        self._stop.set()
        if self._server is not None:
            self._server.should_exit = True
        for t in self._threads:
            t.join(timeout)
        self._threads = []
        self._server = None

    def stop(self, timeout: float = 30.0) -> dict[str, Any]:
        self._halt(timeout)
        if self.state != "failed":
            self.state = "stopped"
        return self.status()

    def status(self) -> dict[str, Any]:
        alive = [t.name for t in self._threads if t.is_alive()]
        if self.state == "running" and "thanos-api" not in alive:
            self.state, self.error = "failed", self.error or "the API thread stopped"
        out: dict[str, Any] = {"state": self.state, "host": self.host, "port": self.port,
                               "error": self.error, "threads": alive}
        if self.recovered is not None:
            out["recovered"] = dict(self.recovered)
        return out


def _wait(cond: Any, timeout: float) -> bool:
    done = threading.Event()
    for _ in range(int(timeout / 0.05) + 1):
        if cond():
            return True
        done.wait(0.05)
    return bool(cond())


def _self_heal(security: Any, worker_id: str, stop: threading.Event) -> None:
    while not stop.wait(60):
        try:
            security.recovery.run_due(f"worker:{worker_id}")
        except Exception:
            log.exception("self-healing pass failed")


def has_owner(settings: Settings) -> bool:
    from app.security.runtime import build_security

    rt = build_security(settings)
    try:
        if rt.identity is None:
            raise EmbeddedError(f"security store not configured: {rt.error}")
        return bool(rt.identity.user_count())
    finally:
        _release(rt)


def resources(home: str | os.PathLike[str]) -> dict[str, Any]:
    """Pillar 1: what this process and its data use, measured, never estimated.
    A value the platform does not expose is ``None``, not zero."""
    import shutil

    rss = None
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                rss = int(line.split()[1]) * 1024
                break
    except (OSError, ValueError):
        rss = None
    t = os.times()
    data = 0
    for root, _dirs, files in os.walk(home):
        for name in files:
            try:
                data += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    try:
        free = shutil.disk_usage(home).free
    except OSError:
        free = None
    return {"memory_bytes": rss, "cpu_seconds": round(t.user + t.system, 2),
            "threads": threading.active_count(), "data_bytes": data, "disk_free_bytes": free}


class Bridge:
    """The surface the Android app calls through Chaquopy: plain arguments in,
    JSON text out, and no exception crosses into Kotlin. Provider keys arrive
    as a JSON object and are never echoed back; only their names are."""

    def __init__(self) -> None:
        self._server: EmbeddedServer | None = None
        # One Bridge per Python process (``thanos_phone.bridge``): until a
        # start succeeds, this process has not run a worker, so any lease in
        # the database was held by a process that is gone.
        self._fresh_process = True
        self._home: str | None = None

    def start(self, home: str, port: int, provider_keys_json: str = "{}") -> str:
        import json

        try:
            keys = json.loads(provider_keys_json or "{}")
            if not isinstance(keys, dict) or not all(
                isinstance(v, str) for v in keys.values()
            ):
                raise EmbeddedError("provider keys must be a JSON object of strings")
            if self._server is not None:
                self._server.stop()
            settings = build_settings(home, keys)
            self._home = home
            self._server = EmbeddedServer(settings, int(port),
                                          recover_dead_process=self._fresh_process)
            out = self._server.start()
            if out["state"] == "running":
                self._fresh_process = False
                try:
                    out["resources"] = resources(home)
                except Exception:
                    log.exception("resource measurement failed")
            out["providers"] = sorted(k for k in keys if keys[k].strip())
        except Exception as exc:
            out = {"state": "failed", "host": "127.0.0.1", "port": int(port),
                   "error": _safe(exc), "threads": [], "providers": []}
        return json.dumps(out)

    def stop(self) -> str:
        import json

        if self._server is None:
            return json.dumps({"state": "stopped", "host": "127.0.0.1", "port": 0,
                               "error": "", "threads": []})
        return json.dumps(self._server.stop())

    def status(self) -> str:
        import json

        if self._server is None:
            return json.dumps({"state": "stopped", "host": "127.0.0.1", "port": 0,
                               "error": "", "threads": []})
        out = self._server.status()
        if self._home is not None:
            try:
                out["resources"] = resources(self._home)
            except Exception:
                log.exception("resource measurement failed")
        return json.dumps(out)

    def has_owner(self, home: str) -> str:
        import json

        try:
            return json.dumps({"ok": True, "owner": has_owner(build_settings(home))})
        except Exception as exc:
            return json.dumps({"ok": False, "code": "error", "message": _safe(exc)})

    def create_owner(self, home: str, username: str, password: str) -> str:
        import json

        from app.security.identity import IdentityError

        try:
            made = create_owner(build_settings(home), username, password)
            return json.dumps({"ok": True, "username": made["created"]})
        except IdentityError as exc:
            return json.dumps({"ok": False, "code": exc.code, "message": exc.message})
        except Exception as exc:
            return json.dumps({"ok": False, "code": "error", "message": _safe(exc)})

    def local_session(self, home: str) -> str:
        """WP0: the owner's session for the embedded app, with no typed password.
        The token is returned once; it is never logged. Any failure (including an
        MFA-protected owner) comes back as ``ok: false`` with a code."""
        import json

        from app.security.identity import IdentityError

        try:
            bundle = local_session(build_settings(home))
            return json.dumps({
                "ok": True,
                "token": bundle["token"],
                "username": bundle["user"]["username"],
                "session_id": bundle["session_id"],
                "expires_at": bundle["expires_at"],
            })
        except IdentityError as exc:
            return json.dumps({"ok": False, "code": exc.code, "message": exc.message})
        except Exception as exc:
            return json.dumps({"ok": False, "code": "error", "message": _safe(exc)})


    # Pillar 1 (CP-044): the owner's copy of everything under ``home``.
    def _quiet(self) -> None:
        if self._server is not None and self._server.status()["state"] in ("starting",
                                                                         "running"):
            raise EmbeddedError("stop THANOS first: data is exported and imported only "
                                "while the backend is stopped")

    def export_data(self, home: str, dest: str, passphrase: str) -> str:
        import json

        from app.core.version import APP_VERSION
        from app.phone_data import PhoneDataError, export_data

        try:
            self._quiet()
            return json.dumps(export_data(home, dest, passphrase, app_version=APP_VERSION))
        except PhoneDataError as exc:
            return json.dumps({"ok": False, "code": exc.code, "message": exc.message})
        except EmbeddedError as exc:
            return json.dumps({"ok": False, "code": "backend_running", "message": str(exc)})
        except Exception as exc:
            return json.dumps({"ok": False, "code": "error", "message": _safe(exc)})

    def import_data(self, home: str, src: str, passphrase: str) -> str:
        import json

        from app.phone_data import PhoneDataError, import_data

        try:
            self._quiet()
            return json.dumps(import_data(home, src, passphrase))
        except PhoneDataError as exc:
            return json.dumps({"ok": False, "code": exc.code, "message": exc.message})
        except EmbeddedError as exc:
            return json.dumps({"ok": False, "code": "backend_running", "message": str(exc)})
        except Exception as exc:
            return json.dumps({"ok": False, "code": "error", "message": _safe(exc)})


def _safe(exc: Exception) -> str:
    """An error for the app's screen. Settings errors can quote input, so a
    message from a SecretStr-bearing validation is reduced to its type."""
    if isinstance(exc, EmbeddedError):
        return str(exc)[:500]
    text = str(exc)
    if "api_key" in text.lower():
        return f"{type(exc).__name__}: invalid provider key setting"
    return f"{type(exc).__name__}: {text}"[:500]
