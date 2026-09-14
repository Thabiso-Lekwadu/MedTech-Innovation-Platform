# ColdProof SA. uv-based, multi-stage to keep GDAL out of the runtime layer
# when the geo extra is not needed.
FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim AS base

# GDAL is required only by the `geo` extra (building the national road graph).
RUN apt-get update && apt-get install -y --no-install-recommends \
        gdal-bin libgdal-dev build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# Dependency layer first so a source change does not re-resolve the world.
COPY pyproject.toml README.md ./
COPY uv.lock* ./
RUN uv sync --frozen --no-install-project --extra geo --extra app 2>/dev/null \
 || uv sync --no-install-project --extra geo --extra app

COPY src/ src/
COPY app/ app/
COPY conf/ conf/
COPY tests/ tests/
RUN uv sync --extra geo --extra app

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000 8501

CMD ["uvicorn", "app.backend:app", "--host", "0.0.0.0", "--port", "8000"]
