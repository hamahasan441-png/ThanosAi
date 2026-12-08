"""Search without a provider still returns nothing. Playwright still does not open a page."""

from fastapi.testclient import TestClient

from ai.web.boundary import browse, search
from ai.web.errors import WebError
from app.main import create_app


def test_search_and_browse_do_not_invent_results() -> None:
    try:
        search("thanos")
    except WebError as exc:
        assert exc.code == "search_not_configured"
    else:
        raise AssertionError("search returned a result")
    try:
        browse("https://example.com")
    except WebError as exc:
        assert exc.code == "playwright_not_installed"
    else:
        raise AssertionError("browse opened a page")


def test_web_health_reports_the_gap() -> None:
    response = TestClient(create_app()).get("/api/v1/web/health")
    assert response.status_code == 200
    body = response.json()
    assert body["search"] == "not_configured"
    assert body["playwright"] == "not_installed"
    assert body["live_search_tested"] is False
    assert "results" not in body
