"""Software engineering engine API (Phase 07).

Endpoints are synchronous: FastAPI runs them in its thread pool. Runs execute
on background threads and are polled. Nothing here is authenticated yet; see
KNOWN_ISSUES.md.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

import httpx
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.engineering.agents import ENGINEERING_AGENTS, SCHEMAS
from ai.engineering.dependencies import assess, query_osv
from ai.engineering.engine import RUN_STATUSES, EngineeringEngine, workflows_view
from ai.engineering.errors import EngineeringError
from ai.engineering.sandbox import DEFAULT_PROGRAMS
from ai.web.errors import WebError
from ai.web.github_lookup import lookup_repo
from app.core.errors import AppError

router = APIRouter(prefix="/engineering")

Operation = dict[str, object]


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=4096)


class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str = Field(min_length=1, max_length=40)
    request: str = Field(min_length=1, max_length=8000)
    workflow_id: str | None = Field(default=None, max_length=8)
    overrides: dict[str, list[dict[str, str]]] | None = None


class RunIn(PlanIn):
    allow_delete: bool = False


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    approver: str = Field(default="local-operator", min_length=1, max_length=80)


class ChangesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operations: list[Operation] = Field(min_length=1, max_length=50)
    allow_delete: bool = False


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operations: list[Operation] = Field(min_length=1, max_length=50)


class WorkspaceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str = Field(min_length=1, max_length=40)


class TestRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    suite_id: str = Field(min_length=1, max_length=200)
    targets: list[str] | None = Field(default=None, max_length=50)
    timeout_seconds: float = Field(default=600.0, gt=0, le=3600)


class DebugIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str | None = Field(default=None, max_length=40)
    output: str = Field(min_length=1, max_length=200_000)


class AssessIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str = Field(min_length=1, max_length=40)
    ecosystem: Literal["pypi", "npm", "maven", "go", "cargo"]
    name: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=100)
    github_owner: str | None = Field(default=None, max_length=100)
    github_repo: str | None = Field(default=None, max_length=100)


def _engine(request: Request) -> EngineeringEngine:
    return request.app.state.engineering


@contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except EngineeringError as exc:
        raise AppError(exc.code, str(exc), status_code=exc.status_code) from exc


@router.get("/health")
def health(request: Request) -> dict[str, object]:
    body = _engine(request).health()
    body["run_statuses"] = list(RUN_STATUSES)
    body["allowed_programs"] = sorted(DEFAULT_PROGRAMS)
    return body


@router.get("/agents")
def agents() -> dict[str, object]:
    return {"agents": [agent.public() for agent in ENGINEERING_AGENTS], "schemas": SCHEMAS}


@router.get("/workflows")
def workflows() -> dict[str, object]:
    return {"workflows": workflows_view()}


@router.get("/projects")
def projects(request: Request) -> dict[str, object]:
    return {"projects": _engine(request).projects()}


@router.post("/projects", status_code=201)
def register(body: ProjectIn, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).register(body.path)


@router.get("/projects/{project_id}")
def project(project_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).project(project_id)


@router.delete("/projects/{project_id}")
def forget(project_id: str, request: Request) -> dict[str, object]:
    with _guard():
        _engine(request).forget(project_id)
    return {"project_id": project_id, "registered": False, "files_touched": False}


@router.get("/projects/{project_id}/profile")
def profile(project_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).profile(project_id)


@router.get("/projects/{project_id}/instructions")
def instructions(project_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).instructions(project_id)


@router.post("/projects/{project_id}/index")
def index(project_id: str, request: Request, refresh: bool = False) -> dict[str, object]:
    with _guard():
        return _engine(request).index_summary(project_id, refresh=refresh)


@router.get("/projects/{project_id}/query")
def query(
    project_id: str,
    request: Request,
    kind: Literal[
        "search",
        "impact",
        "definitions",
        "callers",
        "cycles",
        "duplicates",
        "dead_code",
        "routes",
        "models",
        "tests_for",
    ],
    q: str = "",
) -> dict[str, object]:
    if kind in {"search", "impact", "definitions", "callers", "tests_for"} and not q.strip():
        raise AppError("query_required", f"{kind} needs q", status_code=422)
    with _guard():
        return {"kind": kind, "q": q, "results": _engine(request).query(project_id, kind, q[:500])}


@router.get("/projects/{project_id}/git")
def git_view(project_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).git_view(project_id)


@router.get("/projects/{project_id}/dependencies")
def dependencies(project_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).dependencies(project_id)


@router.post("/projects/{project_id}/review")
def preview_review(project_id: str, body: PreviewIn, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).preview_review(project_id, body.operations)


@router.post("/dependencies/assess")
def dependency_assess(body: AssessIn, request: Request) -> dict[str, object]:
    engine = _engine(request)
    with _guard():
        found = engine.dependencies(body.project_id)
    current = next(
        (
            dep.get("version")
            for dep in found.get("dependencies", [])  # type: ignore[union-attr]
            if str(dep.get("name", "")).lower() == body.name.lower()
        ),
        None,
    )
    repository = None
    advisories = None
    notes = []
    with httpx.Client(timeout=8.0) as client:
        if body.github_owner and body.github_repo:
            try:
                repository = lookup_repo(body.github_owner, body.github_repo, client)
            except WebError as exc:
                notes.append(f"repository lookup: {exc.code}")
        try:
            advisories = query_osv(body.ecosystem, body.name, body.version, client)
        except EngineeringError as exc:
            notes.append(f"advisory lookup: {exc.code}")
    record = assess(
        ecosystem=body.ecosystem,
        name=body.name,
        version=body.version,
        repository=repository,
        advisories=advisories,
        current_version=str(current) if current else None,
        existing=found.get("dependencies", []),  # type: ignore[arg-type]
    )
    record["lookup_notes"] = notes
    return record


@router.post("/plans")
def make_plan(body: PlanIn, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).plan(
            body.project_id, body.request, workflow_id=body.workflow_id, overrides=body.overrides
        )


@router.post("/runs", status_code=202)
def start_run(body: RunIn, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).start_run(
            body.project_id,
            body.request,
            workflow_id=body.workflow_id,
            overrides=body.overrides,
            allow_delete=body.allow_delete,
        )


@router.get("/runs")
def runs(request: Request, project_id: str | None = None) -> dict[str, object]:
    return {"runs": _engine(request).runs(project_id)}


@router.get("/runs/{run_id}")
def run(run_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).run_view(run_id)


@router.post("/runs/{run_id}/cancel")
def cancel(run_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).cancel(run_id)


@router.post("/runs/{run_id}/apply")
def request_apply(run_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).request_apply(run_id)


@router.post("/runs/{run_id}/rollback")
def request_rollback(run_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).request_source_rollback(run_id)


@router.get("/approvals")
def approvals(request: Request, pending: bool = False) -> dict[str, object]:
    return {"approvals": _engine(request).approvals(pending_only=pending)}


@router.post("/approvals/{approval_id}")
def decide(approval_id: str, body: DecisionIn, request: Request) -> dict[str, object]:
    with _guard():
        who = getattr(request.state, "principal", None)
        authed = who is not None and who.kind == "user"
        approver = who.id if authed else body.approver
        out = _engine(request).decide(approval_id, body.decision, approver)
        if authed and isinstance(out, dict):
            out["approver_authenticated"] = True
        return out


@router.get("/workspaces")
def workspaces(request: Request) -> dict[str, object]:
    return {"workspaces": _engine(request).workspace_list()}


@router.post("/workspaces", status_code=201)
def create_workspace(body: WorkspaceIn, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).create_workspace(body.project_id).public()


@router.get("/workspaces/{workspace_id}")
def workspace(workspace_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).workspace_view(workspace_id)


@router.get("/workspaces/{workspace_id}/diff")
def workspace_diff(workspace_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return {"workspace_id": workspace_id, "diff": _engine(request).workspace_diff(workspace_id)}


@router.post("/workspaces/{workspace_id}/changes")
def workspace_changes(workspace_id: str, body: ChangesIn, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).workspace_change(
            workspace_id, body.operations, allow_delete=body.allow_delete
        )


@router.post("/workspaces/{workspace_id}/reset")
def workspace_reset(workspace_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).workspace_reset(workspace_id)


@router.delete("/workspaces/{workspace_id}")
def workspace_cleanup(workspace_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).cleanup_workspace(workspace_id)


@router.get("/workspaces/{workspace_id}/tests")
def suites(workspace_id: str, request: Request) -> dict[str, object]:
    with _guard():
        return {"suites": _engine(request).suites(workspace_id)}


@router.post("/workspaces/{workspace_id}/tests")
def run_tests(workspace_id: str, body: TestRunIn, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).run_suite(
            workspace_id, body.suite_id, targets=body.targets, timeout=body.timeout_seconds
        )


@router.post("/debug/analyze")
def debug(body: DebugIn, request: Request) -> dict[str, object]:
    with _guard():
        return _engine(request).debug(body.project_id, body.output)
