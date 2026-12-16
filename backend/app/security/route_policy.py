# ruff: noqa: E501  (one route per line keeps the inventory reviewable)
"""Route security inventory: every HTTP route and its policy.

Every (method, path) the application serves must appear here. A route that is
missing is refused (403 ``no_route_policy``) and ``test_route_inventory``
fails, so a new endpoint cannot ship without a decision about it.

Columns:
* auth: ``public`` (no identity: health, readiness, login, docs outside
  production), ``authenticated`` (bearer session or service token), or
  ``bridge`` (MT5 HMAC signature v2, checked by the bridge itself);
* permission: the RBAC permission the principal needs; ``self`` means any
  authenticated identity acting on its own account;
* mutation: ``read``, ``compute`` (no lasting change except records of the
  computation), ``write``, or ``admin`` (consequential; an Idempotency-Key
  header is required when authentication is enforced);
* rate: ``default``, ``heavy`` (expensive work), ``auth`` (credential
  guessing surface) or ``bridge`` (terminal telemetry);
* audit: whether the request and its outcome go to the audit chain. Every
  denial is audited whatever this says.

Paths are relative to ``/api/v1`` except the documentation routes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

AUTH_LEVELS = ("public", "authenticated", "bridge")
MUTATIONS = ("read", "compute", "write", "admin")
RATE_CLASSES = ("default", "heavy", "auth", "bridge")


@dataclass(frozen=True)
class R:
    auth: str
    permission: str | None
    mutation: str
    rate: str
    audit: bool

    @property
    def idempotency_required(self) -> bool:
        return self.mutation == "admin"


POLICY: dict[tuple[str, str], R] = {
    ("GET", "/api/v1/openapi.json"): R("public", None, "read", "default", False),
    ("GET", "/api/v1/docs"): R("public", None, "read", "default", False),
    ("GET", "/docs/oauth2-redirect"): R("public", None, "read", "default", False),
    ("GET", "/health"): R("public", None, "read", "default", False),
    ("GET", "/ready"): R("public", None, "read", "default", False),
    ("GET", "/ai/providers"): R("authenticated", "system:read", "read", "default", False),
    ("GET", "/ai/models"): R("authenticated", "system:read", "read", "default", False),
    ("GET", "/ai/models/selection"): R("authenticated", "system:read", "read", "default", False),
    ("PUT", "/ai/models/selection/{provider}"): R("authenticated", "agents:configure", "write", "default", True),
    ("POST", "/ai/chat"): R("authenticated", "ai:invoke", "compute", "heavy", True),
    ("POST", "/ai/chat/stream"): R("authenticated", "ai:invoke", "compute", "heavy", True),
    ("GET", "/market/candles"): R("authenticated", "system:read", "read", "default", False),
    ("GET", "/agents"): R("authenticated", "agents:read", "read", "default", False),
    ("GET", "/agents/health"): R("authenticated", "agents:read", "read", "default", False),
    ("GET", "/agents/metrics"): R("authenticated", "agents:read", "read", "default", False),
    ("GET", "/agents/approvals"): R("authenticated", "agents:read", "read", "default", False),
    ("POST", "/agents/approvals/{approval_id}"): R(
        "authenticated", "agents:approve", "admin", "default", True
    ),
    ("GET", "/agents/runs"): R("authenticated", "agents:read", "read", "default", False),
    ("POST", "/agents/runs"): R("authenticated", "agents:run", "write", "heavy", True),
    ("GET", "/agents/runs/{run_id}"): R("authenticated", "agents:read", "read", "default", False),
    ("POST", "/agents/runs/{run_id}/cancel"): R(
        "authenticated", "agents:run", "write", "heavy", True
    ),
    ("POST", "/agents/runs/{run_id}/retry"): R(
        "authenticated", "agents:run", "write", "heavy", True
    ),
    ("GET", "/agents/{agent_id}"): R("authenticated", "agents:read", "read", "default", False),
    ("PUT", "/agents/{agent_id}"): R("authenticated", "agents:configure", "admin", "default", True),
    ("GET", "/memory/health"): R("authenticated", "memory:read", "read", "default", False),
    ("GET", "/memory/stats"): R("authenticated", "memory:read", "read", "default", False),
    ("POST", "/memory/search"): R("authenticated", "memory:read", "compute", "default", True),
    ("POST", "/memory/rag"): R("authenticated", "memory:read", "compute", "heavy", True),
    ("POST", "/memory/sweep"): R("authenticated", "memory:write", "admin", "default", True),
    ("POST", "/memory/export"): R("authenticated", "memory:write", "compute", "heavy", True),
    ("POST", "/memory/import"): R("authenticated", "memory:write", "admin", "default", True),
    ("POST", "/memory/edges"): R("authenticated", "memory:write", "write", "default", True),
    ("GET", "/memory/graph"): R("authenticated", "memory:read", "read", "default", False),
    ("GET", "/memory"): R("authenticated", "memory:read", "read", "default", False),
    ("POST", "/memory"): R("authenticated", "memory:write", "write", "default", True),
    ("GET", "/memory/{memory_id}"): R("authenticated", "memory:read", "read", "default", False),
    ("POST", "/memory/{memory_id}/archive"): R(
        "authenticated", "memory:write", "write", "default", True
    ),
    ("DELETE", "/memory/{memory_id}"): R("authenticated", "memory:write", "admin", "default", True),
    ("POST", "/memory/{memory_id}/promote"): R(
        "authenticated", "memory:write", "write", "default", True
    ),
    ("POST", "/memory/{memory_id}/vectors"): R(
        "authenticated", "memory:write", "write", "default", True
    ),
    ("GET", "/web/health"): R("authenticated", "web:read", "read", "default", False),
    ("POST", "/web/search"): R("authenticated", "web:fetch", "compute", "heavy", True),
    ("POST", "/web/research"): R("authenticated", "web:fetch", "compute", "heavy", True),
    ("POST", "/web/research/{research_id}/inspect"): R(
        "authenticated", "web:fetch", "compute", "heavy", True
    ),
    ("GET", "/web/research/{research_id}/report"): R(
        "authenticated", "web:read", "read", "default", False
    ),
    ("POST", "/web/fetch"): R("authenticated", "web:fetch", "compute", "heavy", True),
    ("POST", "/web/actions"): R("authenticated", "web:fetch", "compute", "heavy", True),
    ("POST", "/web/github"): R("authenticated", "web:fetch", "compute", "heavy", True),
    ("POST", "/web/monitors"): R("authenticated", "web:fetch", "compute", "heavy", True),
    ("POST", "/web/monitors/{monitor_id}/check"): R(
        "authenticated", "web:fetch", "compute", "heavy", True
    ),
    ("GET", "/engineering/health"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("GET", "/engineering/agents"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("GET", "/engineering/workflows"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("GET", "/engineering/projects"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("POST", "/engineering/projects"): R(
        "authenticated", "engineering:run", "write", "heavy", True
    ),
    ("GET", "/engineering/projects/{project_id}"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("DELETE", "/engineering/projects/{project_id}"): R(
        "authenticated", "engineering:run", "admin", "default", True
    ),
    ("GET", "/engineering/projects/{project_id}/profile"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("GET", "/engineering/projects/{project_id}/instructions"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("POST", "/engineering/projects/{project_id}/index"): R(
        "authenticated", "engineering:run", "write", "heavy", True
    ),
    ("GET", "/engineering/projects/{project_id}/query"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("GET", "/engineering/projects/{project_id}/git"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("GET", "/engineering/projects/{project_id}/dependencies"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("POST", "/engineering/projects/{project_id}/review"): R(
        "authenticated", "engineering:run", "write", "heavy", True
    ),
    ("POST", "/engineering/dependencies/assess"): R(
        "authenticated", "engineering:run", "write", "heavy", True
    ),
    ("POST", "/engineering/plans"): R("authenticated", "engineering:run", "write", "heavy", True),
    ("POST", "/engineering/runs"): R("authenticated", "engineering:run", "write", "heavy", True),
    ("GET", "/engineering/runs"): R("authenticated", "engineering:read", "read", "default", False),
    ("GET", "/engineering/runs/{run_id}"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("POST", "/engineering/runs/{run_id}/cancel"): R(
        "authenticated", "engineering:run", "write", "heavy", True
    ),
    ("POST", "/engineering/runs/{run_id}/apply"): R(
        "authenticated", "engineering:approve", "admin", "default", True
    ),
    ("POST", "/engineering/runs/{run_id}/rollback"): R(
        "authenticated", "engineering:approve", "admin", "default", True
    ),
    ("GET", "/engineering/approvals"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("POST", "/engineering/approvals/{approval_id}"): R(
        "authenticated", "engineering:approve", "admin", "default", True
    ),
    ("GET", "/engineering/workspaces"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("POST", "/engineering/workspaces"): R(
        "authenticated", "engineering:run", "write", "heavy", True
    ),
    ("GET", "/engineering/workspaces/{workspace_id}"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("GET", "/engineering/workspaces/{workspace_id}/diff"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("POST", "/engineering/workspaces/{workspace_id}/changes"): R(
        "authenticated", "engineering:run", "write", "heavy", True
    ),
    ("POST", "/engineering/workspaces/{workspace_id}/reset"): R(
        "authenticated", "engineering:run", "admin", "default", True
    ),
    ("DELETE", "/engineering/workspaces/{workspace_id}"): R(
        "authenticated", "engineering:run", "admin", "default", True
    ),
    ("GET", "/engineering/workspaces/{workspace_id}/tests"): R(
        "authenticated", "engineering:read", "read", "default", False
    ),
    ("POST", "/engineering/workspaces/{workspace_id}/tests"): R(
        "authenticated", "engineering:run", "write", "heavy", True
    ),
    ("POST", "/engineering/debug/analyze"): R(
        "authenticated", "engineering:run", "write", "heavy", True
    ),
    ("GET", "/discovery/status"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/discovery/agents"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/discovery/datasets"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/discovery/datasets/csv"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/discovery/datasets/synthetic"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("GET", "/discovery/datasets/{dataset_id}/{version}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/discovery/datasets/resample"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/discovery/chart"): R("authenticated", "research:write", "write", "heavy", True),
    ("POST", "/discovery/patterns"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/discovery/patterns/stored"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/discovery/causal"): R("authenticated", "research:write", "write", "heavy", True),
    ("POST", "/discovery/backtests"): R("authenticated", "research:write", "write", "heavy", True),
    ("POST", "/discovery/backtests/render"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/discovery/replay"): R("authenticated", "research:write", "write", "heavy", True),
    ("POST", "/discovery/adversarial"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/discovery/portfolio"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/discovery/negative"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/discovery/strategies"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/discovery/strategies/{version_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/discovery/lineage/{strategy_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/discovery/strategies/{version_id}/promote"): R(
        "authenticated", "research:write", "admin", "default", True
    ),
    ("POST", "/discovery/cycles"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/discovery/cycles"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/discovery/cycles/{cycle_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/discovery/cycles/{cycle_id}/cancel"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/discovery/cycles/{cycle_id}/resume"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("GET", "/discovery/experiments"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/discovery/audit"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/intelligence/status"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/intelligence/evidence-levels"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/intelligence/sessions"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/intelligence/research"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/intelligence/autonomous/scan"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/intelligence/autonomous/{action}"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("GET", "/intelligence/universe"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/intelligence/jobs"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/intelligence/jobs/{job_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/intelligence/jobs/{job_id}/{action}"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/intelligence/schedules"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("GET", "/intelligence/schedules"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/intelligence/schedules/{schedule_id}/{action}"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/intelligence/acquire"): R("authenticated", "data:acquire", "write", "heavy", True),
    ("GET", "/intelligence/profiles"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/intelligence/patterns"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/intelligence/patterns/{pattern_key}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/intelligence/patterns/{pattern_key}/view"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/intelligence/patterns/{pattern_key}/review"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("GET", "/intelligence/hypotheses"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/intelligence/relationships"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/intelligence/negative-knowledge"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/intelligence/rankings"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/intelligence/lineage/{kind}/{node_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/intelligence/reports"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/intelligence/reports/{report_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/intelligence/context/{instrument}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/intelligence/chart"): R("authenticated", "research:read", "compute", "heavy", True),
    ("POST", "/intelligence/chart/html"): R(
        "authenticated", "research:read", "compute", "heavy", True
    ),
    ("POST", "/intelligence/replay"): R("authenticated", "research:read", "compute", "heavy", True),
    ("POST", "/intelligence/regimes/timeline"): R(
        "authenticated", "research:read", "compute", "heavy", True
    ),
    ("POST", "/intelligence/challenge"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("GET", "/intelligence/dashboard"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/workflow-system"): R("authenticated", "workflow:read", "read", "default", False),
    ("GET", "/workflow-tasks"): R("authenticated", "workflow:read", "read", "default", False),
    ("GET", "/workflows"): R("authenticated", "workflow:read", "read", "default", False),
    ("POST", "/workflows"): R("authenticated", "workflow:define", "admin", "default", True),
    ("POST", "/workflows/validate"): R(
        "authenticated", "workflow:read", "compute", "default", True
    ),
    ("GET", "/workflows/{workflow_id}"): R(
        "authenticated", "workflow:read", "read", "default", False
    ),
    ("PUT", "/workflows/{workflow_id}"): R(
        "authenticated", "workflow:define", "admin", "default", True
    ),
    ("POST", "/workflows/{workflow_id}/validate"): R(
        "authenticated", "workflow:read", "compute", "default", True
    ),
    ("POST", "/workflows/{workflow_id}/{action}"): R(
        "authenticated", "workflow:run", "write", "default", True
    ),
    ("GET", "/workflow-runs"): R("authenticated", "workflow:read", "read", "default", False),
    ("GET", "/workflow-runs/{run_id}"): R(
        "authenticated", "workflow:read", "read", "default", False
    ),
    ("GET", "/workflow-runs/{run_id}/steps"): R(
        "authenticated", "workflow:read", "read", "default", False
    ),
    ("GET", "/workflow-runs/{run_id}/events"): R(
        "authenticated", "workflow:read", "read", "default", False
    ),
    ("POST", "/workflow-runs/{run_id}/steps/{step_id}/resolve"): R(
        "authenticated", "workflow:approve", "admin", "default", True
    ),
    ("POST", "/workflow-runs/{run_id}/{action}"): R(
        "authenticated", "workflow:run", "write", "default", True
    ),
    ("GET", "/workflow-approvals"): R("authenticated", "workflow:read", "read", "default", False),
    ("GET", "/workflow-approvals/{approval_id}"): R(
        "authenticated", "workflow:read", "read", "default", False
    ),
    ("POST", "/workflow-approvals/{approval_id}/{decision}"): R(
        "authenticated", "workflow:approve", "admin", "default", True
    ),
    ("GET", "/workflow-schedules"): R("authenticated", "workflow:read", "read", "default", False),
    ("POST", "/workflow-schedules"): R(
        "authenticated", "workflow:define", "admin", "default", True
    ),
    ("GET", "/workflow-schedules/{schedule_id}"): R(
        "authenticated", "workflow:read", "read", "default", False
    ),
    ("POST", "/workflow-schedules/{schedule_id}/{action}"): R(
        "authenticated", "workflow:define", "admin", "default", True
    ),
    ("GET", "/workflow-events"): R("authenticated", "workflow:read", "read", "default", False),
    ("GET", "/workflow-events/{event_id}"): R(
        "authenticated", "workflow:read", "read", "default", False
    ),
    ("POST", "/workflow-events"): R("authenticated", "workflow:run", "write", "default", True),
    ("GET", "/workflow-subscriptions"): R(
        "authenticated", "workflow:read", "read", "default", False
    ),
    ("POST", "/workflow-subscriptions"): R(
        "authenticated", "workflow:define", "admin", "default", True
    ),
    ("POST", "/workflow-subscriptions/{subscription_id}/{action}"): R(
        "authenticated", "workflow:define", "admin", "default", True
    ),
    ("GET", "/workflow-dead-letters"): R(
        "authenticated", "workflow:read", "read", "default", False
    ),
    ("GET", "/quant/status"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/instruments"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/instruments/{symbol}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/quant/instruments/{symbol}/coverage"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/quant/providers"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/providers/{provider_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/quant/providers/{provider_id}/health"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/quant/acquisitions"): R("authenticated", "data:acquire", "write", "heavy", True),
    ("GET", "/quant/acquisitions"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/acquisitions/{acquisition_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/quant/acquisitions/{acquisition_id}/cancel"): R(
        "authenticated", "data:acquire", "write", "heavy", True
    ),
    ("POST", "/quant/acquisitions/{acquisition_id}/resume"): R(
        "authenticated", "data:acquire", "write", "heavy", True
    ),
    ("POST", "/quant/feeds"): R("authenticated", "data:acquire", "write", "heavy", True),
    ("GET", "/quant/feeds"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/feeds/{feed_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/quant/feeds/{feed_id}/pause"): R(
        "authenticated", "data:acquire", "write", "heavy", True
    ),
    ("POST", "/quant/feeds/{feed_id}/resume"): R(
        "authenticated", "data:acquire", "write", "heavy", True
    ),
    ("POST", "/quant/feeds/{feed_id}/stop"): R(
        "authenticated", "data:acquire", "write", "heavy", True
    ),
    ("POST", "/quant/feeds/{feed_id}/snapshot"): R(
        "authenticated", "data:acquire", "write", "heavy", True
    ),
    ("GET", "/quant/catalogue"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/quant/microstructure"): R(
        "authenticated", "research:read", "compute", "heavy", True
    ),
    ("GET", "/quant/resolve"): R("authenticated", "research:read", "read", "default", False),
    # M24: tick replay (paper only) and measured costs on research rows.
    ("POST", "/quant/replays"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/quant/replays"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/replays/{replay_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/quant/replays/{replay_id}/frames"): R(
        "authenticated", "research:read", "read", "heavy", False
    ),
    ("POST", "/quant/costs"): R("authenticated", "research:read", "compute", "heavy", True),
    # M27: research focus (target pairs and timeframes) and the cross-source check.
    ("GET", "/quant/focus/options"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/focus"): R("authenticated", "research:read", "read", "default", False),
    ("PUT", "/quant/focus"): R("authenticated", "research:write", "write", "default", True),
    ("POST", "/quant/focus/{symbol}/acquire"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/quant/acquire-best"): R("authenticated", "data:acquire", "write", "heavy", True),
    ("GET", "/quant/acquire-best/status"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/quant/crosscheck"): R("authenticated", "research:read", "compute", "heavy", True),
    # Master Plan v1 WP2/WP3: test bench requests and immutable hashed reports.
    ("POST", "/quant/tests"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/quant/tests"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/tests/{test_id}"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/tests/{test_id}/report"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/tests/{test_id}/trades"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/quant/tests/{test_id}/reproduce"): R("authenticated", "research:write", "compute", "heavy", True),
    ("GET", "/quant/command/summary"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/datasets"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/datasets/{dataset_id}/{version}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/quant/datasets/{dataset_id}/{version}/quality"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/quant/datasets/{dataset_id}/{version}/lineage"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/quant/datasets/{dataset_id}/{version}/coverage"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/quant/experiments"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/quant/experiments"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/quant/experiments/{experiment_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/quant/experiments/{experiment_id}/run"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("GET", "/quant/experiments/{experiment_id}/results"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/quant/experiments/{experiment_id}/reproducibility"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/quant/experiments/{experiment_id}/report"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/quant/runs/{run_id}"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/quant/runs/{run_id}/cancel"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/quant/comparisons"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/quant/comparisons/{comparison_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/quant/multimarket"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/amqi/status"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/amqi/policy"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/amqi/opportunities"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/amqi/programs"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/amqi/programs"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/amqi/programs/{program_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/amqi/programs/{program_id}/pause"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/amqi/programs/{program_id}/resume"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/amqi/programs/{program_id}/cancel"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("GET", "/knowledge/catalog"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/knowledge/catalog/{entry_id}"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/knowledge/documents"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/knowledge/documents"): R("authenticated", "research:write", "write", "default", True),
    ("GET", "/knowledge/documents/{doc_id}"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/knowledge/documents/{doc_id}/history"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/knowledge/contradictions"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/knowledge/outdated"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/knowledge/fundamentals/available"): R("authenticated", "research:read", "compute", "default", True),
    ("POST", "/reasoning/analyze"): R("authenticated", "research:read", "compute", "default", True),
    ("GET", "/amqi/knowledge"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/amqi/knowledge/{record_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/amqi/hypotheses/{hypothesis_id}/transitions"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/amqi/lifecycle"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/amqi/trials"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/amqi/decisions"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/amqi/genomes/similar"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/amqi/time-machine"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/amqi/synthetic/scenarios"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/amqi/synthetic"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/amqi/calibration"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/amqi/experiments"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/amqi/experiments/{experiment_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/amqi/experiments/{experiment_id}/reproduce"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/amqi/narrate"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/infinity/status"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/infinity/cycles"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/infinity/cycles"): R("authenticated", "research:read", "read", "default", False),
    # Infinity M13: compute capacity, limits and the caller's own quota usage.
    ("GET", "/infinity/compute"): R("authenticated", "research:read", "read", "default", False),
    # Infinity M14: the static catalogue of model templates.
    ("GET", "/infinity/templates"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/infinity/physics/profile"): R(
        "authenticated", "research:read", "compute", "heavy", True
    ),
    ("GET", "/infinity/questions"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/hypotheses"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/records/{record_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/infinity/search"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/contradictions"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/infinity/as-of"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/meta/performance"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/infinity/meta/allocation"): R(
        "authenticated", "research:write", "compute", "default", True
    ),
    ("POST", "/infinity/verifications"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("GET", "/infinity/verifications"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/infinity/verifications/{run_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/infinity/verifications/{report_id}/reproduce"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("POST", "/infinity/calibrations"): R(
        "authenticated", "research:write", "write", "heavy", True
    ),
    ("GET", "/infinity/calibrations"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    # Infinity M25: research programmes over a live feed (pre-registration,
    # forward holdouts, verification). They never promote or trade.
    ("POST", "/infinity/programs"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/infinity/programs"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/programs/{program_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("POST", "/infinity/programs/{program_id}/pause"): R(
        "authenticated", "research:write", "write", "default", True
    ),
    ("POST", "/infinity/programs/{program_id}/resume"): R(
        "authenticated", "research:write", "write", "default", True
    ),
    ("POST", "/infinity/programs/{program_id}/stop"): R(
        "authenticated", "research:write", "write", "default", True
    ),
    ("POST", "/infinity/programs/{program_id}/step"): R(
        "authenticated", "research:write", "compute", "heavy", True
    ),
    ("POST", "/infinity/holdouts"): R("authenticated", "research:write", "write", "default", True),
    ("POST", "/infinity/holdouts/{holdout_id}/retire"): R(
        "authenticated", "research:write", "write", "default", True
    ),
    ("GET", "/infinity/holdouts"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/holdouts/{holdout_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    # Infinity M15: Strategy DNA. Invention runs in the worker; the package
    # route only builds a body (Phase 13 registration stays on /trading).
    ("POST", "/infinity/strategies"): R(
        "authenticated", "research:write", "compute", "heavy", True
    ),
    ("GET", "/infinity/strategies"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/strategies/{dna_id}"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    ("GET", "/infinity/strategies/{dna_id}/package"): R(
        "authenticated", "research:read", "read", "default", False
    ),
    # Master Plan v1 WP6/WP7/WP8: focus run, filtered graph, improve summary.
    ("POST", "/infinity/focus-run"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/infinity/graph"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/improve/summary"): R("authenticated", "research:read", "read", "default", False),
    # Infinity M16: self-improvement proposals. The gate runs in the Docker
    # sandbox (engineering:run); the decision is engineering:approve, admin
    # (Idempotency-Key), refused for the proposer, and applies nothing.
    # Infinity M17: the Live Cognition Observatory (read-only; workflow items
    # only with workflow:read as well).
    ("GET", "/observatory/snapshot"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/observatory/feed"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/observatory/stream"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/improvements"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/infinity/improvements"): R("authenticated", "research:write", "write", "default", True),
    ("GET", "/infinity/improvements/{proposal_id}"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/infinity/improvements/{proposal_id}/evaluate"): R("authenticated", "engineering:run", "compute", "heavy", True),
    ("POST", "/infinity/improvements/{proposal_id}/decision"): R("authenticated", "engineering:approve", "admin", "default", True),
    ("GET", "/infinity/improvements/{proposal_id}/patch"): R("authenticated", "research:read", "read", "default", True),
    # Infinity M12: Idea & Hypothesis Lab. Provider calls also need ai:invoke
    # (checked in the handler when a review asks for providers).
    ("GET", "/infinity/ideas"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/infinity/ideas"): R("authenticated", "research:write", "write", "default", True),
    ("GET", "/infinity/ideas/{idea_id}"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/ideas/{idea_id}/history"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/infinity/ideas/{idea_id}/versions"): R("authenticated", "research:write", "write", "default", True),
    ("POST", "/infinity/ideas/{idea_id}/decisions"): R("authenticated", "research:write", "write", "default", True),
    ("POST", "/infinity/ideas/{idea_id}/interpretations"): R("authenticated", "research:write", "compute", "default", True),
    ("POST", "/infinity/ideas/{idea_id}/hypotheses"): R("authenticated", "research:write", "compute", "default", True),
    ("POST", "/infinity/ideas/{idea_id}/hypotheses/{candidate_id}/formalize"): R("authenticated", "research:write", "write", "default", True),
    ("POST", "/infinity/ideas/{idea_id}/reviews"): R("authenticated", "research:write", "write", "heavy", True),
    ("GET", "/infinity/ideas/{idea_id}/reviews/{session_id}"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/infinity/ideas/{idea_id}/proposals"): R("authenticated", "research:write", "write", "default", True),
    ("GET", "/infinity/proposals"): R("authenticated", "research:read", "read", "default", False),
    ("GET", "/infinity/proposals/{proposal_id}"): R("authenticated", "research:read", "read", "default", False),
    ("POST", "/infinity/proposals/{proposal_id}/decision"): R("authenticated", "research:write", "admin", "heavy", True),
    ("POST", "/infinity/suggestions"): R("authenticated", "research:write", "write", "default", True),
    ("GET", "/infinity/agents"): R("authenticated", "research:read", "read", "default", False),
    # Infinity M12: provider intelligence.
    ("GET", "/ai/intelligence/providers"): R("authenticated", "system:read", "read", "default", False),
    ("POST", "/ai/intelligence/route"): R("authenticated", "system:read", "compute", "default", True),
    ("POST", "/ai/intelligence/discovery"): R("authenticated", "ai:invoke", "compute", "heavy", True),
    ("POST", "/ai/intelligence/probes"): R("authenticated", "ai:invoke", "compute", "heavy", True),
    ("POST", "/ai/intelligence/compare"): R("authenticated", "ai:invoke", "compute", "heavy", True),
    ("GET", "/ai/intelligence/benchmark-dataset"): R("authenticated", "system:read", "read", "default", False),
    ("POST", "/ai/intelligence/benchmarks"): R("authenticated", "ai:invoke", "compute", "heavy", True),
    ("GET", "/ai/intelligence/benchmarks/{run_id}"): R("authenticated", "system:read", "read", "default", False),
    ("GET", "/trading/status"): R("authenticated", "trading:read", "read", "default", False),
    ("GET", "/trading/mt5/status"): R("authenticated", "trading:read", "read", "default", False),
    ("POST", "/trading/mt5/bridge"): R("bridge", None, "write", "bridge", False),
    ("POST", "/trading/mt5/connect"): R(
        "authenticated", "trading:mt5_admin", "admin", "default", True
    ),
    ("POST", "/trading/mt5/disconnect"): R(
        "authenticated", "trading:mt5_admin", "admin", "default", True
    ),
    ("POST", "/trading/mt5/requests"): R(
        "authenticated", "trading:mt5_admin", "admin", "default", True
    ),
    ("GET", "/trading/mt5/terminals/{terminal_id}"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("GET", "/trading/mt5/account"): R("authenticated", "trading:read", "read", "default", False),
    ("GET", "/trading/mt5/symbols"): R("authenticated", "trading:read", "read", "default", False),
    ("GET", "/trading/mt5/positions"): R("authenticated", "trading:read", "read", "default", False),
    ("GET", "/trading/mt5/market-data"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("GET", "/trading/mt5/messages"): R("authenticated", "trading:read", "read", "default", False),
    ("GET", "/trading/strategies"): R("authenticated", "trading:read", "read", "default", False),
    ("POST", "/trading/strategies"): R("authenticated", "trading:strategy", "write", "heavy", True),
    ("GET", "/trading/strategies/{version}"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("GET", "/trading/strategies/{version}/eligibility"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("GET", "/trading/strategies/{version}/versions"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("POST", "/trading/strategies/{version}/evaluate"): R(
        "authenticated", "trading:strategy", "write", "heavy", True
    ),
    ("GET", "/trading/experiments"): R("authenticated", "trading:read", "read", "default", False),
    ("POST", "/trading/experiments/{experiment_id}/replay"): R(
        "authenticated", "trading:strategy", "write", "heavy", True
    ),
    ("GET", "/trading/holdout/reservations"): R(
        "authenticated", "trading:read", "read", "default", True
    ),
    ("POST", "/trading/holdout/reservations/{reservation_id}/compromise"): R(
        "authenticated", "trading:governance", "admin", "default", True
    ),
    ("GET", "/trading/capabilities"): R("authenticated", "trading:read", "read", "default", False),
    ("GET", "/trading/symbols"): R("authenticated", "trading:read", "read", "default", False),
    ("POST", "/trading/symbols"): R("authenticated", "trading:mt5_admin", "admin", "default", True),
    ("GET", "/trading/paper/accounts"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("POST", "/trading/paper/accounts"): R(
        "authenticated", "trading:paper", "admin", "default", True
    ),
    ("GET", "/trading/paper/positions"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("GET", "/trading/paper/orders"): R("authenticated", "trading:read", "read", "default", False),
    ("GET", "/trading/paper/trades"): R("authenticated", "trading:read", "read", "default", False),
    ("GET", "/trading/paper/accounts/{account_id}"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("POST", "/trading/paper/accounts/{account_id}/review"): R(
        "authenticated", "trading:paper", "write", "default", True
    ),
    ("POST", "/trading/paper/accounts/{account_id}/{action}"): R(
        "authenticated", "trading:paper", "admin", "default", True
    ),
    ("GET", "/trading/paper/accounts/{account_id}/positions"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("GET", "/trading/paper/accounts/{account_id}/orders"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("GET", "/trading/paper/accounts/{account_id}/trades"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("GET", "/trading/trades/{trade_id}"): R(
        "authenticated", "trading:read", "read", "default", False
    ),
    ("GET", "/trading/risk/profiles"): R("authenticated", "trading:read", "read", "default", False),
    ("POST", "/trading/risk/profiles"): R(
        "authenticated", "trading:risk", "admin", "default", True
    ),
    ("POST", "/trading/risk/evaluate"): R(
        "authenticated", "trading:read", "compute", "default", True
    ),
    ("GET", "/trading/risk/exposure"): R("authenticated", "trading:read", "read", "default", False),
    ("GET", "/trading/kill-switch"): R("authenticated", "trading:read", "read", "default", False),
    ("POST", "/trading/kill-switch"): R("authenticated", "trading:kill", "admin", "default", True),
    ("POST", "/trading/execution/simulate"): R(
        "authenticated", "trading:simulate", "compute", "heavy", True
    ),
    ("GET", "/trading/journal"): R("authenticated", "trading:read", "read", "default", False),
    ("GET", "/trading/protocol"): R("authenticated", "trading:read", "read", "default", False),
    ("POST", "/identity/login"): R("public", None, "write", "auth", False),
    ("POST", "/identity/logout"): R("authenticated", "self", "write", "default", True),
    ("GET", "/identity/me"): R("authenticated", "self", "read", "default", False),
    ("POST", "/identity/password"): R("authenticated", "self", "write", "auth", True),
    ("POST", "/identity/mfa/enroll"): R("authenticated", "self", "write", "auth", True),
    ("POST", "/identity/mfa/confirm"): R("authenticated", "self", "write", "auth", True),
    ("POST", "/identity/mfa/disable"): R("authenticated", "self", "write", "auth", True),
    ("GET", "/identity/sessions"): R("authenticated", "self", "read", "default", False),
    ("POST", "/identity/sessions/{session_id}/revoke"): R(
        "authenticated", "self", "write", "default", True
    ),
    ("GET", "/identity/roles"): R("authenticated", "system:read", "read", "default", False),
    ("GET", "/identity/users"): R("authenticated", "identity:manage", "read", "default", True),
    ("POST", "/identity/users"): R("authenticated", "identity:manage", "admin", "default", True),
    ("GET", "/identity/users/{user_id}"): R(
        "authenticated", "identity:manage", "read", "default", True
    ),
    ("POST", "/identity/users/{user_id}/role"): R(
        "authenticated", "identity:manage", "admin", "default", True
    ),
    ("POST", "/identity/users/{user_id}/status"): R(
        "authenticated", "identity:manage", "admin", "default", True
    ),
    ("GET", "/identity/service-tokens"): R(
        "authenticated", "identity:manage", "read", "default", True
    ),
    ("POST", "/identity/service-tokens"): R(
        "authenticated", "identity:manage", "admin", "default", True
    ),
    ("POST", "/identity/service-tokens/{token_id}/revoke"): R(
        "authenticated", "identity:manage", "admin", "default", True
    ),
    ("GET", "/security/overview"): R("authenticated", "security:read", "read", "default", False),
    ("GET", "/security/routes"): R("authenticated", "security:read", "read", "default", False),
    ("GET", "/security/config"): R("authenticated", "security:read", "read", "default", False),
    ("POST", "/security/config/snapshot"): R(
        "authenticated", "security:admin", "admin", "default", True
    ),
    ("GET", "/security/providers"): R("authenticated", "security:read", "read", "default", False),
    ("GET", "/security/workers"): R("authenticated", "security:read", "read", "default", False),
    ("POST", "/security/keys/rewrap"): R(
        "authenticated", "security:admin", "admin", "default", True
    ),
    ("GET", "/security/events"): R("authenticated", "security:read", "read", "default", False),
    ("GET", "/security/mt5/keys"): R("authenticated", "security:read", "read", "default", False),
    ("POST", "/security/mt5/keys"): R(
        "authenticated", "trading:mt5_admin", "admin", "default", True
    ),
    ("POST", "/security/mt5/keys/{kid}/revoke"): R(
        "authenticated", "trading:mt5_admin", "admin", "default", True
    ),
    ("GET", "/audit"): R("authenticated", "audit:read", "read", "default", True),
    ("GET", "/audit/verify"): R("authenticated", "audit:read", "read", "default", True),
    ("GET", "/incidents"): R("authenticated", "incidents:read", "read", "default", False),
    ("GET", "/incidents/summary"): R("authenticated", "incidents:read", "read", "default", False),
    ("GET", "/incidents/{incident_id}"): R(
        "authenticated", "incidents:read", "read", "default", False
    ),
    ("POST", "/incidents/{incident_id}/{action}"): R(
        "authenticated", "incidents:manage", "admin", "default", True
    ),
    ("GET", "/governance/agents"): R("authenticated", "governance:read", "read", "default", False),
    ("GET", "/governance/agents/{agent_id}"): R(
        "authenticated", "governance:read", "read", "default", False
    ),
    ("PUT", "/governance/agents/{agent_id}"): R(
        "authenticated", "governance:manage", "admin", "default", True
    ),
    ("POST", "/governance/agents/{agent_id}/grants"): R(
        "authenticated", "governance:manage", "admin", "default", True
    ),
    ("POST", "/governance/grants/{grant_id}/revoke"): R(
        "authenticated", "governance:manage", "admin", "default", True
    ),
    ("POST", "/governance/kill"): R("authenticated", "governance:kill", "admin", "default", True),
    ("GET", "/governance/usage"): R("authenticated", "governance:read", "read", "default", False),
    ("GET", "/governance/trading"): R("authenticated", "governance:read", "read", "default", False),
    ("POST", "/governance/trading/check"): R(
        "authenticated", "governance:read", "compute", "default", True
    ),
    ("GET", "/recovery/actions"): R("authenticated", "recovery:read", "read", "default", False),
    ("GET", "/recovery/runs"): R("authenticated", "recovery:read", "read", "default", False),
    ("POST", "/recovery/actions/{action_id}/run"): R(
        "authenticated", "recovery:read", "admin", "default", True
    ),
    ("GET", "/recovery/health"): R("authenticated", "recovery:read", "read", "default", False),
    ("GET", "/recovery/backups"): R("authenticated", "recovery:read", "read", "default", False),
    ("POST", "/recovery/backups"): R("authenticated", "backup:run", "admin", "default", True),
    ("POST", "/recovery/backups/{backup_id}/verify"): R(
        "authenticated", "backup:run", "admin", "default", True
    ),
    ("POST", "/recovery/backups/{backup_id}/restore-test"): R(
        "authenticated", "backup:run", "admin", "default", True
    ),
}

# Served only outside production (FastAPI's interactive docs).
DOCS_ROUTES = {
    ("GET", "/api/v1/docs"),
    ("GET", "/api/v1/openapi.json"),
    ("GET", "/docs/oauth2-redirect"),
}


def lookup(method: str, path: str) -> R | None:
    return POLICY.get((method.upper(), path))


def matrix() -> list[dict[str, object]]:
    return [
        {"method": m, "path": p, **asdict(r), "idempotency_required": r.idempotency_required}
        for (m, p), r in sorted(POLICY.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    ]
