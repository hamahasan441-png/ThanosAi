"""Workflow worker entry point: ``python -m app.workers.main``.

Runs task steps, the outbox relay, the scheduler and reconciliation. Any
number of workers may run against the same database. The worker refuses to
start when workflows are not configured, and settings validation still
refuses live trading before anything else happens.
"""

from __future__ import annotations

import logging
import signal
import sys
import threading

from ai.workflows.queue import RedisStreamQueue
from ai.workflows.worker import Worker
from app.config.settings import get_settings
from app.core.logging import configure_logging
from app.core.version import APP_VERSION
from app.security.runtime import build_security
from app.services.workflow_runtime import build_workflows, worker_capabilities

log = logging.getLogger("thanos.workers")


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    caps = worker_capabilities(settings)
    runtime = build_workflows(settings, caps)
    if runtime is None:
        log.error("workflows are not configured: set THANOS_WORKFLOW_URL or THANOS_DATABASE_URL")
        return 2
    runtime.engine.store.ping()
    if caps.infinity is not None:
        # M25: programme admission reads the infinity.cycle ledger too.
        caps.infinity.workflows = runtime.engine
    # Phase 14: every claim is checked against the agent permission registry.
    # Without a security store the worker refuses to run when auth is enforced.
    security = build_security(settings)
    if security.agents is not None:
        security.agents.register_tasks(runtime.registry)
        runtime.engine.governor = security.agents
        if caps.infinity is not None:
            # Infinity M12 council roles are checked by the same registry.
            caps.infinity.governor = security.agents
    elif settings.auth_mode == "enforced":
        log.error("no security database: the worker cannot check agent permissions; refusing")
        return 2
    queue = RedisStreamQueue.from_url(settings.redis_url) if settings.redis_url else None
    if queue is None:
        log.warning("THANOS_REDIS_URL is not set; the worker reads the outbox table directly")
    worker = Worker(
        runtime.engine,
        queue,
        concurrency=settings.workflow_concurrency,
        version=APP_VERSION,
    )
    stop = threading.Event()

    def _stop(signum: int, _frame: object) -> None:
        log.info("signal %s: finishing running steps", signum)
        stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    if security.recovery is not None:
        healer = threading.Thread(
            target=_self_heal, args=(security, worker.worker_id, stop), daemon=True
        )
        healer.start()
    worker.run_forever(stop)
    return 0


def _self_heal(security: object, worker_id: str, stop: threading.Event) -> None:
    """Allowlisted automatic recovery actions (audit verify, retention of
    replay records, journal and backup verification) on their periods."""
    while not stop.wait(60):
        try:
            security.recovery.run_due(f"worker:{worker_id}")  # type: ignore[attr-defined]
        except Exception:
            log.exception("self-healing pass failed")


if __name__ == "__main__":
    sys.exit(main())
