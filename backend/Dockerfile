# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm AS builder

# Install uv from official image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Install dependencies using frozen lockfile
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy application source code and migrations
COPY alembic.ini ./
COPY alembic/ ./alembic/
COPY app/ ./app/

# Final sync to install project package into virtualenv
RUN uv sync --frozen --no-dev

# Final runtime stage
FROM python:3.12-slim-bookworm AS runtime

WORKDIR /app

# Copy uv CLI tool for container commands (alembic, uvicorn, etc.)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
COPY --from=builder /app /app

# Activate virtualenv on PATH
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
