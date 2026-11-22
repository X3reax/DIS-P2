# ---- Multi-stage Dockerfile for LumiGrid (DIS-P2) ----
# Builder stage
FROM python:3.12-slim AS builder
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

# Install build-time utilities
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl gcc && rm -rf /var/lib/apt/lists/*

# Copy metadata and stub package dir so dependencies install cleanly in cache layer
COPY pyproject.toml README.md /app/
RUN mkdir -p /app/backend/lumigrid && \
    pip install --no-cache-dir --upgrade pip setuptools && \
    pip install --no-cache-dir ".[dev]"

# Copy the full source tree and install lumigrid package
COPY . /app
RUN pip install --no-cache-dir --no-deps --no-build-isolation .

# Runtime stage
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend:/app
WORKDIR /app

# Install curl for container healthchecks
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl && rm -rf /var/lib/apt/lists/*

# Copy installed packages, CLI binaries, and application files
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY --from=builder /app /app

EXPOSE 8000
CMD ["uvicorn", "lumigrid.api.global_app:app", "--host", "0.0.0.0", "--port", "8000"]
