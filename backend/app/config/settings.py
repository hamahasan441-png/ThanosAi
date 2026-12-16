"""Configuration comes from the process environment only.

The application does not open a dotenv file. That keeps secret files out of
the process unless the operator deliberately exports them.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="THANOS_",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "THANOS AI"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    api_v1_prefix: str = "/api/v1"
    database_url: str | None = None
    redis_url: str | None = None
    memory_url: str | None = None
    web_state_path: str | None = None
    agent_state_path: str | None = None
    # Engineering engine. Only repositories under these directories can be
    # registered (separated by the OS path separator). Empty disables it.
    engineering_roots: str = ""
    engineering_state_path: str | None = None
    engineering_workspace_root: str | None = None
    sandbox_runtime: Literal["docker", "disabled"] = "docker"
    sandbox_image: str = "thanos-sandbox-python:0.7"
    sandbox_cpus: float = Field(default=1.0, gt=0, le=16)
    sandbox_memory_mb: int = Field(default=1024, ge=128, le=65536)
    sandbox_pids: int = Field(default=256, ge=16, le=4096)
    sandbox_timeout_seconds: float = Field(default=600.0, gt=0, le=3600)
    # Infinity M16: the git checkout self-improvement proposals are planned
    # against (read only; the system never writes to it) and the sandbox image
    # with the backend's own packages for the regression gate. Unset leaves
    # proposals not_configured.
    improvement_source_path: str | None = None
    improvement_sandbox_image: str = "thanos-sandbox-research:0.16"
    # Infinity M17: the Live Cognition Observatory (read-only SSE streams).
    observatory_max_streams: int = Field(default=16, ge=1, le=256)
    observatory_streams_per_principal: int = Field(default=2, ge=1, le=16)
    observatory_stream_seconds: int = Field(default=300, ge=1, le=3600)
    # Discovery engine (Phase 08): offline research over local datasets.
    # Unset leaves it not_configured. research_url defaults to SQLite inside
    # research_data_path.
    research_data_path: str | None = None
    research_url: str | None = None
    # Market-science knowledge base (append-only JSON lines). Unset leaves
    # document storage not_configured; the catalogue and reasoning stay pure.
    knowledge_path: str | None = None
    research_parallel: int = Field(default=4, ge=1, le=32)
    research_max_bars: int = Field(default=200_000, ge=1_000, le=5_000_000)
    # Chart intelligence (Phase 09): research jobs share the discovery store.
    research_max_jobs: int = Field(default=2, ge=1, le=16)
    research_max_rss_mb: int = Field(default=4096, ge=256, le=65_536)
    research_job_seconds: int = Field(default=3600, ge=60, le=86_400)
    # Quantitative research lab (Phase 11): needs research_data_path and uses the
    # research database. quant_import_path is the only folder MT5 exports are
    # read from; unset leaves that provider not_configured.
    quant_import_path: str | None = None
    quant_max_acquisitions: int = Field(default=2, ge=1, le=8)
    quant_max_runs: int = Field(default=2, ge=1, le=8)
    quant_max_bars: int = Field(default=2_000_000, ge=1_000, le=10_000_000)
    quant_raw_max_mb: int = Field(default=512, ge=16, le=16_384)
    # Seconds of work per worker call; the workflow step timeout is 120 s.
    quant_batch_seconds: float = Field(default=40.0, ge=5, le=90)
    # AMQI X (Phase 12): offline-first research over the same research database
    # and dataset store. The mode only governs narration; research never needs a
    # provider. A selected provider is never swapped for another one.
    amqi_mode: Literal["full_offline", "local_ai", "selected_provider", "hybrid"] = (
        "full_offline"
    )
    amqi_provider: str | None = None
    amqi_model: str | None = None
    amqi_max_programs: int = Field(default=2, ge=1, le=8)
    amqi_max_studies: int = Field(default=20, ge=1, le=100)
    # Seconds of research per worker call; the workflow step timeout is 120 s.
    amqi_batch_seconds: float = Field(default=40.0, ge=5, le=90)
    # THANOS Infinity: discovery cycles over the AMQI X knowledge store. One
    # cycle is one worker call; questions start only while this budget lasts
    # (the workflow step timeout is 120 s). Unanswered questions stay open
    # for the next cycle, so cycles continue the agenda instead of repeating.
    infinity_cycle_seconds: float = Field(default=45.0, ge=10, le=70)
    infinity_max_rows: int = Field(default=20_000, ge=1_000, le=200_000)
    # M9 verification and calibration: seconds of stages per worker call
    # (at least one stage always runs; the step timeout is 120 s).
    infinity_verify_stage_seconds: float = Field(default=45.0, ge=5, le=70)
    # M13 compute universe. A cycle may run its experiments as isolated child
    # processes (POSIX rlimits, stripped environment, hard kill). The pool is
    # per worker process: at most this many children and this much requested
    # memory at once, across every cycle on that worker.
    infinity_compute_max_parallel: int = Field(default=4, ge=1, le=32)
    infinity_compute_memory_budget_mb: int = Field(default=4096, ge=256, le=262_144)
    infinity_job_memory_mb: int = Field(default=1024, ge=256, le=65_536)
    infinity_job_cpu_seconds: float = Field(default=60.0, ge=5, le=3600)
    # Admission quotas per principal, from the cycle executions' own inputs.
    # A cycle is charged its CPU upper bound when admitted; nothing is refunded.
    infinity_max_active_cycles: int = Field(default=4, ge=1, le=100)
    infinity_cpu_seconds_per_day: float = Field(default=36_000.0, ge=60, le=10_000_000)
    # Trading (Phase 13): paper trading, risk and the read-only MT5 bridge.
    # Without a bridge secret the bridge is not_configured and refuses every
    # message. The secret is shared with the MQL5 EA and never returned.
    mt5_bridge_secret: SecretStr | None = None
    mt5_stale_seconds: float = Field(default=10.0, ge=1, le=3600)
    mt5_heartbeat_timeout_seconds: float = Field(default=15.0, ge=2, le=3600)
    trading_max_paper_accounts: int = Field(default=4, ge=1, le=32)
    trading_batch_bars: int = Field(default=2_000, ge=10, le=5_000)
    # Seconds of paper stepping per worker call; the workflow step timeout is 120 s.
    trading_batch_seconds: float = Field(default=30.0, ge=1, le=90)
    # Workflow engine (Phase 10). Unset falls back to THANOS_DATABASE_URL;
    # neither leaves workflows not_configured. Redis (THANOS_REDIS_URL) only
    # carries wake-up messages; without it the worker reads the outbox table.
    workflow_url: str | None = None
    workflow_concurrency: int = Field(default=4, ge=1, le=32)
    # Comma-separated CIDRs allowed to decide approvals and resolve uncertain
    # steps, besides loopback. There is no user authentication yet (Module 13).
    workflow_trusted_networks: str = ""
    # Security (Phase 14). "enforced" authenticates and authorizes every route
    # except /health and /ready. "disabled" exists for local development and
    # the legacy test suite only; production refuses it.
    auth_mode: Literal["enforced", "disabled"] = "enforced"
    # Identity, audit and incident store. Falls back to THANOS_DATABASE_URL,
    # then THANOS_WORKFLOW_URL. With none, enforced routes fail closed (503).
    security_url: str | None = None
    # "<key-id>:<base64 of 32 bytes>,..." AES-256-GCM keys; the first encrypts.
    # Needed for MFA, MT5 bridge keys and encrypted backups.
    secret_keys: SecretStr | None = None
    session_ttl_seconds: int = Field(default=8 * 3600, ge=300, le=7 * 86400)
    session_idle_seconds: int = Field(default=30 * 60, ge=60, le=86400)
    login_max_failures: int = Field(default=5, ge=3, le=20)
    login_lockout_seconds: int = Field(default=15 * 60, ge=60, le=86400)
    # Exact origins, comma-separated. Empty sends no CORS headers at all.
    cors_origins: str = ""
    max_request_bytes: int = Field(default=8 * 1024 * 1024, ge=64 * 1024, le=256 * 1024 * 1024)
    rate_limit_per_minute: int = Field(default=240, ge=10, le=100_000)
    rate_limit_auth_per_minute: int = Field(default=10, ge=1, le=1000)
    # The Phase 13 single-secret MT5 signature. Off: only per-terminal v2 keys.
    mt5_legacy_v1: bool = False
    mt5_signature_window_seconds: int = Field(default=120, ge=10, le=900)
    # Folder for encrypted backups. Unset leaves backups not_configured.
    backup_path: str | None = None
    backup_keep: int = Field(default=7, ge=2, le=365)
    # Parsed so a mistaken "true" fails closed. This build cannot honor it.
    live_trading_enabled: bool = False
    xai_api_key: SecretStr | None = None
    xai_base_url: str = "https://api.x.ai/v1"
    xai_models: str = ""
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_models: str = ""
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    openai_models: str = ""
    ollama_base_url: str | None = None
    ollama_models: str = ""
    vllm_base_url: str | None = None
    vllm_api_key: SecretStr | None = None
    vllm_models: str = ""
    # M12: native adapters. Without a key the provider is not configured.
    anthropic_api_key: SecretStr | None = None
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_models: str = ""
    gemini_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com"
    gemini_models: str = ""
    declared_streaming_models: str = ""
    # "model=<input $/M>|<output $/M>|<source>|<retrieved YYYY-MM-DD>;...". A price
    # without a source and a retrieval date is refused; none is ever assumed.
    declared_model_prices: str = ""
    # "model=<context window>|<max output tokens>;...", as the operator declares.
    declared_model_limits: str = ""
    # "model=<integer priority>;...". Used only by the best_quality strategy.
    declared_model_priorities: str = ""
    # M12 Idea Lab: a council session never spends more than this on providers
    # when prices are known (unknown prices are reported, not assumed zero).
    idea_review_max_cost_usd: float | None = Field(default=None, ge=0)
    idea_review_max_provider_calls: int = Field(default=12, ge=0, le=200)
    # "model=tag|tag;other=tag". Reasoning, coding, and research routing only
    # pick a model whose tag the operator declared here.
    declared_model_tags: str = ""
    max_request_cost_usd: float | None = None
    # Where model lists chosen at runtime are kept (the phone sets one). A
    # provider listed there uses that list instead of THANOS_<PROVIDER>_MODELS.
    # Unset: model lists come from the environment only.
    model_selection_path: str | None = None
    brave_search_api_key: SecretStr | None = None
    # Keyless search providers, tried in order after Brave (if its key is set):
    # duckduckgo, wikipedia, openalex. Empty: no keyless search.
    web_search_providers: str = ""
    web_search_per_hour: int = Field(default=10, ge=1, le=1000)
    web_search_wikipedia_lang: str = Field(default="en", pattern=r"^[a-z]{2,3}$")

    @field_validator(
        "database_url",
        "redis_url",
        "memory_url",
        "web_state_path",
        "agent_state_path",
        "engineering_state_path",
        "engineering_workspace_root",
        "improvement_source_path",
        "research_data_path",
        "research_url",
        "knowledge_path",
        "workflow_url",
        "quant_import_path",
        "amqi_provider",
        "amqi_model",
        "security_url",
        "backup_path",
        "model_selection_path",
        mode="before",
    )
    @classmethod
    def blank_to_none(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def upper_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            return value.upper()
        return value

    @model_validator(mode="after")
    def fail_closed(self) -> Settings:
        if self.live_trading_enabled:
            raise ValueError(
                "Live trading is hard-disabled in this build. Risk limits, "
                "independent validation, and explicit authorization do not exist yet."
            )
        for net in filter(None, (n.strip() for n in self.workflow_trusted_networks.split(","))):
            try:
                ipaddress.ip_network(net, strict=False)
            except ValueError as exc:
                raise ValueError(
                    f"THANOS_WORKFLOW_TRUSTED_NETWORKS has a bad entry {net!r}"
                ) from exc
        if self.mt5_bridge_secret is not None:
            secret = self.mt5_bridge_secret.get_secret_value()
            if not secret.strip():
                self.mt5_bridge_secret = None
            elif len(secret) < 16:
                raise ValueError("THANOS_MT5_BRIDGE_SECRET must be at least 16 characters")
        if self.amqi_mode == "local_ai" and self.amqi_provider not in (None, "ollama", "vllm"):
            raise ValueError("THANOS_AMQI_MODE=local_ai needs THANOS_AMQI_PROVIDER ollama or vllm")
        from ai.web.search import KEYLESS

        wanted = [p.strip() for p in self.web_search_providers.split(",") if p.strip()]
        unknown = [p for p in wanted if p not in KEYLESS]
        if unknown:
            raise ValueError(f"THANOS_WEB_SEARCH_PROVIDERS has unknown entries {unknown}; "
                             f"known: {', '.join(KEYLESS)}")
        if self.app_env == "production" and not self.database_url:
            raise ValueError("THANOS_DATABASE_URL is required when THANOS_APP_ENV=production")
        if self.secret_keys is not None and not self.secret_keys.get_secret_value().strip():
            self.secret_keys = None
        if self.secret_keys is not None:
            from app.security.crypto import CryptoError, parse_keys

            try:
                parse_keys(self.secret_keys.get_secret_value())
            except CryptoError as exc:
                raise ValueError(f"THANOS_SECRET_KEYS is malformed: {exc}") from None
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        for origin in origins:
            if origin == "*" or "*" in origin or not origin.startswith(("https://", "http://")):
                raise ValueError(
                    "THANOS_CORS_ORIGINS takes exact http(s) origins, never a wildcard"
                )
        if self.app_env == "production":
            if self.auth_mode != "enforced":
                raise ValueError("THANOS_AUTH_MODE must be enforced when THANOS_APP_ENV=production")
            if self.secret_keys is None:
                raise ValueError("THANOS_SECRET_KEYS is required when THANOS_APP_ENV=production")
            if self.mt5_legacy_v1:
                raise ValueError("THANOS_MT5_LEGACY_V1 is refused when THANOS_APP_ENV=production")
            if any(o.startswith("http://") for o in origins):
                raise ValueError("THANOS_CORS_ORIGINS must be https in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
