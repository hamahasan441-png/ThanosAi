import pytest
from pydantic import ValidationError

from app.config.settings import Settings


def test_defaults_disable_live_trading(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("THANOS_LIVE_TRADING_ENABLED", raising=False)
    settings = Settings()
    assert settings.live_trading_enabled is False
    assert settings.database_url is None
    assert settings.app_env == "development"


def test_live_trading_cannot_be_enabled() -> None:
    with pytest.raises(ValidationError, match="hard-disabled"):
        Settings(live_trading_enabled=True)


def test_production_requires_database_url() -> None:
    with pytest.raises(ValidationError, match="THANOS_DATABASE_URL"):
        Settings(app_env="production")


def test_blank_database_url_is_not_configured() -> None:
    settings = Settings(database_url="  ")
    assert settings.database_url is None


def test_log_level_is_normalized() -> None:
    settings = Settings(log_level="info")  # type: ignore[arg-type]
    assert settings.log_level == "INFO"


def test_unknown_environment_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(app_env="staging")  # type: ignore[arg-type]
