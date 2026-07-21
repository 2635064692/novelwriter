# syntax=docker/dockerfile:1.7

FROM python:3.13-slim AS uv-installer
WORKDIR /tmp/uv
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY .uv-version ./
RUN set -o pipefail \
    && UV_VERSION="$(tr -d '[:space:]' < .uv-version)" \
    && curl -LsSf "https://astral.sh/uv/${UV_VERSION}/install.sh" \
      | env UV_UNMANAGED_INSTALL="/uv-bin" sh

# Stage 1: Build frontend
FROM node:20-slim AS frontend-build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ .
ARG VITE_API_URL=""
ARG VITE_DEPLOY_MODE=selfhost
# Empty VITE_API_URL -> same-origin requests (no CORS needed)
RUN VITE_API_URL="$VITE_API_URL" VITE_DEPLOY_MODE="$VITE_DEPLOY_MODE" npm run build

# Stage 2: Python backend dependencies + app payload
FROM python:3.13-slim AS backend-build
COPY --from=uv-installer /uv-bin/ /usr/local/bin/
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*

ENV UV_PROJECT_ENVIRONMENT=/app/.venv
ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy
ENV UV_PYTHON_CACHE_DIR=/root/.cache/uv/python

COPY .uv-version pyproject.toml uv.lock .python-version ./
COPY scripts/setup_python_env.sh ./scripts/
RUN VENV_DIR=/app/.venv ./scripts/setup_python_env.sh --no-dev

COPY app/ app/
COPY dagster_pipeline/ dagster_pipeline/
COPY alembic/ alembic/
COPY alembic.ini .
COPY dagster.yaml workspace.yaml ./
COPY data/common_words/ data/common_words/
COPY data/demo/ data/demo/
COPY data/worldpacks/ data/worldpacks/

# Stage 3: Runtime image
FROM python:3.13-slim
WORKDIR /app

COPY --from=backend-build /app/.venv /app/.venv
COPY --from=backend-build /app/app /app/app
COPY --from=backend-build /app/dagster_pipeline /app/dagster_pipeline
COPY --from=backend-build /app/alembic /app/alembic
COPY --from=backend-build /app/alembic.ini /app/alembic.ini
COPY --from=backend-build /app/dagster.yaml /app/dagster.yaml
COPY --from=backend-build /app/workspace.yaml /app/workspace.yaml
COPY --from=backend-build /app/data /app/data
COPY --from=frontend-build /web/dist/ /app/static/
COPY scripts/selfhost_entrypoint.sh /app/scripts/selfhost_entrypoint.sh

# Selfhost defaults to a host bind-mounted /data volume. Keep the runtime user as
# root so first-run SQLite/bootstrap writes still succeed when the host path is
# created by an arbitrary UID/GID outside the image.
RUN mkdir -p /data \
    && chmod +x /app/scripts/selfhost_entrypoint.sh

ENV DEPLOY_MODE=selfhost
ENV SCNGS_DATA_DIR=/data
ENV DAGSTER_HOME=/data/dagster_home
ENV NOVWR_ENABLE_DAGSTER_DAEMON=true
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000

# API/SPA + in-process dagster-daemon (-m). Set NOVWR_ENABLE_DAGSTER_DAEMON=false
# when using docker-compose.dagster-split.yml (external code-server + daemon).
CMD ["/app/scripts/selfhost_entrypoint.sh"]
