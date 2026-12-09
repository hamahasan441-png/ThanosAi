FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN useradd --create-home --uid 10001 thanos

COPY backend/pyproject.toml /app/pyproject.toml
COPY backend/app /app/app
COPY backend/migrations /app/migrations
COPY backend/alembic.ini /app/alembic.ini
# The API imports the repository-level ai/ and research/ packages.
COPY ai /app/ai
COPY research /app/research

RUN pip install --no-cache-dir .
# Encrypted backups (THANOS_BACKUP_PATH). Owned by the runtime user, mode 0700.
RUN mkdir -p /var/lib/thanos/backups \
    && chown -R thanos:thanos /var/lib/thanos \
    && chmod 0700 /var/lib/thanos/backups

USER thanos
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health')"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
