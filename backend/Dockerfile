# syntax=docker/dockerfile:1

# ===========================================================================
# Stage 1: Build Frontend SvelteKit Static SPA
# ===========================================================================
FROM node:24-bookworm-slim AS frontend-builder

WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# ===========================================================================
# Stage 2: Build Python Environment & Dependencies
# ===========================================================================
FROM python:3.12-slim-bookworm AS python-builder

# Install uv from official image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Install dependencies using frozen lockfile
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy application source code and migrations
COPY backend/alembic.ini ./
COPY backend/alembic/ ./alembic/
COPY backend/app/ ./app/
COPY backend/scripts/ ./scripts/

# Final sync to install project package into virtualenv
RUN uv sync --frozen --no-dev

# ===========================================================================
# Stage 3: Unified Runtime Stage
# ===========================================================================
FROM python:3.12-slim-bookworm AS runtime

WORKDIR /app

# Copy uv CLI tool for container commands (alembic, uvicorn, etc.)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Copy virtualenv and application from python-builder
COPY --from=python-builder /app /app

# Copy built SPA static assets from frontend-builder to /app/static
COPY --from=frontend-builder /app/frontend/build /app/static

# Activate virtualenv on PATH; `uv run` must use it as built, not download dev tools at start
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    UV_NO_SYNC=1 \
    HOME=/home/monidio

# The processes run as this user, which can write only to its home and to the two volumes (R140)
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin monidio && \
    mkdir -p /app/uploads /app/downloads && \
    chown monidio:monidio /app/uploads /app/downloads
COPY --chmod=755 backend/entrypoint.sh /usr/local/bin/entrypoint.sh
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
