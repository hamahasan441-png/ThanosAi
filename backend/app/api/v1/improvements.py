"""Infinity M16: self-improvement proposals. ``/api/v1/infinity/improvements``.

A proposal is recorded and checked; it is never applied by the system.
Proposing needs ``research:write``; starting the sandbox gate needs
``engineering:run`` (workflow ``infinity.improvement``); the decision needs
``engineering:approve``, is an ``admin`` mutation (Idempotency-Key) and is
refused for the proposer. Service tokens can never hold
``engineering:approve``, so no agent can approve. An approved proposal's
forward and reverse patches are read here for a human to apply with
``git apply``. Nothing here writes to the source tree, changes a permission
or touches trading.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.engineering.errors import EngineeringError
from app.api.v1.infinity import _controls, _guard, _rt, _wf
from app.api.v1.workflows import _trusted
from app.core.errors import AppError
from app.services.infinity_runtime import ensure_workflows
from research.infinity import improve as im

router = APIRouter(prefix="/infinity/improvements")
CONTROL = "self-improvement decisions are"
ID = r"^kr_[A-Za-z0-9]{1,37}$"


@contextmanager
def _im_guard() -> Iterator[None]:
    with _guard():
        try:
            yield
        except im.ImprovementError as exc:
            raise AppError(exc.code, str(exc), exc.status, exc.details or None) from exc
        except EngineeringError as exc:
            raise AppError(exc.code, str(exc), exc.status_code) from exc


class OperationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: str = Field(min_length=1, max_length=20)
    path: str = Field(min_length=1, max_length=200)
    content: str | None = Field(default=None, max_length=200_000)
    old: str | None = Field(default=None, max_length=100_000)
    new: str | None = Field(default=None, max_length=100_000)


class ProposalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=3, max_length=200)
    motivation: str = Field(min_length=10, max_length=4000)
    operations: list[OperationIn] = Field(min_length=1, max_length=im.MAX_OPERATIONS)
    base_commit: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=3, max_length=2000)


def _row(r: dict[str, Any], state: str | None = None) -> dict[str, Any]:
    p = r["payload"]
    return {
        "proposal_id": r["record_id"],
        "title": p.get("title"),
        "author": p.get("author"),
        "author_kind": p.get("author_kind"),
        "status": p.get("status"),
        "state": state,
        "base_commit": p.get("base_commit"),
        "paths": p.get("paths") or [],
        "reasons": p.get("reasons") or [],
        "diff_sha256": p.get("diff_sha256"),
        "created_at": r["created_at"],
    }


def _policy() -> dict[str, Any]:
    return {
        "editable": "research/infinity/<module>.py except the protected modules",
        "new_tests": "backend/tests/test_infinity_<name>.py, create only",
        "protected_modules": im.PROTECTED_MODULES,
        "operations": list(im.OPERATIONS),
        "max_operations": im.MAX_OPERATIONS,
        "never": list(im.NEVER),
        "benchmark": {**im.BENCHMARK, "scenarios": list(im.BENCHMARK["scenarios"])},
    }


@router.get("")
def proposals(
    request: Request,
    state: Literal["proposed", "refused", "evaluated_passed", "evaluated_failed",
                   "evaluated_blocked", "evaluated_error", "approved", "rejected"] | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    rt = _rt(request)
    rows = []
    for r in rt.store.records(kind=im.KIND, limit=500):
        with _im_guard():
            s = im.history(rt.store, r["record_id"])["state"]
        if state and s != state:
            continue
        rows.append(_row(r, s))
        if len(rows) >= limit:
            break
    configured = bool(rt.settings and rt.settings.improvement_source_path)
    return {"proposals": rows, "policy": _policy(), "source_configured": configured,
            "sandbox_runtime": rt.settings.sandbox_runtime if rt.settings else "disabled"}


@router.post("", status_code=201)
def propose(request: Request, body: ProposalIn) -> dict[str, Any]:
    """Record a proposal. A refused proposal is recorded with its reasons and
    returned as 400."""
    actor = _trusted(request, CONTROL)
    pkind = getattr(getattr(request.state, "principal", None), "kind", "anonymous")
    if pkind not in ("user", "service", "insecure_dev", "anonymous"):
        # Agents may not modify source code; in M16 they do not even propose.
        raise AppError("proposer_not_allowed",
                       f"a {pkind} principal cannot propose source changes", 403)
    kind = "service" if pkind == "service" else "human"
    rt = _rt(request)
    with _im_guard():
        out = im.propose(rt.store, rt.improvement_source(), author=actor, author_kind=kind,
                         title=body.title, motivation=body.motivation,
                         operations=[o.model_dump(exclude_none=True) for o in body.operations],
                         base_commit=body.base_commit)
    p = out["payload"]
    if p["status"] == "refused":
        raise AppError("proposal_refused", "; ".join(p["reasons"])[:2000], 400,
                       {"reasons": p["reasons"], "proposal_id": out["record_id"]})
    return {"proposal": _row(out, "proposed"), "created": out["created"],
            "diff": p["diff"], "static": p["static"]}


def _id(proposal_id: str) -> str:
    if not re.fullmatch(ID, proposal_id):
        raise AppError("invalid_request", "proposal_id is not a record id", 400)
    return proposal_id


@router.get("/{proposal_id}")
def proposal(request: Request, proposal_id: str) -> dict[str, Any]:
    """The proposal with its diff, static checks, every gate and the decision."""
    rt = _rt(request)
    with _im_guard():
        h = im.history(rt.store, _id(proposal_id))
    return {"proposal": h["proposal"], "summary": _row(h["proposal"], h["state"]),
            "state": h["state"], "evaluations": h["evaluations"], "decision": h["decision"],
            "verified": rt.store.verify(proposal_id), "policy": _policy()}


@router.post("/{proposal_id}/evaluate", status_code=202)
def evaluate(request: Request, proposal_id: str) -> dict[str, Any]:
    """Start the sandbox regression gate (workflow ``infinity.improvement``).
    Without Docker the gate is recorded as blocked, never as passed."""
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _im_guard():
        h = im.history(rt.store, _id(proposal_id))
        if h["state"] in ("refused", "approved", "rejected"):
            raise im.ImprovementError("proposal_state",
                                      f"a {h['state']} proposal is not evaluated", 409)
        rt.improvement_source()
    wf = _wf(request)
    with _im_guard():
        ensure_workflows(wf.engine)
        ex, created = wf.engine.start(
            "infinity.improvement", {"proposal_id": proposal_id},
            idempotency_key=f"infinity-improvement:{proposal_id}:{int(time.time() // 60)}",
            actor=f"infinity@{actor}")
    wf.kick()
    return {"created": created, "proposal_id": proposal_id, "workflow_run_id": ex["id"],
            "status": ex["status"], "controls": _controls(ex["id"])}


@router.post("/{proposal_id}/decision")
def decision(request: Request, proposal_id: str, body: DecisionIn) -> dict[str, Any]:
    """Approve or reject. Approval needs a passed gate on the same diff and an
    approver who is not the proposer. Nothing is applied."""
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _im_guard():
        out = im.decide(rt.store, _id(proposal_id), decision=body.decision, actor=actor,
                        reason=body.reason)
    return {"decision": out, "applied_by_system": False}


@router.get("/{proposal_id}/patch")
def patch(request: Request, proposal_id: str,
          direction: Literal["forward", "reverse"] = "forward") -> dict[str, Any]:
    """The approved patch, or the reverse patch that undoes it, for a human to
    apply with ``git apply``."""
    rt = _rt(request)
    with _im_guard():
        source = None
        if rt.settings is not None and rt.settings.improvement_source_path:
            source = rt.improvement_source()
        return im.patch(rt.store, _id(proposal_id), direction, source)
