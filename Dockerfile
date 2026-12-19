# Use the official uv image with Python 3.12 (Debian Bookworm slim)
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# Coolify HTTP health checks run inside the container and need curl or wget.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Enable bytecode compilation and use copy instead of hardlinks for containers
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# Step 1: Install dependencies first to leverage Docker layer caching
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

# Step 2: Copy application source
COPY src ./src
COPY README.md pyproject.toml ./

# Step 3: Install the project itself (without dev dependencies)
RUN uv sync --frozen --no-dev

# Place virtual environment binaries directly in PATH
ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

# Used when Coolify's dashboard health check is disabled. Path matches GET /api/v1/.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl --fail --silent --show-error http://localhost:8000/api/v1/ > /dev/null || exit 1

# Run using FastAPI CLI in production mode (defaults to 0.0.0.0:8000)
CMD ["fastapi", "run"]
