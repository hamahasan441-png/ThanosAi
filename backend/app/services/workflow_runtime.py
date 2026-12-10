"""Workflow engine wiring.

The API process validates, stores and starts workflows and answers reads; it
never runs task steps. Steps run in the worker process
(``python -m app.workers.main``), which builds its own capability objects:

- agents and web research use in-memory stores in the worker, so the worker
  cannot overwrite the API's state files; their results are copied into the
  step output;
- engineering is rebuilt read-only for each call from the shared state file;
- discovery and chart intelligence share the research database, so their
  job ids are valid in both processes;
- the quant lab (Phase 11) shares the research database and dataset store,
  so acquisitions and experiment runs created by the API are advanced here;
- AMQI X (Phase 12) programs share the research database and dataset store;
- paper trading accounts (Phase 13) share the research database and dataset
  store; the worker has no broker connection.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ai.agents.engine import Limits, Orchestrator
from ai.agents.store import RunStore
from ai.web.fetch import fetch_page
from ai.web.research import ResearchStore
from ai.web.search import router_from_key
from ai.workflows.adapters import Capabilities, build_registry
from ai.workflows.engine import WorkflowEngine
from ai.workflows.queue import QueueUnavailable, RedisStreamQueue, relay
from ai.workflows.registry import TaskRegistry
from ai.workflows.scheduler import Scheduler
from ai.workflows.storage import Store
from app.config.settings import Settings
from app.services.agent_runtime import GatewayCaller
from app.services.amqi_runtime import build_amqi
from app.services.discovery_runtime import build_discovery
from app.services.engineering_runtime import build_engineering
from app.services.infinity_runtime import build_infinity
from app.services.memory_runtime import build_memory
from app.services.quant_runtime import build_quant
from app.services.trading_runtime import build_trading


@dataclass
class WorkflowRuntime:
    engine: WorkflowEngine
    scheduler: Scheduler
    registry: TaskRegistry
    backend: str  # sqlite | postgresql
    queue: RedisStreamQueue | None = None

    def kick(self) -> None:
        """Best-effort publish right after the API commits, so a worker
        parked on a blocking read wakes at once. If Redis is down the rows
        stay in the outbox and a worker relays them later."""
        if self.queue is None:
            return
        try:
            relay(self.engine, self.queue, 50)
        except QueueUnavailable:
            pass


def workflow_url(settings: Settings) -> str | None:
    return settings.workflow_url or settings.database_url


def _search_key(settings: Settings) -> str | None:
    if settings.brave_search_api_key is None:
        return None
    return settings.brave_search_api_key.get_secret_value()


def api_capabilities(settings: Settings, state: Any) -> Capabilities:
    """What the worker will be able to run, from the same settings. The API
    only reads ``configured`` from these; it never executes them."""
    return Capabilities(
        agents=state.agents,
        web=state.web if _search_key(settings) else None,
        fetch=fetch_page,
        memory=state.memory,
        engineering=(lambda: state.engineering) if settings.engineering_roots.strip() else None,
        discovery=state.discovery,
        quant=getattr(state, "quant", None),
        amqi=getattr(state, "amqi", None),
        trading=getattr(state, "trading", None),
        infinity=getattr(state, "infinity", None),
    )


def worker_capabilities(settings: Settings) -> Capabilities:
    memory = build_memory(settings)
    key = _search_key(settings)
    engineering = None
    if settings.engineering_roots.strip():

        def engineering() -> Any:
            return build_engineering(settings, memory)

    discovery = build_discovery(settings)
    amqi = build_amqi(settings, discovery)
    return Capabilities(
        agents=Orchestrator(RunStore(None), GatewayCaller(settings), Limits()),
        web=ResearchStore(router_from_key(key), fetch_page, None) if key else None,
        fetch=fetch_page,
        memory=memory,
        engineering=engineering,
        discovery=discovery,
        quant=build_quant(settings, discovery),
        amqi=amqi,
        trading=build_trading(settings, discovery),
        infinity=build_infinity(settings, amqi, discovery),
    )


def build_workflows(settings: Settings, caps: Capabilities) -> WorkflowRuntime | None:
    url = workflow_url(settings)
    if not url:
        return None
    # SQLite creates its tables; PostgreSQL uses Alembic 0005_workflows.
    store = Store(url, create=url.startswith("sqlite"))
    registry = build_registry(caps)
    engine = WorkflowEngine(store, registry)
    queue = RedisStreamQueue.from_url(settings.redis_url) if settings.redis_url else None
    return WorkflowRuntime(engine, Scheduler(engine), registry, store.dialect, queue)
