"""THANOS Infinity API: ``/api/v1/infinity``.

Discovery cycles, the scientific knowledge graph and meta-research. Reads
need ``research:read``. Starting a cycle and recording an allocation
recommendation need ``research:write``; a cycle runs in the Phase 10 worker
(workflow ``infinity.cycle``). Nothing here needs a model provider, places
orders, or changes any policy or permission.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.workflows.engine import EngineError
from app.api.v1.workflows import _trusted
from app.core.errors import AppError
from app.services.infinity_runtime import InfinityRuntime, ensure_workflows
from research.amqi_x.knowledge import KnowledgeError
from research.infinity import hypothesis as hy
from research.infinity.graph import EPISTEMIC, GraphError, KnowledgeGraph
from research.infinity.meta import METHODS, MetaResearch

router = APIRouter(prefix="/infinity")
CONTROL = "THANOS Infinity cycles are"
SOURCE = "infinity."


@contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except (KnowledgeError, GraphError) as exc:
        raise AppError("infinity_rejected", str(exc), 409) from exc
    except ValueError as exc:
        raise AppError("invalid_request", str(exc), 400) from exc
    except EngineError as exc:
        raise AppError(exc.code, exc.message, exc.status_code, exc.details or None) from exc


def _rt(request: Request) -> InfinityRuntime:
    rt = getattr(request.app.state, "infinity", None)
    if rt is None:
        raise AppError(
            "infinity_not_configured",
            "THANOS Infinity uses the AMQI X store; set THANOS_RESEARCH_DATA_PATH.",
            503,
        )
    return rt


def _mine(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in records if r["source"].startswith(SOURCE)]


class CycleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    datasets: list[str] = Field(min_length=1, max_length=6)
    max_questions: int = Field(default=4, ge=1, le=12)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


class AllocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_seconds: float = Field(gt=0, le=24 * 3600)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


@router.get("/status")
def status(request: Request) -> dict[str, Any]:
    rt = getattr(request.app.state, "infinity", None)
    out: dict[str, Any] = {
        "configured": rt is not None,
        "evidence_levels": hy.EVIDENCE_LEVELS,
        "evidence_levels_note": (
            "the source directive was truncated after LEVEL 2; higher levels are not defined"
        ),
        "classifications": list(hy.CLASSIFICATIONS),
        "epistemic_statuses": list(EPISTEMIC),
        "methods": {
            m.id: {
                "version": m.version,
                "family": m.family,
                "description": m.description,
                "tunable": list(m.tunable),
                "protected": list(m.protected),
            }
            for m in METHODS.values()
        },
        "never_assigned_by_a_cycle": ["robust_under_stress", "economically_relevant"],
    }
    if rt is not None:
        out["cycle_seconds"] = rt.cycle_seconds
        out["max_rows"] = rt.max_rows
        out["graph"] = KnowledgeGraph(rt.store).summary()
    return out


@router.post("/cycles", status_code=202)
def start_cycle(request: Request, body: CycleIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        rt.resolve(body.datasets)  # refuse unknown datasets before queueing
    wf = getattr(request.app.state, "workflows", None)
    if wf is None:
        raise AppError(
            "workflows_not_configured",
            "Infinity cycles execute in the Phase 10 worker; set THANOS_WORKFLOW_URL or "
            "THANOS_DATABASE_URL and run the worker.",
            503,
        )
    # The same request within one minute is the same cycle (double submit).
    minute = int(time.time() // 60)
    key = f"infinity:{','.join(body.datasets)}:{body.max_questions}:{body.seed}:{minute}"
    with _guard():
        ensure_workflows(wf.engine)
        ex, created = wf.engine.start(
            "infinity.cycle",
            {"datasets": body.datasets, "max_questions": body.max_questions, "seed": body.seed},
            idempotency_key=key[:200],
            actor=f"infinity@{actor}",
        )
    wf.kick()
    return {"created": created, "workflow_run_id": ex["id"], "status": ex["status"]}


@router.get("/cycles")
def cycles(request: Request, limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    rt = _rt(request)
    reps = _mine(rt.store.records(kind="report", limit=500))[:limit]
    return {
        "cycles": [
            {"record_id": r["record_id"], "created_at": r["created_at"], **r["payload"]}
            for r in reps
        ]
    }


@router.get("/questions")
def questions(request: Request, limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
    rt = _rt(request)
    rows = _mine(rt.store.records(kind="research_question", limit=limit))
    return {"questions": [{"record_id": r["record_id"], **r["payload"]} for r in rows]}


@router.get("/hypotheses")
def hypotheses(
    request: Request,
    classification: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    rt = _rt(request)
    if classification and classification not in hy.CLASSIFICATIONS:
        raise AppError("invalid_request", f"use one of {list(hy.CLASSIFICATIONS)}", 400)
    out = []
    for r in _mine(rt.store.records(kind="hypothesis", limit=500)):
        h = r["payload"]["hypothesis"]
        if classification and classification not in h["classifications"]:
            continue
        out.append({"record_id": r["record_id"], **h})
        if len(out) >= limit:
            break
    return {"hypotheses": out}


@router.get("/records/{record_id}")
def record(
    request: Request, record_id: str, depth: int = Query(default=1, ge=0, le=4)
) -> dict[str, Any]:
    rt = _rt(request)
    r = rt.store.get(record_id)
    if r is None:
        raise AppError("unknown_record", f"no record {record_id}", 404)
    g = KnowledgeGraph(rt.store)
    return {
        "record": r,
        "verified": rt.store.verify(record_id),
        "neighbourhood": g.neighbourhood(record_id, depth=depth),
    }


@router.get("/search")
def search(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    kind: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    rt = _rt(request)
    return {"results": KnowledgeGraph(rt.store).search(q, kind=kind, limit=limit)}


@router.get("/contradictions")
def contradictions(
    request: Request, limit: int = Query(default=50, ge=1, le=200)
) -> dict[str, Any]:
    rt = _rt(request)
    rows = KnowledgeGraph(rt.store).contradictions(limit=limit)
    return {"contradictions": [{"record_id": r["record_id"], **r["payload"]} for r in rows]}


@router.get("/as-of")
def as_of(
    request: Request,
    t: float = Query(gt=0),
    kind: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    rt = _rt(request)
    return KnowledgeGraph(rt.store).as_of(t, kind=kind, limit=limit)


@router.get("/meta/performance")
def meta_performance(request: Request) -> dict[str, Any]:
    rt = _rt(request)
    m = MetaResearch(rt.store)
    return {
        **m.performance(),
        "active_parameters": {name: m.active(name) for name in METHODS},
    }


@router.post("/meta/allocation")
def meta_allocation(request: Request, body: AllocationIn) -> dict[str, Any]:
    _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        return MetaResearch(rt.store).allocate(body.budget_seconds, seed=body.seed)
