# Image for the Infinity M16 improvement gate. Same isolation as the Phase 07
# sandbox (--network none, read-only root, no capabilities, uid 65534); it
# adds the backend's own packages so the Infinity tests and the calibration
# benchmark can import them. No package here is new to the project: these are
# the dependencies in backend/pyproject.toml. git is used by test fixtures.
# Build: docker build -f infrastructure/docker/sandbox-research.Dockerfile -t thanos-sandbox-research:0.16 .
FROM python:3.12-slim
ENV PIP_NO_CACHE_DIR=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
RUN pip install "fastapi>=0.115.6" "uvicorn>=0.34.0" "pydantic>=2.10.0" \
    "pydantic-settings>=2.7.0" "sqlalchemy>=2.0.36" "alembic>=1.14.0" \
    "psycopg[binary]>=3.2.3" "httpx>=0.28.0" "numpy>=2.0,<3" "redis>=5.2,<7" \
    "cryptography>=43.0" "pytest==9.2.0" "ruff==0.17.6" "hypothesis>=6.100"
USER 65534:65534
WORKDIR /workspace
