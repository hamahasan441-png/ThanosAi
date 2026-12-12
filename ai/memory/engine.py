"""Persistent memory. Keyword search is real. Vectors are stored only when supplied."""

from __future__ import annotations

import json
import math
import re
import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from ai.core.schema_upgrade import create_and_upgrade
from ai.memory.schema import AuditRow, EdgeRow, MemoryBase, MemoryRow, VectorRow

KINDS = frozenset(
    {
        "episodic",
        "semantic",
        "procedural",
        "working",
        "project",
        "user",
        "scientific",
        "coding",
    }
)
TRUSTS = frozenset({"explicit", "inferred", "temporary", "external", "agent", "imported"})
VERIFICATIONS = frozenset(
    {
        "untested",
        "under_investigation",
        "supported",
        "rejected",
        "inconclusive",
        "validated",
        "superseded",
    }
)
CREATE_VERIFICATIONS = frozenset({"untested", "under_investigation"})
PROFILES = {
    "fast_chat": 3,
    "deep_research": 8,
    "coding": 8,
    "agent": 5,
    "scientific": 8,
    "quant": 5,
    "preference": 5,
}
_SECRET = re.compile(
    r"(AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{8,}|api[_-]?key\s*=|BEGIN PRIVATE)",
    re.IGNORECASE,
)
_CAP = 200
_CHUNK = 400


class MemoryError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _tokens(text: str) -> set[str]:
    return {part for part in re.split(r"[^a-z0-9]+", text.lower()) if len(part) > 2}


def cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = sum(a * a for a in left) ** 0.5
    right_norm = sum(b * b for b in right) ** 0.5
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


class MemoryEngine:
    def __init__(self, url: str) -> None:
        connect = {}
        if url.startswith("sqlite"):
            connect["check_same_thread"] = False
        self.url = url
        self.engine = create_engine(url, connect_args=connect)
        create_and_upgrade(self.engine, MemoryBase.metadata)

    def health(self) -> dict[str, object]:
        return {
            "store": "sqlite" if self.url.startswith("sqlite") else "sqlalchemy",
            "qdrant": "not_installed",
            "graphiti": "not_installed",
            "embeddings": "not_configured",
            "keyword_search": "ok",
            "graph": "relational",
            "authenticated": False,
        }

    def add(
        self,
        *,
        owner_id: str,
        kind: str,
        text: str,
        trust: str = "explicit",
        project_id: str | None = None,
        namespace: str | None = None,
        fact_key: str | None = None,
        confidence: float = 0.5,
        importance: float = 0.5,
        verification: str = "untested",
        retention: str = "durable",
        expires_at: str | None = None,
        tags: str = "",
        source_revision: str | None = None,
        sensitive: bool = False,
    ) -> dict[str, object]:
        owner_id = _owner(owner_id)
        if kind not in KINDS:
            raise MemoryError("bad_kind", "memory kind is not supported")
        if trust not in TRUSTS:
            raise MemoryError("bad_trust", "trust label cannot be set on create")
        if verification not in CREATE_VERIFICATIONS:
            raise MemoryError(
                "verification_not_allowed",
                "create only accepts untested or under_investigation",
            )
        if sensitive:
            raise MemoryError(
                "sensitive_not_authorized",
                "no authorization mechanism exists for sensitive memory",
                403,
            )
        if _SECRET.search(text):
            raise MemoryError("secret_rejected", "the text looks like a secret and was not stored")
        cleaned = text.strip()
        if not cleaned:
            raise MemoryError("empty_memory", "text is required")
        if len(cleaned) > 8000:
            raise MemoryError("memory_too_long", "text exceeds 8000 characters")
        if not 0 <= confidence <= 1 or not 0 <= importance <= 1:
            raise MemoryError("bad_score", "confidence and importance must be between 0 and 1")
        if kind == "working" and not expires_at:
            raise MemoryError("working_needs_expiry", "working memory requires expires_at")
        expires_at = _utc_timestamp(expires_at)
        if kind == "working":
            retention = "working"
        space = namespace or _namespace(kind, project_id)
        with Session(self.engine) as session:
            count = (
                session.query(MemoryRow)
                .filter(MemoryRow.owner_id == owner_id, MemoryRow.status != "deleted")
                .count()
            )
            if count >= _CAP:
                raise MemoryError("memory_limit", "owner memory cap reached", 429)
            duplicate = self._duplicate(session, owner_id, space, kind, cleaned)
            if duplicate is not None:
                self._audit(session, owner_id, "duplicate", duplicate.id)
                session.commit()
                body = _public(duplicate)
                body["duplicate"] = True
                return body
            conflicts = self._conflicts(session, owner_id, kind, fact_key, cleaned)
            row = MemoryRow(
                id=uuid.uuid4().hex[:16],
                owner_id=owner_id,
                project_id=project_id,
                namespace=space,
                kind=kind,
                text=cleaned,
                summary=cleaned[:180],
                trust=trust,
                confidence=confidence,
                importance=importance,
                importance_source="declared",
                status="conflict" if conflicts else "active",
                verification=verification,
                fact_key=fact_key,
                source_id=None,
                parent_id=None,
                supersedes=None,
                retention=retention,
                expires_at=expires_at,
                tags=tags[:400],
                created_at=utc_now(),
                valid_from=utc_now(),
                valid_to=None,
                sensitive=False,
                source_revision=source_revision,
                evidence_ids="",
                criteria="",
            )
            session.add(row)
            self._audit(session, owner_id, "create", row.id)
            chunks = _chunks(cleaned)
            if len(chunks) > 1:
                for index, piece in enumerate(chunks):
                    child = MemoryRow(
                        id=uuid.uuid4().hex[:16],
                        owner_id=owner_id,
                        project_id=project_id,
                        namespace=space,
                        kind=kind,
                        text=piece,
                        summary=piece[:180],
                        trust=trust,
                        confidence=confidence,
                        importance=importance,
                        importance_source="declared",
                        status="active",
                        verification="untested",
                        fact_key=None,
                        source_id=row.id,
                        parent_id=row.id,
                        supersedes=None,
                        retention=retention,
                        expires_at=expires_at,
                        tags=tags[:400],
                        created_at=row.created_at,
                        valid_from=row.valid_from,
                        valid_to=None,
                        sensitive=False,
                        source_revision=source_revision,
                        evidence_ids="",
                        criteria="",
                    )
                    session.add(child)
                    self._audit(session, owner_id, f"chunk:{index}", child.id)
            session.commit()
            body = _public(row)
            body["duplicate"] = False
            body["contradicts"] = conflicts
            return body

    def get(self, owner_id: str, memory_id: str, *, current_revision: str | None = None) -> dict:
        with Session(self.engine) as session:
            row = self._owned(session, owner_id, memory_id)
            body = _public(row)
            body["stale"] = bool(
                current_revision and row.source_revision and row.source_revision != current_revision
            )
            return body

    def search(
        self,
        *,
        owner_id: str,
        query: str,
        project_id: str | None = None,
        include_user: bool = False,
        kind: str | None = None,
        profile: str = "fast_chat",
        trusted_only: bool = False,
        limit: int | None = None,
        query_vector: list[float] | None = None,
        vector_model: str | None = None,
    ) -> dict[str, object]:
        owner_id = _owner(owner_id)
        if profile not in PROFILES:
            raise MemoryError("bad_profile", "retrieval profile is not supported")
        cap = limit or PROFILES[profile]
        cap = max(1, min(cap, 20))
        now = utc_now()
        with Session(self.engine) as session:
            rows = session.scalars(select(MemoryRow).where(MemoryRow.owner_id == owner_id)).all()
            keyword_hits = []
            wanted = _tokens(query)
            for row in rows:
                if not _visible(row, project_id, include_user, kind, now):
                    continue
                if trusted_only and not _trusted(row):
                    continue
                matched = sorted(wanted & _tokens(row.text))
                if not matched:
                    continue
                score = len(matched) / max(len(wanted), 1)
                keyword_hits.append((score, row, matched))
            keyword_hits.sort(key=lambda item: (-item[0], item[1].created_at))
            vector_note = "vector_not_used"
            fused: list[tuple[float, MemoryRow, list[str]]] = []
            if query_vector is not None:

                def eligible(row: MemoryRow) -> bool:
                    if not _visible(row, project_id, include_user, kind, now):
                        return False
                    return not trusted_only or _trusted(row)

                vector_note = self._fuse_vectors(
                    session, owner_id, query_vector, vector_model, keyword_hits, fused, eligible
                )
            else:
                fused = keyword_hits
            chosen = fused[:cap]
            return {
                "profile": profile,
                "vector": vector_note,
                "hits": [
                    {
                        **_public(row),
                        "score": round(score, 4),
                        "matched": matched,
                        "reason": f"matched tokens: {', '.join(matched)}" if matched else "vector",
                    }
                    for score, row, matched in chosen
                ],
            }

    def list_memories(
        self,
        owner_id: str,
        *,
        project_id: str | None = None,
        kind: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, object]:
        owner_id = _owner(owner_id)
        limit = max(1, min(limit, 50))
        offset = max(0, offset)
        with Session(self.engine) as session:
            rows = session.scalars(select(MemoryRow).where(MemoryRow.owner_id == owner_id)).all()
            visible = [
                row
                for row in rows
                if row.status != "deleted"
                and (project_id is None or row.project_id == project_id)
                and (kind is None or row.kind == kind)
            ]
            page = visible[offset : offset + limit]
            return {"memories": [_public(row) for row in page], "total": len(visible)}

    def archive(self, owner_id: str, memory_id: str) -> dict[str, object]:
        with Session(self.engine) as session:
            row = self._owned(session, owner_id, memory_id)
            row.status = "archived"
            self._audit(session, owner_id, "archive", row.id)
            session.commit()
            return _public(row)

    def delete(self, owner_id: str, memory_id: str) -> dict[str, object]:
        with Session(self.engine) as session:
            row = self._owned(session, owner_id, memory_id)
            referenced = session.scalars(
                select(MemoryRow).where(MemoryRow.owner_id == _owner(owner_id))
            ).all()
            for other in referenced:
                # A row that is already deleted no longer holds this source.
                if other.id == row.id or other.status == "deleted":
                    continue
                if row.id in {part for part in other.evidence_ids.split(",") if part}:
                    raise MemoryError(
                        "evidence_retained",
                        "this memory is evidence for another row and was not deleted",
                        409,
                    )
                if other.source_id == row.id or other.parent_id == row.id:
                    raise MemoryError(
                        "source_retained",
                        "a summary or chunk still points at this source; delete it first",
                        409,
                    )
            row.status = "deleted"
            row.text = ""
            row.summary = ""
            # Vectors are derived from the deleted text. Edges stop being current.
            for vector in session.scalars(
                select(VectorRow).where(VectorRow.memory_id == row.id)
            ).all():
                session.delete(vector)
            for edge in session.scalars(
                select(EdgeRow).where(EdgeRow.owner_id == row.owner_id)
            ).all():
                if edge.current and row.id in {edge.src_id, edge.dst_id}:
                    edge.current = False
                    edge.valid_to = utc_now()
            self._audit(session, owner_id, "delete", row.id)
            session.commit()
            return {"id": row.id, "status": "deleted"}

    def promote(
        self,
        owner_id: str,
        memory_id: str,
        *,
        verification: str,
        evidence_ids: list[str],
        criteria: str,
    ) -> dict[str, object]:
        if verification not in VERIFICATIONS:
            raise MemoryError("bad_verification", "verification state is not supported")
        if verification == "validated" and (not evidence_ids or not criteria.strip()):
            raise MemoryError(
                "validation_needs_evidence",
                "validated requires evidence ids and criteria",
            )
        with Session(self.engine) as session:
            row = self._owned(session, owner_id, memory_id)
            for evidence_id in evidence_ids:
                evidence = self._owned(session, owner_id, evidence_id)
                if evidence.id == row.id or evidence.status != "active":
                    raise MemoryError("bad_evidence", "evidence must be a different active memory")
            if verification == "validated":
                row.evidence_ids = ",".join(evidence_ids)
                row.criteria = criteria.strip()
            row.verification = verification
            if verification == "superseded":
                row.status = "superseded"
            self._audit(session, owner_id, f"promote:{verification}", row.id)
            session.commit()
            return _public(row)

    def add_edge(
        self,
        *,
        owner_id: str,
        src_id: str,
        rel: str,
        dst_id: str,
        evidence_id: str | None = None,
        confidence: float = 0.5,
    ) -> dict[str, object]:
        if not rel.strip():
            raise MemoryError("bad_relation", "relation is required")
        if not 0 <= confidence <= 1:
            raise MemoryError("bad_score", "confidence must be between 0 and 1")
        with Session(self.engine) as session:
            src = self._owned(session, owner_id, src_id)
            dst = self._owned(session, owner_id, dst_id)
            if src.project_id != dst.project_id:
                raise MemoryError("cross_project_edge", "edges cannot cross projects", 403)
            if evidence_id:
                self._owned(session, owner_id, evidence_id)
            edge = EdgeRow(
                id=uuid.uuid4().hex[:16],
                owner_id=_owner(owner_id),
                project_id=src.project_id,
                src_id=src.id,
                rel=rel.strip()[:64],
                dst_id=dst.id,
                confidence=confidence,
                evidence_id=evidence_id,
                valid_from=utc_now(),
                valid_to=None,
                current=True,
            )
            session.add(edge)
            self._audit(session, owner_id, "edge", edge.id)
            session.commit()
            return _edge(edge)

    def neighbors(self, owner_id: str, memory_id: str) -> dict[str, object]:
        with Session(self.engine) as session:
            self._owned(session, owner_id, memory_id)
            edges = session.scalars(
                select(EdgeRow).where(EdgeRow.owner_id == _owner(owner_id))
            ).all()
            chosen = [
                _edge(edge)
                for edge in edges
                if edge.current and memory_id in {edge.src_id, edge.dst_id}
            ]
            return {"edges": chosen}

    def add_vector(
        self,
        owner_id: str,
        memory_id: str,
        *,
        model_id: str,
        vector: list[float],
    ) -> dict[str, object]:
        if not model_id.strip() or not vector:
            raise MemoryError("bad_vector", "model id and vector are required")
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in vector
        ):
            raise MemoryError("bad_vector", "vector values must be finite numbers")
        dims = len(vector)
        with Session(self.engine) as session:
            row = self._owned(session, owner_id, memory_id)
            existing = session.scalars(
                select(VectorRow).where(VectorRow.owner_id == _owner(owner_id))
            ).all()
            for item in existing:
                other = session.get(MemoryRow, item.memory_id)
                if other is None or other.project_id != row.project_id:
                    continue
                if item.model_id != model_id or item.dimensions != dims:
                    raise MemoryError(
                        "incompatible_embedding",
                        "this project already has a different embedding model or dimension",
                        409,
                    )
            stored = VectorRow(
                id=uuid.uuid4().hex[:16],
                memory_id=row.id,
                owner_id=row.owner_id,
                model_id=model_id,
                dimensions=dims,
                vector=json.dumps(vector),
                created_at=utc_now(),
            )
            session.add(stored)
            self._audit(session, owner_id, "vector", row.id)
            session.commit()
            return {"memory_id": row.id, "model_id": model_id, "dimensions": dims}

    def sweep(self, owner_id: str) -> dict[str, object]:
        now = utc_now()
        expired = 0
        with Session(self.engine) as session:
            rows = session.scalars(
                select(MemoryRow).where(MemoryRow.owner_id == _owner(owner_id))
            ).all()
            for row in rows:
                if row.kind == "working" and row.expires_at and row.expires_at <= now:
                    if row.status == "active":
                        row.status = "expired"
                        expired += 1
                        self._audit(session, owner_id, "expire", row.id)
            session.commit()
        return {
            "expired": expired,
            "promoted": 0,
            "originals_deleted": 0,
        }

    def export_owner(self, owner_id: str) -> dict[str, object]:
        with Session(self.engine) as session:
            rows = session.scalars(
                select(MemoryRow).where(MemoryRow.owner_id == _owner(owner_id))
            ).all()
            return {"memories": [_public(row) for row in rows if row.status != "deleted"]}

    def import_owner(self, owner_id: str, memories: list[dict[str, object]]) -> dict[str, object]:
        stored = []
        rejected = []
        for index, item in enumerate(memories):
            text = str(item.get("text") or "")
            kind = str(item.get("kind") or "episodic")
            if kind not in KINDS:
                kind = "episodic"
            try:
                created = self.add(
                    owner_id=owner_id,
                    kind=kind,
                    text=text,
                    trust="imported",
                    project_id=_optional(item.get("project_id")),
                    expires_at=_optional(item.get("expires_at")),
                    verification="untested",
                )
            except MemoryError as exc:
                if exc.code in {"owner_required", "memory_limit"}:
                    raise
                # One bad row does not hide which rows were already stored.
                rejected.append({"index": index, "code": exc.code})
                continue
            stored.append(created["id"])
        return {
            "ids": stored,
            "rejected": rejected,
            "verification": "untested",
            "trust": "imported",
        }

    def stats(self, owner_id: str) -> dict[str, object]:
        with Session(self.engine) as session:
            rows = session.scalars(
                select(MemoryRow).where(MemoryRow.owner_id == _owner(owner_id))
            ).all()
            by_kind: dict[str, int] = {}
            for row in rows:
                if row.status == "deleted":
                    continue
                by_kind[row.kind] = by_kind.get(row.kind, 0) + 1
            return {"counts": by_kind, "embeddings": "not_configured"}

    def _duplicate(
        self, session: Session, owner_id: str, namespace: str, kind: str, text: str
    ) -> MemoryRow | None:
        target = _norm(text)
        rows = session.scalars(select(MemoryRow).where(MemoryRow.owner_id == owner_id)).all()
        for row in rows:
            if (
                row.namespace == namespace
                and row.kind == kind
                and row.status == "active"
                and row.parent_id is None
                and _norm(row.text) == target
            ):
                return row
        return None

    def _conflicts(
        self,
        session: Session,
        owner_id: str,
        kind: str,
        fact_key: str | None,
        text: str,
    ) -> list[str]:
        if kind != "semantic" or not fact_key:
            return []
        rows = session.scalars(select(MemoryRow).where(MemoryRow.owner_id == owner_id)).all()
        found = []
        for row in rows:
            if (
                row.kind == "semantic"
                and row.fact_key == fact_key
                and row.status == "active"
                and _norm(row.text) != _norm(text)
            ):
                found.append(row.id)
        return found

    def _owned(self, session: Session, owner_id: str, memory_id: str) -> MemoryRow:
        row = session.get(MemoryRow, memory_id)
        if row is None or row.owner_id != _owner(owner_id) or row.status == "deleted":
            raise MemoryError("unknown_memory", "memory was not found", 404)
        return row

    def _audit(self, session: Session, owner_id: str, action: str, memory_id: str) -> None:
        session.add(
            AuditRow(
                id=uuid.uuid4().hex[:16],
                owner_id=_owner(owner_id),
                action=action,
                memory_id=memory_id,
                created_at=utc_now(),
            )
        )

    def _fuse_vectors(
        self,
        session: Session,
        owner_id: str,
        query_vector: list[float],
        vector_model: str | None,
        keyword_hits: list[tuple[float, MemoryRow, list[str]]],
        fused: list[tuple[float, MemoryRow, list[str]]],
        eligible: Callable[[MemoryRow], bool],
    ) -> str:
        if not vector_model:
            raise MemoryError("vector_model_required", "vector search requires the model id")
        # Projects may use different embedding models. Only vectors from the
        # requested model are compared; others belong to another space.
        rows = session.scalars(
            select(VectorRow).where(
                VectorRow.owner_id == owner_id, VectorRow.model_id == vector_model
            )
        ).all()
        if not rows:
            fused.extend(keyword_hits)
            return "no_vectors_stored"
        scored: dict[str, float] = {}
        for item in rows:
            if item.dimensions != len(query_vector):
                raise MemoryError(
                    "incompatible_embedding",
                    "query vector does not match the stored embedding space",
                    409,
                )
            stored = json.loads(item.vector)
            scored[item.memory_id] = max(
                scored.get(item.memory_id, -1.0), cosine(query_vector, stored)
            )
        by_id = {row.id: matched for _, row, matched in keyword_hits}
        scores = {row.id: score for score, row, _matched in keyword_hits}
        ids = set(scored) | set(by_id)
        for memory_id in ids:
            row = session.get(MemoryRow, memory_id)
            if row is None or row.owner_id != owner_id or not eligible(row):
                continue
            matched = by_id.get(memory_id, [])
            fused.append((scored.get(memory_id, 0.0) + scores.get(memory_id, 0.0), row, matched))
        fused.sort(key=lambda item: -item[0])
        return "cosine"


def _owner(owner_id: str) -> str:
    cleaned = owner_id.strip()
    if not cleaned or len(cleaned) > 80:
        raise MemoryError("owner_required", "owner_id is required")
    return cleaned


def _namespace(kind: str, project_id: str | None) -> str:
    if project_id:
        return f"project:{project_id}:{kind}"
    return f"user:{kind}"


def _optional(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _utc_timestamp(value: str | None) -> str | None:
    """Normalize to the same UTC form as ``utc_now`` so string comparison is time order."""

    if value is None or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise MemoryError("bad_expiry", "expires_at must be an ISO 8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _chunks(text: str) -> list[str]:
    if len(text) <= 1200:
        return [text]
    return [text[index : index + _CHUNK] for index in range(0, len(text), _CHUNK)]


def _visible(
    row: MemoryRow,
    project_id: str | None,
    include_user: bool,
    kind: str | None,
    now: str,
) -> bool:
    if row.status not in {"active", "conflict"}:
        return False
    if row.expires_at and row.expires_at <= now:
        return False
    if kind and row.kind != kind:
        return False
    if project_id is None:
        return True
    if row.project_id == project_id:
        return True
    return include_user and row.project_id is None and row.kind == "user"


def _trusted(row: MemoryRow) -> bool:
    if row.kind == "procedural":
        return row.verification in {"supported", "validated"}
    if row.kind == "scientific":
        return row.verification == "validated"
    return row.verification in {"supported", "validated"} or row.trust == "explicit"


def _public(row: MemoryRow) -> dict[str, object]:
    return {
        "id": row.id,
        "owner_id": row.owner_id,
        "project_id": row.project_id,
        "namespace": row.namespace,
        "kind": row.kind,
        "text": row.text,
        "summary": row.summary,
        "trust": row.trust,
        "confidence": row.confidence,
        "importance": row.importance,
        "importance_source": row.importance_source,
        "status": row.status,
        "verification": row.verification,
        "fact_key": row.fact_key,
        "parent_id": row.parent_id,
        "source_id": row.source_id,
        "retention": row.retention,
        "expires_at": row.expires_at,
        "tags": row.tags,
        "created_at": row.created_at,
        "valid_from": row.valid_from,
        "valid_to": row.valid_to,
        "source_revision": row.source_revision,
        "evidence_ids": [part for part in row.evidence_ids.split(",") if part],
        "criteria": row.criteria,
    }


def _edge(edge: EdgeRow) -> dict[str, object]:
    return {
        "id": edge.id,
        "src_id": edge.src_id,
        "rel": edge.rel,
        "dst_id": edge.dst_id,
        "confidence": edge.confidence,
        "evidence_id": edge.evidence_id,
        "valid_from": edge.valid_from,
        "valid_to": edge.valid_to,
        "current": edge.current,
    }
