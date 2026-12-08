from __future__ import annotations

import logging

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

logger = logging.getLogger(__name__)


def probe_database(url: str | None) -> str:
    """Return not_configured, ok, or unavailable.

    ``ok`` is returned only after ``SELECT 1`` succeeds. Failures are reduced
    to the exception class name so a URL or password cannot land in the log.
    """

    if url is None or url.strip() == "":
        return "not_configured"
    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return "ok"
    except Exception as exc:
        logger.warning("database probe failed: %s", type(exc).__name__)
        return "unavailable"
    finally:
        engine.dispose()
