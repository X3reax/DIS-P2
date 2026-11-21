# ---- Multi‑stage Dockerfile for DIS‑P2 ----
# Builder stage: install dependencies and build the package
FROM python:3.12-slim AS builder
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
# Install build‑time utilities (curl for health‑checks, gcc for possible compiled deps)
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl gcc && rm -rf /var/lib/apt/lists/*
# Install project dependencies via pip. We first copy only the metadata files to leverage Docker cache.
COPY pyproject.toml /app/
# Upgrade pip and install the project (editable) – this also resolves all runtime deps.
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir .
# Copy the full source tree and install the package in editable mode for the final image.
COPY . /app
# ---- Final runtime image ----
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app
WORKDIR /app
# Copy only the minimal runtime artefacts from the builder stage.
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /app /app
# Expose the FastAPI port (used by the API service)
EXPOSE 8000
# Default command runs the API; individual services override this in compose.
CMD ["python", "-m", "lumigrid.api.main"]