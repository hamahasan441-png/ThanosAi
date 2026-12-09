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
from app.services.workflow_runtime import build_workflows, worker_capabilities

log = logging.getLogger("thanos.workers")


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    runtime = build_workflows(settings, worker_capabilities(settings))
    if runtime is None:
        log.error("workflows are not configured: set THANOS_WORKFLOW_URL or THANOS_DATABASE_URL")
        return 2
    runtime.engine.store.ping()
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
    worker.run_forever(stop)
    return 0


if __name__ == "__main__":
    sys.exit(main())
