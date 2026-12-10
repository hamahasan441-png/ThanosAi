"""Idea & Hypothesis Lab and provider intelligence (Infinity M12).

``/api/v1/infinity/ideas``, ``/infinity/proposals``, ``/infinity/agents``,
``/infinity/suggestions`` and ``/api/v1/ai/intelligence``. Every route has a
Phase 14 route policy. Reads need ``research:read`` (``system:read`` for
provider status); writes need ``research:write``; anything that calls a
model provider also needs ``ai:invoke``. Approving a proposal is an
``admin`` mutation (Idempotency-Key required) and starts the existing
``infinity.cycle`` workflow; nothing here verifies a finding, places an
order or changes a permission. No response contains a credential.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.core.contracts import ContractError
from ai.routing.explain import STRATEGIES
from ai.routing.multi import MODES
from ai.workflows.engine import EngineError
from app.api.v1.infinity import _controls, _guard, _rt, _wf
from app.api.v1.workflows import _trusted
from app.core.errors import AppError
from app.services.infinity_runtime import IdeaService, ensure_workflows
from app.services.provider_intelligence import ProviderIntelligence
from research.infinity.agents import ROLES
from research.infinity.ideas import FIELDS, ORIGINS, STATUSES, TRANSITIONS, IdeaError

router = APIRouter()
CONTROL = "Idea Lab decisions are"
_STATUS = {"idea_not_found": 404, "candidate_not_found": 404, "hypothesis_not_found": 404,
           "proposal_not_found": 404, "session_not_found": 404, "version_conflict": 409,
           "idea_state": 409, "governance_block": 409, "clarification_required": 422,
           "not_testable": 422, "invalid_idea": 400}


@contextmanager
def _ideas_guard() -> Iterator[None]:
    # IdeaError and ContractError are ValueErrors: map them before _guard turns
    # every ValueError into a 400.
    with _guard():
        try:
            yield
        except IdeaError as exc:
            raise AppError(exc.code, str(exc), _STATUS.get(exc.code, 409)) from exc
        except ContractError as exc:
            raise AppError("invalid_request", str(exc), 400) from exc


def _svc(request: Request) -> IdeaService:
    return _rt(request).ideas()


def _need(request: Request, permission: str) -> None:
    principal = getattr(request.state, "principal", None)
    if principal is not None and not principal.can(permission):
        raise AppError("forbidden", f"this action also needs {permission}", 403)


def _pi(request: Request) -> ProviderIntelligence:
    rt = getattr(request.app.state, "infinity", None)
    return ProviderIntelligence(request.app.state.settings, rt.store if rt else None)


# ---------------------------------------------------------------- models
class IdeaFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    market: str | None = Field(default=None, max_length=64)
    timeframe: str | None = Field(default=None, max_length=8)
    domain: str | None = Field(default=None, max_length=200)
    expected_relationship: str | None = Field(default=None, max_length=4000)
    expression: str | None = Field(default=None, max_length=1000)
    feature: str | None = Field(default=None, max_length=300)
    observations: list[str] | None = Field(default=None, max_length=20)
    assumptions: list[str] | None = Field(default=None, max_length=20)
    alternatives: list[str] | None = Field(default=None, max_length=20)
    data_preference: str | None = Field(default=None, max_length=500)
    instructions: str | None = Field(default=None, max_length=2000)

    def fields(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if v is not None}


class IdeaIn(IdeaFields):
    submit: bool = False


class VersionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int = Field(ge=1)
    changes: IdeaFields
    note: str = Field(default="", max_length=1000)


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["submit", "accept", "reject", "archive", "restore"]
    reason: str = Field(default="", max_length=1000)


class FormalizeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: dict[str, str] = Field(default_factory=dict, max_length=20)
    datasets: list[str] = Field(min_length=1, max_length=6)


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(min_length=1, max_length=40)
    model: str = Field(min_length=1, max_length=200)


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    use_providers: bool = False
    participants: list[Target] = Field(default_factory=list, max_length=6)


class ProposalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hypothesis_record_id: str = Field(min_length=3, max_length=40)
    cross_sources: list[str] = Field(default_factory=list, max_length=4)
    max_questions: int = Field(default=4, ge=1, le=12)


class ProposalDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    confirm: bool = False
    proposal_hash: str = Field(min_length=8, max_length=64)
    reason: str = Field(default="", max_length=1000)


class SuggestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=5, ge=1, le=20)


# ----------------------------------------------------------------- ideas
@router.get("/infinity/ideas")
def list_ideas(
    request: Request,
    status: str | None = Query(default=None, max_length=20),
    origin: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=100, ge=1, le=200),
) -> dict[str, Any]:
    if origin and origin not in ORIGINS:
        raise AppError("invalid_request", f"origin must be one of {list(ORIGINS)}", 400)
    with _ideas_guard():
        rows = _svc(request).lab.list(status=status, origin=origin, limit=limit)
    return {"ideas": rows, "statuses": list(STATUSES), "origins": list(ORIGINS),
            "fields": list(FIELDS), "actions": list(TRANSITIONS)}


@router.post("/infinity/ideas", status_code=201)
def create_idea(request: Request, body: IdeaIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    fields = body.fields()
    fields.pop("submit", None)
    with _ideas_guard():
        return _svc(request).lab.create(fields, actor=actor, origin="human", submit=body.submit)


@router.get("/infinity/ideas/{idea_id}")
def idea_detail(request: Request, idea_id: str) -> dict[str, Any]:
    with _ideas_guard():
        return _svc(request).detail(idea_id[:40])


@router.get("/infinity/ideas/{idea_id}/history")
def idea_history(request: Request, idea_id: str) -> dict[str, Any]:
    with _ideas_guard():
        svc = _svc(request)
        svc.lab.get(idea_id[:40])
        return {"history": svc.lab.history(idea_id[:40])}


@router.post("/infinity/ideas/{idea_id}/versions")
def revise_idea(request: Request, idea_id: str, body: VersionIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    with _ideas_guard():
        return _svc(request).lab.revise(idea_id[:40], body.changes.fields(), actor=actor,
                                        base_version=body.base_version, note=body.note)


@router.post("/infinity/ideas/{idea_id}/decisions")
def decide_idea(request: Request, idea_id: str, body: DecisionIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    with _ideas_guard():
        return _svc(request).lab.decide(idea_id[:40], body.action, actor=actor,
                                        reason=body.reason)


@router.post("/infinity/ideas/{idea_id}/interpretations")
def interpret_idea(request: Request, idea_id: str) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    with _ideas_guard():
        return _svc(request).interpret(idea_id[:40], actor)


@router.post("/infinity/ideas/{idea_id}/hypotheses")
def propose_hypotheses(request: Request, idea_id: str) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    with _ideas_guard():
        return _svc(request).propose_hypotheses(idea_id[:40], actor)


@router.post("/infinity/ideas/{idea_id}/hypotheses/{candidate_id}/formalize", status_code=201)
def formalize(request: Request, idea_id: str, candidate_id: str,
              body: FormalizeIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    with _ideas_guard():
        return _svc(request).formalize(idea_id[:40], candidate_id[:40], body.answers,
                                       body.datasets, actor)


@router.post("/infinity/ideas/{idea_id}/reviews", status_code=202)
def start_review(request: Request, idea_id: str, body: ReviewIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    if body.use_providers:
        _need(request, "ai:invoke")
        if not body.participants:
            raise AppError("invalid_request", "choose at least one provider model", 400)
    with _ideas_guard():
        svc = _svc(request)
        opened = svc.open_review(idea_id[:40], actor=actor, use_providers=body.use_providers,
                                 participants=[p.model_dump() for p in body.participants])
    wf = _wf(request)
    with _ideas_guard():
        ensure_workflows(wf.engine)
        ex, created = wf.engine.start(
            "infinity.idea_review",
            {"session_id": opened["session_id"], "idea_id": idea_id[:40]},
            idempotency_key=f"idea-review:{opened['session_id']}:{int(time.time() // 60)}",
            actor=f"infinity@{actor}",
        )
    wf.kick()
    return {**opened, "created": created, "workflow_run_id": ex["id"], "status": ex["status"],
            "controls": _controls(ex["id"])}


@router.get("/infinity/ideas/{idea_id}/reviews/{session_id}")
def review(request: Request, idea_id: str, session_id: str) -> dict[str, Any]:
    with _ideas_guard():
        svc = _svc(request)
        s = svc.council().session(session_id[:64], idea_id[:40])
    if s is None or s["idea_id"] != idea_id:
        raise AppError("session_not_found", f"no council session {session_id}", 404)
    wf = getattr(request.app.state, "workflows", None)
    ex = None
    if wf is not None:
        try:
            for row in wf.engine.list_executions(workflow_id="infinity.idea_review", limit=200):
                if (row.get("inputs") or {}).get("session_id") == session_id:
                    ex = {"workflow_run_id": row["id"], "status": row["status"]}
                    break
        except (EngineError, TypeError):
            ex = None
    return {**s, "execution": ex, "controls": _controls(ex["workflow_run_id"]) if ex else None}


@router.post("/infinity/ideas/{idea_id}/proposals", status_code=201)
def create_proposal(request: Request, idea_id: str, body: ProposalIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    with _ideas_guard():
        svc = _svc(request)
        out = svc.make_proposal(idea_id[:40], body.hypothesis_record_id,
                                cross_sources=body.cross_sources,
                                max_questions=body.max_questions, actor=actor)
        r, _ = svc.proposal(out["record_id"])
        out["proposal_hash"] = svc.proposal_hash(r)
    return out


# ------------------------------------------------------------- proposals
@router.get("/infinity/proposals")
def list_proposals(request: Request,
                   limit: int = Query(default=100, ge=1, le=200)) -> dict[str, Any]:
    with _ideas_guard():
        return {"proposals": _svc(request).proposals(limit=limit)}


def _proposal_state(request: Request, svc: IdeaService, proposal_id: str) -> dict[str, Any]:
    r, idea = svc.proposal(proposal_id)
    view = svc._proposal_view(r, idea)
    view["proposal_hash"] = svc.proposal_hash(r)
    view["idea_id"], view["idea_title"] = idea["idea_id"], idea["title"]
    wf = getattr(request.app.state, "workflows", None)
    run = view.get("workflow_run_id")
    if run and wf is not None:
        try:
            ex = wf.engine.execution(run)
            view["execution"] = {"workflow_run_id": run, "status": ex["status"],
                                 "output": ex.get("outputs") or ex.get("output")}
            view["controls"] = _controls(run)
            cycle = ((ex.get("outputs") or {}).get("cycle") or {}).get("cycle_id")
            view["cycle_id"] = cycle
            if cycle:
                for rep in svc.rt.store.records(kind="report", limit=200):
                    if rep["payload"].get("cycle_id") == cycle:
                        view["cycle_report_id"] = rep["record_id"]
                        break
        except (EngineError, KeyError, TypeError):
            view["execution"] = None
    return view


@router.get("/infinity/proposals/{proposal_id}")
def proposal(request: Request, proposal_id: str) -> dict[str, Any]:
    with _ideas_guard():
        return _proposal_state(request, _svc(request), proposal_id[:40])


@router.post("/infinity/proposals/{proposal_id}/decision")
def decide_proposal(request: Request, proposal_id: str,
                    body: ProposalDecisionIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    with _ideas_guard():
        svc = _svc(request)
        r, idea = svc.proposal(proposal_id[:40])
        view = svc._proposal_view(r, idea)
        if body.proposal_hash != svc.proposal_hash(r):
            raise AppError("proposal_changed", "the proposal differs from the one reviewed",
                           409)
        if view["status"] != "awaiting_approval":
            if view["status"] == "approved" and body.decision == "approve":
                return _proposal_state(request, svc, proposal_id[:40])
            raise AppError("proposal_state", f"the proposal is {view['status']}", 409)
        if idea["status"] in ("rejected", "archived"):
            raise AppError("idea_state", f"the idea is {idea['status']}", 409)
        if body.decision == "reject":
            svc.lab.record_proposal_decision(idea["idea_id"], r["record_id"],
                                             "reject_proposal", actor=actor,
                                             reason=body.reason, extra={})
            return _proposal_state(request, svc, proposal_id[:40])
        if not body.confirm:
            raise AppError("confirmation_required",
                           "approving starts a discovery cycle; send confirm=true", 422)
        launch = r["payload"]["proposal"]["launch"]
        index = svc.dataset_index()
        gone = [d for d in launch["datasets"] + launch["cross_sources"] if d not in index]
        if gone:
            raise AppError("proposal_state", f"datasets no longer stored: {gone}", 409)
        kinds = launch["kinds"]
        svc.rt.check_cross(launch["datasets"], kinds, launch["cross_sources"])
    wf = _wf(request)
    with _ideas_guard():
        ensure_workflows(wf.engine)
        # M13: an approved proposal is admitted under the approver's quota.
        admission = svc.rt.admit_cycle(wf.engine, actor, f"idea-proposal:{r['record_id']}",
                                       max_questions=launch["max_questions"])
        ex, _created = wf.engine.start(
            "infinity.cycle",
            {"datasets": launch["datasets"], "max_questions": launch["max_questions"],
             "seed": launch["seed"], "kinds": kinds, "cross_sources": launch["cross_sources"],
             **admission},
            idempotency_key=f"idea-proposal:{r['record_id']}",
            actor=f"infinity@{actor}",
        )
        svc.lab.record_proposal_decision(
            idea["idea_id"], r["record_id"], "approve_proposal", actor=actor,
            reason=body.reason, extra={"workflow_run_id": ex["id"],
                                       "proposal_hash": body.proposal_hash})
    wf.kick()
    with _ideas_guard():
        return _proposal_state(request, svc, proposal_id[:40])


# ------------------------------------------------- suggestions and agents
@router.post("/infinity/suggestions")
def suggest(request: Request, body: SuggestIn) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    with _ideas_guard():
        made = _svc(request).suggest(f"agent:infinity.idea_analyst@{actor}", body.limit)
    return {"created": made, "note": "AI-suggested ideas are untested ideas, never findings"}


@router.get("/infinity/agents")
def agents(request: Request) -> dict[str, Any]:
    sec = getattr(request.app.state, "security", None)
    reg = getattr(sec, "agents", None)
    out = []
    for r in ROLES:
        row = r.as_dict()
        if reg is not None:
            pol, version = reg.effective(r.agent_id)
            row["governance"] = {"registry": "phase14", "policy_version": version,
                                 "operations": list(pol.operations) if pol else []}
        else:
            row["governance"] = {"registry": "local_fail_closed", "policy_version": 0,
                                 "operations": list(r.allowed_ops)}
        out.append(row)
    return {"roles": out, "count": len(out)}


# ------------------------------------------------- provider intelligence
class RouteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy: str = Field(default="automatic", max_length=20)
    model: str = Field(default="", max_length=200)
    task: str | None = Field(default=None, max_length=40)
    max_tokens: int | None = Field(default=None, ge=1, le=200_000)
    prompt: str = Field(default="", max_length=20_000)
    excluded_providers: list[str] = Field(default_factory=list, max_length=10)


class DiscoveryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(min_length=1, max_length=40)


class CompareIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str = Field(max_length=40)
    question: str = Field(min_length=1, max_length=8000)
    participants: list[Target] = Field(min_length=1, max_length=8)
    synthesizer: Target | None = None
    max_tokens: int = Field(default=800, ge=16, le=4000)


class BenchmarkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    models: list[Target] = Field(min_length=1, max_length=6)
    version: str = Field(default="1", max_length=8)


@router.get("/ai/intelligence/providers")
def providers(request: Request) -> dict[str, Any]:
    return {**_pi(request).status(), "strategies": list(STRATEGIES), "modes": list(MODES)}


@router.post("/ai/intelligence/route")
def route(request: Request, body: RouteIn) -> dict[str, Any]:
    try:
        return _pi(request).explain(strategy=body.strategy, model=body.model, task=body.task,
                                    max_tokens=body.max_tokens, prompt=body.prompt,
                                    excluded=body.excluded_providers)
    except (ContractError, ValueError) as exc:
        raise AppError("invalid_request", str(exc), 400) from exc


@router.post("/ai/intelligence/discovery")
async def discovery(request: Request, body: DiscoveryIn) -> dict[str, Any]:
    actor = _trusted(request, "Provider discovery is")
    try:
        return await _pi(request).discover(body.provider, actor)
    except ContractError as exc:
        raise AppError("provider_not_configured", str(exc), 409) from exc


@router.post("/ai/intelligence/probes")
async def live_test(request: Request, body: Target) -> dict[str, Any]:
    actor = _trusted(request, "Provider probes are")
    try:
        return await _pi(request).live_test(body.provider, body.model, actor)
    except ContractError as exc:
        raise AppError("provider_not_configured", str(exc), 409) from exc


@router.post("/ai/intelligence/compare")
async def compare(request: Request, body: CompareIn) -> dict[str, Any]:
    actor = _trusted(request, "Provider comparisons are")
    try:
        return await _pi(request).compare(
            mode=body.mode, question=body.question,
            participants=[p.model_dump() for p in body.participants],
            synthesizer=body.synthesizer.model_dump() if body.synthesizer else None,
            actor=actor, max_tokens=body.max_tokens)
    except ContractError as exc:
        raise AppError("invalid_request", str(exc), 400) from exc


@router.get("/ai/intelligence/benchmark-dataset")
def benchmark_dataset(request: Request,
                      version: str = Query(default="1", max_length=8)) -> dict[str, Any]:
    from ai.benchmarks import scoring

    try:
        doc = scoring.load(version)
    except ValueError as exc:
        raise AppError("invalid_request", str(exc), 400) from exc
    return {**doc, "categories": list(scoring.CATEGORIES),
            "min_runs_for_ranking": scoring.MIN_RUNS_FOR_RANKING}


@router.post("/ai/intelligence/benchmarks", status_code=202)
def start_benchmark(request: Request, body: BenchmarkIn) -> dict[str, Any]:
    actor = _trusted(request, "Provider benchmarks are")
    _rt(request)  # results are records in the research store
    pi = _pi(request)
    parts = pi.participants([m.model_dump() for m in body.models])
    if not any(p.configured for p in parts):
        raise AppError("provider_not_configured", "none of the selected models is configured",
                       409)
    try:
        pi.benchmark_items(body.version)
    except ValueError as exc:
        raise AppError("invalid_request", str(exc), 400) from exc
    run_id = "bm_" + uuid.uuid4().hex[:20]
    wf = _wf(request)
    with _ideas_guard():
        ensure_workflows(wf.engine)
        ex, created = wf.engine.start(
            "infinity.provider_benchmark",
            {"run_id": run_id, "models": [m.model_dump() for m in body.models],
             "version": body.version},
            idempotency_key=f"bench:{run_id}", actor=f"infinity@{actor}",
        )
    wf.kick()
    return {"run_id": run_id, "created": created, "workflow_run_id": ex["id"],
            "status": ex["status"], "controls": _controls(ex["id"]),
            "not_configured": [{"provider": p.provider, "model": p.model}
                               for p in parts if not p.configured]}


@router.get("/ai/intelligence/benchmarks/{run_id}")
def benchmark(request: Request, run_id: str) -> dict[str, Any]:
    _rt(request)
    try:
        return _pi(request).benchmark_report(run_id[:64])
    except ContractError as exc:
        raise AppError("invalid_request", str(exc), 400) from exc
