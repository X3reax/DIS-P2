
from pathlib import Path
from pydoc import text
import sys

from alembic import context
from sqlalchemy import engine_from_config, pool

# Add parent backend directory to path
BACKEND_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_DIR))

from lumigrid.config import get_settings
from lumigrid.models import GlobalBase

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# target metadata for 'autogenerate' support
target_metadata = GlobalBase.metadata

settings = get_settings()
if not settings.global_database_url:
    raise RuntimeError("GLOBAL_DATABASE_URL is not configured.")

database_url = settings._resolve_host_url(settings.global_database_url)


def adopt_legacy_version_table(connection, new_name: str) -> None:
    connection.execute(text(f"""
        DO $$ BEGIN
          IF to_regclass('alembic_version') IS NOT NULL
             AND to_regclass('{new_name}') IS NULL THEN
            ALTER TABLE alembic_version RENAME TO {new_name};
          END IF;
        END $$;"""))
    connection.commit()


# Offline migrations
def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        version_table="alembic_version_global",
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


# Online migrations
def run_migrations_online() -> None:

    connectable = engine_from_config(
        {
            "sqlalchemy.url": database_url,
        },
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args={"connect_timeout": 5},
    )

    with connectable.connect() as connection:
        adopt_legacy_version_table(connection, "alembic_version_global")
        
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table="alembic_version_global",
        )

        with context.begin_transaction():
            context.run_migrations()

    connectable.dispose()


# --------------------------------------------------
# Entry point
# --------------------------------------------------

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
