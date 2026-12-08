"""Configuration comes from the process environment only.

The application does not open a dotenv file. That keeps secret files out of
the process unless the operator deliberately exports them.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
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
    # Parsed so a mistaken "true" fails closed. This build cannot honor it.
    live_trading_enabled: bool = False

    @field_validator("database_url", "redis_url", mode="before")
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
        if self.app_env == "production" and not self.database_url:
            raise ValueError(
                "THANOS_DATABASE_URL is required when THANOS_APP_ENV=production"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
