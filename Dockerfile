# ---- Multi‑stage Dockerfile for DIS‑P2 ----
# Builder stage
FROM python:3.12-slim AS builder
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
# Install build‑time utilities (curl for health‑checks, gcc for possible compiled deps)
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl gcc && rm -rf /var/lib/apt/lists/*
# Copy only metadata first to leverage Docker cache
COPY pyproject.toml /app/
# Upgrade pip and install the package (including dev/test deps)
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir ".[dev]"
# Copy the full source tree
COPY . /app
# Runtime stage
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app
WORKDIR /app
# Install curl for container healthchecks
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl && rm -rf /var/lib/apt/lists/*
# Copy installed packages **and** the CLI binaries (alembic, pytest, etc.)
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY --from=builder /app /app
EXPOSE 8000
CMD ["python", "-m", "lumigrid.api.main"]