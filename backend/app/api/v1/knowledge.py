"""Market-science knowledge API (master prompt sections 3, 4, 10).

* ``/knowledge/catalog``      the versioned nine-domain market-science system;
* ``/knowledge/documents``    append-only, versioned, point-in-time documents;
* ``/knowledge/contradictions`` and ``/knowledge/outdated``;
* ``/knowledge/fundamentals/available``  the point-in-time gate for macro data.

The catalogue and the fundamentals gate are pure. Document storage needs
``THANOS_KNOWLEDGE_PATH``; without it those routes answer 503 and never
pretend to have stored anything.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Body, Query, Request

from app.core.errors import AppError
from research.knowledge import catalog as kc
from research.knowledge import fundamentals
from research.knowledge.documents import KnowledgeBase, KnowledgeBaseError

router = APIRouter(prefix="/knowledge")


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except KnowledgeBaseError as exc:
        raise AppError(exc.code, exc.message, exc.status_code) from exc
    except fundamentals.FundamentalError as exc:
        raise AppError(exc.code, exc.message, 400) from exc
    except KeyError as exc:
        raise AppError("invalid_request", str(exc), 400) from exc


def _kb(request: Request) -> KnowledgeBase:
    rt = getattr(request.app.state, "knowledge", None)
    base = getattr(rt, "base", None)
    if base is None:
        raise AppError(
            "knowledge_not_configured",
            "Document storage needs THANOS_KNOWLEDGE_PATH (a JSON-lines file path).",
            503,
        )
    return base


def _actor(request: Request) -> str:
    principal = getattr(request.state, "principal", None)
    actor = str(getattr(principal, "id", "") or "api")[:80]
    return actor or "api"


@router.get("/catalog")
def get_catalog(
    domain: str | None = Query(default=None),
    data_source: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    with _errors():
        body = kc.catalog(domain, data_source=data_source, status=status)
    body["catalog_hash"] = kc.catalog_hash()
    return body


@router.get("/catalog/{entry_id}")
def get_catalog_entry(entry_id: str) -> dict[str, Any]:
    found = kc.entry(entry_id)
    if found is None:
        raise AppError("unknown_entry", f"no catalogue entry {entry_id!r}", 404)
    return {"version": kc.CATALOG_VERSION, "entry": found}


@router.get("/documents")
def list_documents(
    request: Request,
    as_of: float | None = Query(default=None, description="epoch seconds; point-in-time cut"),
    domain: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    evidence_quality: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=400),
    include_outdated: bool = Query(default=True),
    include_superseded: bool = Query(default=True),
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    kb = _kb(request)
    with _errors():
        return kb.query(
            as_of=as_of,
            domain=domain,
            kind=kind,
            evidence_quality=evidence_quality,
            text=q,
            include_outdated=include_outdated,
            include_superseded=include_superseded,
            limit=limit,
        )


@router.post("/documents")
def add_document(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    kb = _kb(request)
    with _errors():
        record = kb.append(payload, actor=_actor(request))
        found = kb.contradictions(as_of=record["available_at"], doc_id=record["doc_id"])
    return {
        "document": record,
        "contradictions": found["contradictions"],
        "stored": True,
        "notice": "append-only: a correction is a new version with the same doc_id",
    }


@router.get("/documents/{doc_id}")
def get_document(
    request: Request,
    doc_id: str,
    as_of: float | None = Query(default=None, description="epoch seconds; point-in-time cut"),
) -> dict[str, Any]:
    kb = _kb(request)
    with _errors():
        doc = kb.get(doc_id, as_of=as_of)
        versions = len(kb.history(doc_id))
    if doc is None:
        raise AppError(
            "unknown_document",
            f"no version of {doc_id!r} was available at the requested time",
            404,
        )
    return {"document": doc, "versions": versions}


@router.get("/documents/{doc_id}/history")
def document_history(request: Request, doc_id: str) -> dict[str, Any]:
    kb = _kb(request)
    with _errors():
        rows = kb.history(doc_id)
    if not rows:
        raise AppError("unknown_document", f"no document {doc_id!r}", 404)
    return {"doc_id": doc_id.strip().lower(), "versions": rows, "count": len(rows)}


@router.get("/contradictions")
def contradictions(
    request: Request,
    as_of: float | None = Query(default=None),
    doc_id: str | None = Query(default=None),
) -> dict[str, Any]:
    kb = _kb(request)
    with _errors():
        return kb.contradictions(as_of=as_of, doc_id=doc_id)


@router.get("/outdated")
def outdated(
    request: Request,
    as_of: float | None = Query(default=None),
) -> dict[str, Any]:
    kb = _kb(request)
    with _errors():
        return kb.outdated(as_of=as_of)


@router.post("/fundamentals/available")
def fundamentals_available(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not isinstance(payload, dict) or set(payload) - {"observations", "decision_time"}:
        raise AppError(
            "invalid_request",
            "body must be {observations, decision_time} with no other fields",
            400,
        )
    observations = payload.get("observations")
    if not isinstance(observations, list):
        raise AppError("invalid_request", "observations must be a list", 400)
    if payload.get("decision_time") is None:
        raise AppError("invalid_request", "decision_time is required", 400)
    with _errors():
        return fundamentals.point_in_time(observations, payload["decision_time"])
