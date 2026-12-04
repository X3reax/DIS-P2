
from pathlib import Path
import sys

# Add parent backend directory to path
BACKEND_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_DIR))

from lumigrid.config import get_settings
from lumigrid.migrations import run_alembic_migrations
from lumigrid.models import ReadingsBase

# target metadata for 'autogenerate' support
target_metadata = ReadingsBase.metadata

settings = get_settings()
database_url = settings.readings_db_url


run_alembic_migrations(
    database_url,
    target_metadata,
    "alembic_version_readings",
)
