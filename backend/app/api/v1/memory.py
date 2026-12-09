from typing import Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.memory.engine import MemoryEngine, MemoryError
from ai.memory.rag import prepare_rag
from app.core.errors import AppError
from app.services.ai_gateway import complete_chat

router = APIRouter(prefix="/memory")


class MemoryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str = Field(min_length=1, max_length=80)
    kind: Literal[
        "episodic",
        "semantic",
        "procedural",
        "working",
        "project",
        "user",
        "scientific",
        "coding",
    ]
    text: str = Field(min_length=1, max_length=8000)
    trust: Literal["explicit", "inferred", "temporary", "external", "agent"] = "explicit"
    project_id: str | None = Field(default=None, max_length=80)
    fact_key: str | None = Field(default=None, max_length=120)
    confidence: float = Field(default=0.5, ge=0, le=1)
    importance: float = Field(default=0.5, ge=0, le=1)
    verification: Literal["untested", "under_investigation"] = "untested"
    retention: str = Field(default="durable", max_length=32)
    expires_at: str | None = Field(default=None, max_length=40)
    tags: str = Field(default="", max_length=400)
    source_revision: str | None = Field(default=None, max_length=64)
    sensitive: bool = False


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str = Field(min_length=1, max_length=80)
    query: str = Field(min_length=1, max_length=2000)
    project_id: str | None = None
    include_user: bool = False
    kind: str | None = None
    profile: Literal[
        "fast_chat",
        "deep_research",
        "coding",
        "agent",
        "scientific",
        "quant",
        "preference",
    ] = "fast_chat"
    trusted_only: bool = False
    query_vector: list[float] | None = Field(default=None, max_length=4096)
    vector_model: str | None = Field(default=None, max_length=120)


class PromoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str
    verification: Literal[
        "untested",
        "under_investigation",
        "supported",
        "rejected",
        "inconclusive",
        "validated",
        "superseded",
    ]
    evidence_ids: list[str] = Field(default_factory=list)
    criteria: str = ""


class EdgeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str
    src_id: str
    rel: str
    dst_id: str
    evidence_id: str | None = None
    confidence: float = 0.5


class VectorIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str
    model_id: str = Field(min_length=1, max_length=120)
    vector: list[float] = Field(min_length=1, max_length=4096)


class RagIn(SearchIn):
    generate: bool = False
    budget_chars: int = Field(default=1200, ge=100, le=20_000)
    # RAG always includes the owner's user-level memories unless told not to.
    include_user: bool = True


class ImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str
    memories: list[dict[str, object]] = Field(max_length=200)


def _engine(request: Request) -> MemoryEngine:
    engine = request.app.state.memory
    if engine is None:
        raise AppError(
            "memory_not_configured",
            "Set THANOS_MEMORY_URL. Qdrant is not installed.",
            status_code=409,
        )
    return engine


def _guard(exc: MemoryError) -> None:
    raise AppError(exc.code, str(exc), status_code=exc.status_code) from exc


@router.get("/health")
def memory_health(request: Request) -> dict[str, object]:
    engine = request.app.state.memory
    if engine is None:
        return {
            "store": "not_configured",
            "qdrant": "not_installed",
            "graphiti": "not_installed",
            "embeddings": "not_configured",
            "keyword_search": "unavailable",
            "graph": "not_configured",
            "authenticated": False,
        }
    return engine.health()


@router.get("/stats")
def memory_stats(owner_id: str, request: Request) -> dict[str, object]:
    try:
        return _engine(request).stats(owner_id)
    except MemoryError as exc:
        _guard(exc)
        raise


@router.post("/search")
def search_memory(body: SearchIn, request: Request) -> dict[str, object]:
    try:
        return _engine(request).search(**body.model_dump())
    except MemoryError as exc:
        _guard(exc)
        raise


@router.post("/rag")
async def rag(body: RagIn, request: Request) -> dict[str, object]:
    engine = _engine(request)
    try:
        prepared = prepare_rag(
            engine,
            owner_id=body.owner_id,
            query=body.query,
            project_id=body.project_id,
            profile=body.profile,
            budget_chars=body.budget_chars,
            include_user=body.include_user,
            kind=body.kind,
            trusted_only=body.trusted_only,
            query_vector=body.query_vector,
            vector_model=body.vector_model,
        )
    except MemoryError as exc:
        _guard(exc)
        raise
    if not body.generate or prepared["messages"] is None:
        return {**prepared, "answer": None, "generation": "not_requested"}
    try:
        result = await complete_chat(
            request.app.state.settings,
            model="",
            messages=prepared["messages"],  # type: ignore[arg-type]
            strategy="research",
            task="memory.rag",
            requires_vision=False,
            stream=False,
        )
    except AppError as exc:
        return {
            **prepared,
            "answer": None,
            "generation": exc.code,
        }
    return {**prepared, "answer": result.get("content"), "generation": "provider"}


@router.post("/sweep")
def sweep(owner_id: str, request: Request) -> dict[str, object]:
    try:
        return _engine(request).sweep(owner_id)
    except MemoryError as exc:
        _guard(exc)
        raise


@router.post("/export")
def export_memory(owner_id: str, request: Request) -> dict[str, object]:
    try:
        return _engine(request).export_owner(owner_id)
    except MemoryError as exc:
        _guard(exc)
        raise


@router.post("/import")
def import_memory(body: ImportIn, request: Request) -> dict[str, object]:
    try:
        return _engine(request).import_owner(body.owner_id, body.memories)
    except MemoryError as exc:
        _guard(exc)
        raise


@router.post("/edges")
def add_edge(body: EdgeIn, request: Request) -> dict[str, object]:
    try:
        return _engine(request).add_edge(**body.model_dump())
    except MemoryError as exc:
        _guard(exc)
        raise


@router.get("/graph")
def graph(owner_id: str, memory_id: str, request: Request) -> dict[str, object]:
    try:
        return _engine(request).neighbors(owner_id, memory_id)
    except MemoryError as exc:
        _guard(exc)
        raise


@router.get("")
def list_memories(
    request: Request,
    owner_id: str,
    project_id: str | None = None,
    kind: str | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    try:
        return _engine(request).list_memories(
            owner_id, project_id=project_id, kind=kind, limit=limit, offset=offset
        )
    except MemoryError as exc:
        _guard(exc)
        raise


@router.post("")
def create_memory(body: MemoryIn, request: Request) -> dict[str, object]:
    try:
        return _engine(request).add(**body.model_dump())
    except MemoryError as exc:
        _guard(exc)
        raise


@router.get("/{memory_id}")
def get_memory(
    memory_id: str,
    request: Request,
    owner_id: str,
    current_revision: str | None = None,
) -> dict[str, object]:
    try:
        return _engine(request).get(owner_id, memory_id, current_revision=current_revision)
    except MemoryError as exc:
        _guard(exc)
        raise


@router.post("/{memory_id}/archive")
def archive_memory(memory_id: str, owner_id: str, request: Request) -> dict[str, object]:
    try:
        return _engine(request).archive(owner_id, memory_id)
    except MemoryError as exc:
        _guard(exc)
        raise


@router.delete("/{memory_id}")
def delete_memory(memory_id: str, owner_id: str, request: Request) -> dict[str, object]:
    try:
        return _engine(request).delete(owner_id, memory_id)
    except MemoryError as exc:
        _guard(exc)
        raise


@router.post("/{memory_id}/promote")
def promote_memory(memory_id: str, body: PromoteIn, request: Request) -> dict[str, object]:
    try:
        return _engine(request).promote(
            owner_id=body.owner_id,
            memory_id=memory_id,
            **{
                "verification": body.verification,
                "evidence_ids": body.evidence_ids,
                "criteria": body.criteria,
            },
        )
    except MemoryError as exc:
        _guard(exc)
        raise


@router.post("/{memory_id}/vectors")
def add_vector(memory_id: str, body: VectorIn, request: Request) -> dict[str, object]:
    try:
        return _engine(request).add_vector(
            body.owner_id, memory_id, model_id=body.model_id, vector=body.vector
        )
    except MemoryError as exc:
        _guard(exc)
        raise
