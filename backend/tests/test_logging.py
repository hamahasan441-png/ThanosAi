import json
import logging

from app.core.logging import JsonFormatter, redact


def test_redact_replaces_secret_assignments() -> None:
    message = "authorization: Bearer abc123 password=hunter2 token: secret-value"
    cleaned = redact(message)
    assert "abc123" not in cleaned
    assert "hunter2" not in cleaned
    assert "secret-value" not in cleaned
    assert cleaned.count("[redacted]") == 3


def test_json_formatter_redacts_message() -> None:
    record = logging.LogRecord(
        name="thanos.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="api_key=%s",
        args=("should-not-appear",),
        exc_info=None,
    )
    payload = json.loads(JsonFormatter().format(record))
    assert payload["level"] == "INFO"
    assert payload["logger"] == "thanos.test"
    assert "should-not-appear" not in payload["message"]
    assert "[redacted]" in payload["message"]
