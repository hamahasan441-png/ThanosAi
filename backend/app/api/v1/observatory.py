"""Infinity M17: the Live Cognition Observatory. ``/api/v1/observatory``.

Read-only. ``/snapshot`` is the state now (workers with their heartbeat age,
active runs, knowledge activity in the last hour); ``/feed`` pages through
what happened after a cursor; ``/stream`` sends the same items as
Server-Sent Events while they happen, with a heartbeat carrying the server
time, and ends after a bounded time so the client reconnects with its
cursor (``Last-Event-ID``). All three need ``research:read``; workflow items
and worker state are included only when the caller also holds
``workflow:read``. Nothing here starts, changes or decides anything.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.core.errors import AppError
from app.services.observatory import LANES, Cursor, Observatory, ObservatoryError, StreamGate, sse

router = APIRouter(prefix="/observatory")
POLL_S = 1.0
HEARTBEAT_S = 15.0
SNAPSHOT_S = 10.0


def _observatory(request: Request) -> Observatory:
    wf = getattr(request.app.state, "workflows", None)
    inf = getattr(request.app.state, "infinity", None)
    return Observatory(
        workflow_store=wf.engine.store if wf is not None else None,
        knowledge_engine=inf.store.engine if inf is not None else None,
    )


def _may_read_workflows(request: Request) -> bool:
    principal = getattr(request.state, "principal", None)
    return principal is None or principal.can("workflow:read")


def _who(request: Request) -> str:
    principal = getattr(request.state, "principal", None)
    if principal is not None and principal.kind not in ("insecure_dev", "anonymous"):
        return str(principal.id)
    return f"client:{request.client.host if request.client else 'unknown'}"


def _gate(request: Request) -> StreamGate:
    gate = getattr(request.app.state, "observatory_gate", None)
    if gate is None:
        st = request.app.state.settings
        gate = StreamGate(total=st.observatory_max_streams,
                          per_principal=st.observatory_streams_per_principal,
                          stale_s=st.observatory_stream_seconds + 60)
        request.app.state.observatory_gate = gate
    return gate


def _cursor(text: str | None) -> Cursor | None:
    if not text:
        return None
    try:
        return Cursor.decode(text)
    except ObservatoryError as exc:
        raise AppError(exc.code, str(exc), exc.status) from exc


def _lanes(text: str | None) -> list[str] | None:
    if not text:
        return None
    return [x.strip() for x in text.split(",") if x.strip()]


def _call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except ObservatoryError as exc:
        raise AppError(exc.code, str(exc), exc.status) from exc


@router.get("/snapshot")
def snapshot(request: Request) -> dict[str, Any]:
    obs = _observatory(request)
    out = _call(obs.snapshot, include_workflow=_may_read_workflows(request))
    out["streams_open"] = _gate(request).open()
    return out


@router.get("/feed")
def feed(
    request: Request,
    cursor: str | None = Query(default=None, max_length=512),
    limit: int = Query(default=100, ge=1, le=200),
    backfill: int = Query(default=50, ge=0, le=200),
    lanes: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    return _call(_observatory(request).feed, _cursor(cursor),
                 include_workflow=_may_read_workflows(request), limit=limit,
                 backfill=backfill, lanes=_lanes(lanes))


@router.get("/stream")
async def stream(
    request: Request,
    cursor: str | None = Query(default=None, max_length=512),
    backfill: int = Query(default=30, ge=0, le=200),
    lanes: str | None = Query(default=None, max_length=80),
    max_seconds: int | None = Query(default=None, ge=1, le=3600),
) -> StreamingResponse:
    """Server-Sent Events: ``observation`` (one item, ``id`` = resume cursor),
    ``snapshot``, ``heartbeat`` (server time) and ``end`` (reconnect)."""
    settings = request.app.state.settings
    limit_s = min(max_seconds or settings.observatory_stream_seconds,
                  settings.observatory_stream_seconds)
    resume = request.headers.get("last-event-id") or cursor
    start = _cursor(resume)
    wanted = _lanes(lanes)
    bad = set(wanted or ()) - set(LANES)
    if bad:
        raise AppError("bad_lane", f"unknown lanes {sorted(bad)}; use {list(LANES)}", 400)
    include_wf = _may_read_workflows(request)
    obs = _observatory(request)
    gate = _gate(request)
    slot = _call(gate.acquire, _who(request))

    async def frames() -> AsyncIterator[str]:
        try:
            loop_start = time.monotonic()
            first = await run_in_threadpool(
                obs.feed, start, include_workflow=include_wf, backfill=backfill, lanes=wanted)
            cur = first["cursor"]
            yield "retry: 3000\n\n"
            yield sse("hello", {"server_time": first["server_time"], "cursor": cur,
                                "sources": first["sources"], "settle_s": first["settle_s"],
                                "lanes": wanted or list(LANES), "max_seconds": limit_s})
            for item in first["items"]:
                yield sse("observation", item, item["cursor"])
            snap = await run_in_threadpool(obs.snapshot, include_workflow=include_wf)
            yield sse("snapshot", snap)
            last_sent = last_snap = time.monotonic()
            while True:
                now = time.monotonic()
                if now - loop_start >= limit_s:
                    yield sse("end", {"reason": "max_duration", "cursor": cur,
                                      "server_time": time.time()})
                    return
                if await request.is_disconnected():
                    return
                page = await run_in_threadpool(
                    obs.feed, Cursor.decode(cur), include_workflow=include_wf, lanes=wanted)
                cur = page["cursor"]
                for item in page["items"]:
                    yield sse("observation", item, item["cursor"])
                    last_sent = time.monotonic()
                if time.monotonic() - last_snap >= SNAPSHOT_S:
                    snap = await run_in_threadpool(obs.snapshot, include_workflow=include_wf)
                    yield sse("snapshot", snap)
                    last_snap = last_sent = time.monotonic()
                elif time.monotonic() - last_sent >= HEARTBEAT_S:
                    yield sse("heartbeat", {"server_time": time.time(), "cursor": cur})
                    last_sent = time.monotonic()
                if not page.get("more"):
                    await asyncio.sleep(POLL_S)
        except ObservatoryError as exc:
            yield sse("error", {"code": exc.code, "message": str(exc)})
        finally:
            gate.release(slot)

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        # The security middleware adds cache-control: no-store to every response.
        headers={"x-accel-buffering": "no"},
        background=BackgroundTask(gate.release, slot),
    )
