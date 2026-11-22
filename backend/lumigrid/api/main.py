"""Backward-compatible entrypoint exporting the Regional FastAPI application."""

from lumigrid.api.regional_app import app
from lumigrid.config import get_settings

__all__ = ["app"]

if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run("lumigrid.api.regional_app:app", host=settings.api_host, port=settings.api_port, reload=False)
