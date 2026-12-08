"""Relational memory tables. The same columns are created by Alembic 0002_memory."""

from __future__ import annotations

from sqlalchemy import Boolean, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class MemoryBase(DeclarativeBase):
    pass


class MemoryRow(MemoryBase):
    __tablename__ = "memories"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(80), index=True)
    project_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    namespace: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    trust: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float)
    importance: Mapped[float] = mapped_column(Float)
    importance_source: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32))
    verification: Mapped[str] = mapped_column(String(32))
    fact_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    parent_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    supersedes: Mapped[str | None] = mapped_column(String(32), nullable=True)
    retention: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tags: Mapped[str] = mapped_column(String(400), default="")
    created_at: Mapped[str] = mapped_column(String(40))
    valid_from: Mapped[str | None] = mapped_column(String(40), nullable=True)
    valid_to: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    source_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence_ids: Mapped[str] = mapped_column(Text, default="")
    criteria: Mapped[str] = mapped_column(Text, default="")


class EdgeRow(MemoryBase):
    __tablename__ = "memory_edges"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(80), index=True)
    project_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    src_id: Mapped[str] = mapped_column(String(32))
    rel: Mapped[str] = mapped_column(String(64))
    dst_id: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float)
    evidence_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    valid_from: Mapped[str | None] = mapped_column(String(40), nullable=True)
    valid_to: Mapped[str | None] = mapped_column(String(40), nullable=True)
    current: Mapped[bool] = mapped_column(Boolean, default=True)


class VectorRow(MemoryBase):
    __tablename__ = "memory_vectors"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    memory_id: Mapped[str] = mapped_column(String(32), index=True)
    owner_id: Mapped[str] = mapped_column(String(80), index=True)
    model_id: Mapped[str] = mapped_column(String(120))
    dimensions: Mapped[int] = mapped_column(Integer)
    vector: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40))


class AuditRow(MemoryBase):
    __tablename__ = "memory_audit"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(80), index=True)
    action: Mapped[str] = mapped_column(String(64))
    memory_id: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[str] = mapped_column(String(40))
