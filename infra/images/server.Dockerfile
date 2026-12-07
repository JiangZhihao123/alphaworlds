FROM ghcr.io/astral-sh/uv:0.9.13@sha256:f07d1bf7b1fb4b983eed2b31320e25a2a76625bdf83d5ff0208fe105d4d8d2f5 AS uv
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS python
WORKDIR /app
FROM python AS deps
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache --no-python-downloads
FROM python AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client netcat-openbsd \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin alphaworlds
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app/apps/server:/app/packages/alphaworlds-core/src" \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 POLARS_MAX_THREADS=1
COPY --from=deps /app/.venv /app/.venv
COPY apps/server apps/server
COPY packages/alphaworlds-core packages/alphaworlds-core
COPY infra/migrations infra/migrations
COPY alembic.ini .
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "aw_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
