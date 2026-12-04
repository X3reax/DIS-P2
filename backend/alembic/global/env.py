
from pathlib import Path
import sys

# Add parent backend directory to path
BACKEND_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_DIR))

from lumigrid.config import get_settings
from lumigrid.migrations import run_alembic_migrations
from lumigrid.models import GlobalBase

# target metadata for 'autogenerate' support
target_metadata = GlobalBase.metadata

settings = get_settings()
if not settings.global_database_url:
    raise RuntimeError("GLOBAL_DATABASE_URL is not configured.")

database_url = settings._resolve_host_url(settings.global_database_url)


run_alembic_migrations(
    database_url,
    target_metadata,
    "alembic_version_global",
)
