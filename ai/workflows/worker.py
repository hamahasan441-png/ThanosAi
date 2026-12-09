"""Workflow worker loop.

One worker process runs: the outbox relay (database -> Redis), the consumer
(Redis -> handlers), task execution in a bounded thread pool, the scheduler
tick, reconciliation and its own heartbeat. Several workers may run at once;
every handler is a compare-and-swap on the database, so duplicates are safe.

Without Redis, or while Redis is unreachable, the worker takes messages
straight from the outbox table ("direct" mode) and records a
``system.health.degraded`` event. Polling is bounded with backoff.
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ai.workflows.engine import Claim, EngineError, WorkflowEngine
from ai.workflows.queue import (
    MAX_DELIVERIES,
    Message,
    QueueUnavailable,
    RedisStreamQueue,
    relay,
)
from ai.workflows.retries import Failure, classify
from ai.workflows.scheduler import Scheduler

log = logging.getLogger("thanos.workflows.worker")


class Worker:
    def __init__(
        self,
        engine: WorkflowEngine,
        queue: RedisStreamQueue | None,
        *,
        worker_id: str | None = None,
        concurrency: int = 4,
        version: str = "",
        block_ms: int = 2000,
        reconcile_every_s: float = 15.0,
        schedule_every_s: float = 5.0,
        heartbeat_every_s: float = 10.0,
        reclaim_idle_ms: int = 60_000,
    ) -> None:
        self.engine = engine
        self.scheduler = Scheduler(engine)
        self.queue = queue
        self.worker_id = (
            worker_id or f"{socket.gethostname()[:40]}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        )
        self.concurrency = max(1, concurrency)
        self.version = version
        self.block_ms = block_ms
        self.reconcile_every_s = reconcile_every_s
        self.schedule_every_s = schedule_every_s
        self.heartbeat_every_s = heartbeat_every_s
        self.reclaim_idle_ms = reclaim_idle_ms
        self.pool = ThreadPoolExecutor(self.concurrency, thread_name_prefix="wf-task")
        self.active: dict[str, Claim] = {}
        self.orphaned = 0  # task threads that outlived their timeout
        self._lock = threading.Lock()
        self._relay_lock = threading.Lock()
        self._redis_ok = queue is not None
        self._redis_retry_at = 0.0
        self._redis_backoff = 5.0
        self._idle_sleep = 0.2
        self._last: dict[str, float] = {}

    # ------------------------------------------------------------- lifecycle
    @property
    def mode(self) -> str:
        return "redis" if self._redis_ok else "direct"

    def start(self) -> None:
        if self.queue is not None:
            try:
                self.queue.ensure_group()
            except QueueUnavailable as exc:
                self._degrade(str(exc))
        self.engine.register_worker(
            self.worker_id,
            socket.gethostname(),
            os.getpid(),
            self.concurrency,
            self.mode,
            self.version,
        )

    def run_forever(self, stop: threading.Event, grace_s: float = 30.0) -> None:
        self.start()
        log.info("worker %s started in %s mode", self.worker_id, self.mode)
        try:
            while not stop.is_set():
                try:
                    handled = self.tick()
                except Exception:  # keep the loop alive; the database is authoritative
                    log.exception("worker tick failed")
                    handled = 0
                    stop.wait(min(self._idle_sleep * 4, 5.0))
                if handled == 0 and not self._redis_ok:
                    stop.wait(self._idle_sleep)
                    self._idle_sleep = min(self._idle_sleep * 2, 2.0)
                elif handled:
                    self._idle_sleep = 0.2
        finally:
            self.shutdown(grace_s)

    def shutdown(self, grace_s: float) -> None:
        deadline = time.monotonic() + grace_s
        while self.active and time.monotonic() < deadline:
            time.sleep(0.1)
        self.pool.shutdown(wait=False, cancel_futures=True)
        try:
            self.engine.stop_worker(self.worker_id)
        except Exception:
            log.exception("could not record worker stop")
        # Steps still running keep their lease until it expires; another
        # worker's reconciliation then applies the retry or uncertain rule.

    def _due(self, name: str, every: float) -> bool:
        now = time.monotonic()
        if now - self._last.get(name, -1e9) >= every:
            self._last[name] = now
            return True
        return False

    # ------------------------------------------------------------------ tick
    def free(self) -> int:
        with self._lock:
            return max(0, self.concurrency - len(self.active) - self.orphaned)

    def tick(self, block_ms: int | None = None) -> int:
        if self._due("heartbeat", self.heartbeat_every_s):
            self.engine.heartbeat(self.worker_id, len(self.active), self.mode)
        if self._due("schedule", self.schedule_every_s):
            self.scheduler.tick(self.worker_id)
        if self._due("reconcile", self.reconcile_every_s):
            self.engine.reconcile(self.worker_id)
            if self._redis_ok:
                self._reclaim()
        if (
            self.queue is not None
            and not self._redis_ok
            and time.monotonic() >= self._redis_retry_at
        ):
            self._try_restore()
        if self._redis_ok:
            return self._tick_redis(self.block_ms if block_ms is None else block_ms)
        return self._tick_direct()

    def _tick_redis(self, block_ms: int) -> int:
        assert self.queue is not None
        try:
            self._relay()
            free = self.free()
            if free == 0:
                time.sleep(min(block_ms, 200) / 1000)
                return 0
            messages = self.queue.read(self.worker_id, free, block_ms)
        except QueueUnavailable as exc:
            self._degrade(str(exc))
            return 0
        for msg in messages:
            self._consume(msg)
        return len(messages)

    def _relay(self) -> None:
        """Publish unpublished outbox rows. Serialized per process; a row
        published twice by two processes is a duplicate message, which every
        handler tolerates."""
        assert self.queue is not None
        with self._relay_lock:
            relay(self.engine, self.queue)

    def _consume(self, msg: Message) -> None:
        assert self.queue is not None
        try:
            self._handle(msg.kind, msg.ref)
        except EngineError as exc:
            log.warning("message %s %s refused: %s", msg.kind, msg.ref, exc.code)
        except Exception:
            # Not acknowledged: XAUTOCLAIM redelivers it, and after
            # MAX_DELIVERIES it goes to the dead-letter table.
            log.exception("message %s %s failed", msg.kind, msg.ref)
            return
        try:
            self.queue.ack(msg.id)
        except QueueUnavailable as exc:
            self._degrade(str(exc))

    def _reclaim(self) -> None:
        assert self.queue is not None
        try:
            for msg in self.queue.reclaim(self.worker_id, self.reclaim_idle_ms):
                if msg.deliveries > MAX_DELIVERIES:
                    self.engine.dead_letter(
                        "redis",
                        msg.id,
                        msg.kind,
                        msg.ref,
                        f"delivered {msg.deliveries} times without acknowledgement",
                        msg.deliveries,
                    )
                    self.queue.ack(msg.id)
                elif self.free() > 0:
                    self._consume(msg)
        except QueueUnavailable as exc:
            self._degrade(str(exc))

    def _tick_direct(self) -> int:
        free = self.free()
        if free == 0:
            return 0
        taken = self.engine.claim_outbox(free, self.worker_id)
        for _oid, kind, ref in taken:
            try:
                self._handle(kind, ref)
            except EngineError as exc:
                log.warning("message %s %s refused: %s", kind, ref, exc.code)
        return len(taken)

    def _degrade(self, reason: str) -> None:
        if self._redis_ok:
            log.warning("redis unavailable (%s); falling back to direct database mode", reason)
            try:
                self.engine.publish_system(
                    "system.health.degraded",
                    {"component": "redis", "reason": reason[:200], "worker_id": self.worker_id},
                    source=f"worker:{self.worker_id}",
                )
            except EngineError:
                log.exception("could not record the degradation event")
        self._redis_ok = False
        self._redis_retry_at = time.monotonic() + self._redis_backoff
        self._redis_backoff = min(self._redis_backoff * 2, 60.0)

    def _try_restore(self) -> None:
        assert self.queue is not None
        try:
            self.queue.ping()
            self.queue.ensure_group()
        except QueueUnavailable:
            self._redis_retry_at = time.monotonic() + self._redis_backoff
            self._redis_backoff = min(self._redis_backoff * 2, 60.0)
            return
        log.info("redis is reachable again; leaving direct mode")
        self._redis_ok = True
        self._redis_backoff = 5.0

    # ------------------------------------------------------------- execution
    def _handle(self, kind: str, ref: str) -> None:
        claim = self.engine.handle(kind, ref, self.worker_id)
        if claim is not None:
            with self._lock:
                self.active[claim.row_id] = claim
            self.pool.submit(self._run, claim)

    def _run(self, claim: Claim) -> None:
        try:
            self._execute(claim)
        except Exception:
            log.exception("step %s could not be finished; its lease will expire", claim.row_id)
        finally:
            with self._lock:
                self.active.pop(claim.row_id, None)
        if self._redis_ok:
            # Publish the follow-up advance now instead of after the next
            # blocking read; the reader may be parked for block_ms.
            try:
                self._relay()
            except QueueUnavailable:
                pass  # the main loop degrades on its next call

    def _execute(self, claim: Claim) -> None:
        box: dict[str, Any] = {}

        def call() -> None:
            try:
                if claim.poll and claim.task.poll is not None:
                    assert claim.ctx.external_ref is not None
                    box["result"] = claim.task.poll(claim.ctx, claim.inputs, claim.ctx.external_ref)
                else:
                    box["result"] = claim.task.run(claim.ctx, claim.inputs)
            except BaseException as exc:  # noqa: BLE001 - every failure is classified
                box["error"] = exc

        thread = threading.Thread(target=call, name=f"wf-call-{claim.step_id}", daemon=True)
        thread.start()
        deadline = time.monotonic() + claim.call_timeout_s
        renew = max(1.0, self.engine.lease_s / 3)
        while thread.is_alive():
            left = deadline - time.monotonic()
            if left <= 0:
                break
            thread.join(min(renew, left))
            if thread.is_alive() and not self.engine.extend_lease(claim):
                # Cancelled or taken over; the result will be discarded.
                break
        if thread.is_alive():
            # Python threads cannot be killed. The call keeps its slot until
            # it returns, so a stuck task cannot multiply.
            with self._lock:
                self.orphaned += 1
            threading.Thread(target=self._reap, args=(thread,), daemon=True).start()
            self.engine.finish(claim, timed_out=True)
            return
        if "error" in box:
            exc = box["error"]
            failure: Failure = classify(exc)
            self.engine.finish(claim, failure=failure)
            return
        self.engine.finish(claim, result=box.get("result"))

    def _reap(self, thread: threading.Thread) -> None:
        thread.join()
        with self._lock:
            self.orphaned -= 1

    def drain(self, timeout_s: float = 30.0) -> bool:
        """Wait until no step is running (tests and shutdown)."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            with self._lock:
                if not self.active:
                    return True
            time.sleep(0.02)
        return False
