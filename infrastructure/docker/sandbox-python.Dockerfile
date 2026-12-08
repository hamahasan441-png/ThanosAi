# Image for the engineering sandbox (Phase 07). Tests run here with
# --network none, a read-only root, no capabilities, and uid 65534 (nobody).
# Build: docker build -f infrastructure/docker/sandbox-python.Dockerfile -t thanos-sandbox-python:0.7 .
FROM python:3.12-slim
ENV PIP_NO_CACHE_DIR=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN pip install "pytest==9.2.0" "ruff==0.17.6"
USER 65534:65534
WORKDIR /workspace
