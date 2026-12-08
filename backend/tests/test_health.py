from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.core.version import APP_VERSION
from app.main import app, create_app


def test_application_starts() -> None:
    assert app.title == "THANOS AI"
    assert app.version == APP_VERSION


def test_health_endpoint() -> None:
    client = TestClient(create_app(Settings()))
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "thanos-ai",
        "version": APP_VERSION,
        "environment": None,
    }
    assert response.headers["x-request-id"]


def test_verbose_health_does_not_leak_database_url() -> None:
    settings = Settings(
        database_url="postgresql+psycopg://thanos:supersecret@localhost/thanos",
        app_env="test",
    )
    client = TestClient(create_app(settings))
    response = client.get("/api/v1/health?verbose=true")
    assert response.status_code == 200
    body = response.json()
    assert body["environment"] == "test"
    assert "supersecret" not in response.text
    assert "postgresql" not in response.text


def test_readiness_does_not_claim_unconfigured_database() -> None:
    client = TestClient(create_app(Settings()))
    response = client.get("/api/v1/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"] == {"config": "ok", "database": "not_configured"}


def test_readiness_ok_only_after_select(tmp_path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'probe.db'}"
    client = TestClient(create_app(Settings(database_url=url)))
    response = client.get("/api/v1/ready")
    assert response.status_code == 200
    assert response.json()["checks"]["database"] == "ok"


def test_readiness_unavailable_when_database_cannot_be_reached() -> None:
    settings = Settings(
        database_url="postgresql+psycopg://thanos:thanos@127.0.0.1:1/none?connect_timeout=1"
    )
    client = TestClient(create_app(settings))
    response = client.get("/api/v1/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["database"] == "unavailable"
    assert "thanos:thanos" not in response.text


def test_completion_route_is_not_registered() -> None:
    application = create_app(Settings())
    paths = {getattr(route, "path", "") for route in application.routes}
    assert "/api/v1/ai/completions" not in paths
