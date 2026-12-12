from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.web.actions import gate
from ai.web.errors import WebError
from ai.web.fetch import fetch_page
from ai.web.github_lookup import lookup_repo
from app.core.errors import AppError

router = APIRouter(prefix="/web")


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str = Field(min_length=1, max_length=80)
    query: str = Field(min_length=1, max_length=500)


class ResearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str = Field(min_length=1, max_length=80)
    objective: str = Field(min_length=1, max_length=2000)
    mode: Literal[
        "quick",
        "standard",
        "deep",
        "academic",
        "technical",
        "competitive",
        "investigative",
        "monitor",
    ] = "standard"


class InspectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str
    url: str
    from_search: bool = False
    claim_key: str | None = None


class FetchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str


class ActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str
    approved: bool = False


class GithubIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner: str
    repo: str


class MonitorIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str
    url: str


def _guard(exc: WebError) -> None:
    wait = getattr(exc, "retry_after", None)
    details = {"retry_after_s": round(wait)} if isinstance(wait, (int, float)) else None
    raise AppError(exc.code, str(exc), status_code=exc.status_code, details=details) from exc


@router.get("/health")
def health(request: Request) -> dict[str, object]:
    store = request.app.state.web
    names = store.router.names()
    return {
        "search": ",".join(names) if names else "not_configured",
        "search_providers": store.router.status(),
        "searches_per_hour": store.router.per_window,
        "browser": "http_read",
        "playwright": "not_installed",
        "crawl4ai": "not_integrated",
        "browser_use": "not_integrated",
        "live_search_tested": False,
    }


@router.post("/search")
def search(body: SearchIn, request: Request) -> dict[str, object]:
    try:
        return request.app.state.web.router.search(body.query, owner_id=body.owner_id)
    except WebError as exc:
        _guard(exc)
        raise


@router.post("/research")
def start_research(body: ResearchIn, request: Request) -> dict[str, object]:
    try:
        return request.app.state.web.start(body.owner_id, body.objective, body.mode)
    except WebError as exc:
        _guard(exc)
        raise


@router.post("/research/{research_id}/inspect")
def inspect(research_id: str, body: InspectIn, request: Request) -> dict[str, object]:
    try:
        return request.app.state.web.inspect(
            body.owner_id,
            research_id,
            body.url,
            from_search=body.from_search,
            claim_key=body.claim_key,
        )
    except WebError as exc:
        _guard(exc)
        raise


@router.get("/research/{research_id}/report")
def report(research_id: str, owner_id: str, request: Request) -> dict[str, object]:
    try:
        return request.app.state.web.report(owner_id, research_id)
    except WebError as exc:
        _guard(exc)
        raise


@router.post("/fetch")
def fetch(body: FetchIn) -> dict[str, object]:
    try:
        return fetch_page(body.url)
    except WebError as exc:
        _guard(exc)
        raise


@router.post("/actions")
def act(body: ActionIn) -> dict[str, object]:
    try:
        level = gate(body.action, approved=body.approved)
    except WebError as exc:
        _guard(exc)
        raise
    return {"action": body.action, "permission": level, "executed": False}


@router.post("/github")
def github(body: GithubIn) -> dict[str, object]:
    import httpx

    try:
        with httpx.Client(timeout=8.0) as client:
            return lookup_repo(body.owner, body.repo, client)
    except WebError as exc:
        _guard(exc)
        raise


@router.post("/monitors")
def watch(body: MonitorIn, request: Request) -> dict[str, object]:
    try:
        return request.app.state.web.watch(body.owner_id, body.url)
    except WebError as exc:
        _guard(exc)
        raise


@router.post("/monitors/{monitor_id}/check")
def check_monitor(monitor_id: str, owner_id: str, request: Request) -> dict[str, object]:
    try:
        return request.app.state.web.check(owner_id, monitor_id)
    except WebError as exc:
        _guard(exc)
        raise
