from fastapi import FastAPI

from app.api.v1.router import api_router
from app.config.settings import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.version import APP_VERSION
from app.middleware.request_id import RequestIdMiddleware
from app.services.agent_runtime import build_orchestrator
from app.services.amqi_runtime import build_amqi
from app.services.discovery_runtime import build_discovery
from app.services.engineering_runtime import build_engineering
from app.services.memory_runtime import build_memory
from app.services.quant_runtime import build_quant
from app.services.trading_runtime import build_trading
from app.services.web_runtime import build_research
from app.services.workflow_runtime import api_capabilities, build_workflows


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings if settings is not None else get_settings()
    configure_logging(resolved.log_level)
    application = FastAPI(
        title=resolved.app_name,
        version=APP_VERSION,
        docs_url="/api/v1/docs",
        openapi_url="/api/v1/openapi.json",
        redoc_url=None,
    )
    application.state.settings = resolved
    application.state.agents = build_orchestrator(resolved)
    application.state.memory = build_memory(resolved)
    application.state.web = build_research(resolved)
    application.state.engineering = build_engineering(resolved, application.state.memory)
    application.state.discovery = build_discovery(resolved)
    application.state.quant = build_quant(resolved, application.state.discovery)
    application.state.amqi = build_amqi(resolved, application.state.discovery)
    application.state.trading = build_trading(resolved, application.state.discovery)
    # The API stores and starts workflows; task steps run in the worker.
    application.state.workflows = build_workflows(
        resolved, api_capabilities(resolved, application.state)
    )
    # Startup does not connect to Postgres. Readiness probes on demand and
    # reports not_configured when THANOS_DATABASE_URL is absent.
    application.add_middleware(RequestIdMiddleware)
    install_error_handlers(application)
    application.include_router(api_router, prefix=resolved.api_v1_prefix)
    return application


app = create_app()
