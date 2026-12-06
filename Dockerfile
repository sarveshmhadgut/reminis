# syntax=docker/dockerfile:1

# ==============================================================================
# Stage 1: Builder — resolve and install production dependencies with uv
# ==============================================================================
FROM python:3.14-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /uvx /bin/

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project


# ==============================================================================
# Stage 2: Runtime — minimal non-root production image
# ==============================================================================
FROM python:3.14-slim AS runtime

RUN apt-get update \
    && apt-get install -y --no-install-recommends dumb-init \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid appgroup --shell /usr/sbin/nologin --create-home appuser

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv

COPY --chown=appuser:appgroup main.py pyproject.toml ./
COPY --chown=appuser:appgroup configs/ ./configs/
COPY --chown=appuser:appgroup app/ ./app/
COPY --chown=appuser:appgroup src/ ./src/

RUN mkdir -p data/db data/uploads logs \
    && chown -R appuser:appgroup data logs

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" || exit 1

ENTRYPOINT ["dumb-init", "--"]
CMD ["python", "main.py", "--host", "0.0.0.0", "--port", "8000"]
