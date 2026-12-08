"""Phase 06 is not implemented. The boundary must refuse work."""

from fastapi.testclient import TestClient

from ai.web.boundary import WebResearchNotEnabled, browse, search
from app.main import create_app


def test_search_and_browse_do_not_run() -> None:
    try:
        search("thanos")
    except WebResearchNotEnabled as exc:
        assert "not implemented" in str(exc)
    else:
        raise AssertionError("search ran")
    try:
        browse("https://example.com")
    except WebResearchNotEnabled as exc:
        assert "Playwright" in str(exc)
    else:
        raise AssertionError("browse ran")


def test_web_health_reports_the_gap() -> None:
    response = TestClient(create_app()).get("/api/v1/web/health")
    assert response.status_code == 200
    body = response.json()
    assert body["search"] == "not_implemented"
    assert body["playwright"] == "not_installed"
    assert "results" not in body
