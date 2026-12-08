from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.core.errors import AppError
from app.main import create_app


def test_unknown_route_is_structured() -> None:
    client = TestClient(create_app(Settings()))
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "not_found"
    assert body["error"]["request_id"]


def test_validation_error_is_structured() -> None:
    client = TestClient(create_app(Settings()))
    response = client.get("/api/v1/health?verbose=not-a-boolean")
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]
    assert "input" not in body["error"]["details"][0]


def test_app_error_handler() -> None:
    application = create_app(Settings())

    @application.get("/api/v1/boom")
    def boom() -> None:
        raise AppError("refused", "Operation refused", status_code=403)

    client = TestClient(application)
    response = client.get("/api/v1/boom")
    assert response.status_code == 403
    assert response.json()["error"] == {
        "code": "refused",
        "message": "Operation refused",
        "request_id": response.json()["error"]["request_id"],
    }
