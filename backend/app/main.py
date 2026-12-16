from typing import Any

from fastapi import Depends, FastAPI

from app.api.v1.router import api_router
from app.config.settings import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.version import APP_VERSION
from app.middleware.request_id import RequestIdMiddleware
from app.security.enforcement import (
    IdempotentReplay,
    SecurityMiddleware,
    enforce,
    replay_handler,
)
from app.security.runtime import build_security, register_runtime_actions
from app.services import focus_guard
from app.services.agent_runtime import build_orchestrator
from app.services.amqi_runtime import build_amqi
from app.services.discovery_runtime import build_discovery
from app.services.engineering_runtime import build_engineering
from app.services.infinity_runtime import build_infinity
from app.services.knowledge_runtime import build_knowledge
from app.services.memory_runtime import build_memory
from app.services.quant_runtime import build_quant
from app.services.trading_runtime import build_trading
from app.services.web_runtime import build_research
from app.services.workflow_runtime import api_capabilities, build_workflows


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings if settings is not None else get_settings()
    configure_logging(resolved.log_level)
    production = resolved.app_env == "production"
    application = FastAPI(
        title=resolved.app_name,
        version=APP_VERSION,
        # Interactive docs and the schema are not served in production.
        docs_url=None if production else "/api/v1/docs",
        openapi_url=None if production else "/api/v1/openapi.json",
        redoc_url=None,
    )
    application.state.settings = resolved
    security = build_security(resolved)
    application.state.security = security
    application.state.agents = build_orchestrator(resolved)
    application.state.memory = build_memory(resolved)
    application.state.web = build_research(resolved)
    application.state.knowledge = build_knowledge(resolved)
    application.state.engineering = build_engineering(resolved, application.state.memory)
    application.state.discovery = build_discovery(resolved)
    application.state.quant = build_quant(resolved, application.state.discovery)
    application.state.amqi = build_amqi(resolved, application.state.discovery)
    if application.state.discovery is not None:
        # M27: scheduled autonomous scans read the research focus when they fire.
        application.state.discovery.intelligence.focus_source = (
            lambda: focus_guard.targets(application.state)
        )
    application.state.trading = build_trading(resolved, application.state.discovery)
    application.state.infinity = build_infinity(
        resolved, application.state.amqi, application.state.discovery, application.state.quant
    )
    # The API stores and starts workflows; task steps run in the worker.
    application.state.workflows = build_workflows(
        resolved, api_capabilities(resolved, application.state)
    )
    if application.state.infinity is not None and application.state.workflows is not None:
        # M25: programme admission reads the infinity.cycle ledger too.
        application.state.infinity.workflows = application.state.workflows.engine
    _govern(application, security)
    # Startup does not connect to Postgres. Readiness probes on demand and
    # reports not_configured when THANOS_DATABASE_URL is absent.
    application.add_middleware(SecurityMiddleware, get_runtime=lambda: application.state.security)
    application.add_middleware(RequestIdMiddleware)
    install_error_handlers(application)
    application.add_exception_handler(IdempotentReplay, replay_handler)  # type: ignore[arg-type]
    # Every API route passes the route policy check before its handler runs.
    application.include_router(
        api_router, prefix=resolved.api_v1_prefix, dependencies=[Depends(enforce)]
    )
    return application


def _govern(application: FastAPI, security: object) -> None:
    """Attach Phase 14 governance to the engines built above."""
    sec = security  # SecurityRuntime
    agents = getattr(sec, "agents", None)
    state = application.state
    if agents is not None:
        state.agents.governor = agents
        if state.infinity is not None:
            state.infinity.governor = agents
        if state.workflows is not None:
            agents.register_tasks(state.workflows.registry)
            state.workflows.engine.governor = agents
    keys = getattr(sec, "mt5_keys", None)
    if state.trading is not None and keys is not None and keys.configured:
        state.trading.bridge.verifier = keys.verify
        if state.trading.governance is not None:
            state.trading.governance.terminal_trusted = lambda tid: any(
                k["terminal_id"] == tid and k["state"] == "active" for k in keys.list()
            )
    if state.trading is not None and state.trading.governance is not None and sec is not None:

        def on_decision(decision: object, actor: str) -> None:
            d = decision.as_dict()  # type: ignore[attr-defined]
            sec.audit(  # type: ignore[attr-defined]
                actor=actor,
                actor_type="worker" if actor.startswith("worker") else "user",
                action=f"trading.governance.{d['operation']}",
                resource=d["subject"],
                decision="allow" if d["allowed"] else "deny",
                reason=",".join(d["failures"]),
                detail={"failures": d["failures"]},
            )
            if not d["allowed"]:
                sec.record("governance_block", subject=d["subject"], actor=actor, detail=d)  # type: ignore[attr-defined]

        state.trading.governance.on_decision = on_decision
    # Master Plan v1 WP2/WP7/WP8: test bench hooks over stored records only.
    quant = getattr(state, "quant", None)
    tests = getattr(quant, "tests", None) if quant is not None else None
    trading = getattr(state, "trading", None)
    infinity = getattr(state, "infinity", None)
    if tests is not None:
        if trading is not None:
            def _risk_profile() -> dict[str, Any] | None:
                try:
                    profiles = trading.store.risk_profiles()
                except Exception:
                    return None
                if not profiles:
                    return None
                latest = max(profiles, key=lambda p: p.get("created_at") or 0)
                limits = dict(latest.get("limits") or {})
                return limits or None

            def _ladder_state(version: str) -> str | None:
                try:
                    state_name = trading.store.eligibility_state(version)
                except Exception:
                    return None
                return state_name or None

            tests.risk_profile_provider = _risk_profile
            tests.ladder_state_provider = _ladder_state
        if infinity is not None:
            from research.infinity.improve_loop import record_test_report

            tests.on_report = lambda test, report: record_test_report(
                infinity.store, test, report
            )
    register_runtime_actions(sec, state)  # type: ignore[arg-type]



def __getattr__(name: str) -> Any:
    # `uvicorn app.main:app` (the Dockerfile) builds the app from the
    # environment on first access. Importing this module for create_app alone,
    # as the phone's embedded runtime does, no longer builds a second app.
    if name == "app":
        built = create_app()
        globals()["app"] = built
        return built
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
