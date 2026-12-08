from fastapi import APIRouter, Query, Request, Response

from app.core.version import APP_VERSION
from app.database.session import probe_database
from app.schemas.health import HealthResponse, ReadinessResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health(request: Request, verbose: bool = Query(default=False)) -> HealthResponse:
    settings = request.app.state.settings
    return HealthResponse(
        status="ok",
        service="thanos-ai",
        version=APP_VERSION,
        environment=settings.app_env if verbose else None,
    )


@router.get("/ready", response_model=ReadinessResponse)
def ready(request: Request, response: Response) -> ReadinessResponse:
    settings = request.app.state.settings
    database = probe_database(settings.database_url)
    # The process can serve traffic without a database in non-production.
    # ``not_configured`` is not reported as a successful database connection.
    status = "ready" if database in {"ok", "not_configured"} else "not_ready"
    if status == "not_ready":
        response.status_code = 503
    return ReadinessResponse(
        status=status,
        checks={"config": "ok", "database": database},
    )
