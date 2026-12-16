"""Structured market reasoning API (master intelligence prompt, section 4).

``POST /reasoning/analyze`` turns an observation and any recorded evidence
into the eleven-section reasoning record. It is pure: it stores nothing,
never emits a trading instruction and refuses malformed input. Evidence
known after the analysis cut is excluded and listed, not used.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Request

from app.core.errors import AppError
from research.knowledge import reasoning as kr

router = APIRouter(prefix="/reasoning")


@router.post("/analyze")
def analyze_observation(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return kr.analyze(payload)
    except kr.ReasoningError as exc:
        raise AppError(exc.code, exc.message, exc.status_code) from exc
