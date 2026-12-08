from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

_SECRET = re.compile(
    r"(?i)\b(api[_-]?key|token|password|secret|authorization)\b"
    r"(\s*[:=]\s*)((?:bearer\s+)?\S+)"
)


def redact(message: str) -> str:
    return _SECRET.sub(
        lambda match: f"{match.group(1)}{match.group(2)}[redacted]",
        message,
    )


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        return json.dumps(payload, separators=(",", ":"))


def configure_logging(level: str) -> None:
    root = logging.getLogger()
    root.setLevel(level)
    handler = next(
        (item for item in root.handlers if getattr(item, "name", "") == "thanos-json"),
        None,
    )
    if handler is None:
        handler = logging.StreamHandler()
        handler.name = "thanos-json"
        root.addHandler(handler)
    handler.setFormatter(JsonFormatter())
