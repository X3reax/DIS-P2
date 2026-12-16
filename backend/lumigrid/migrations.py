"""Shared Alembic migration setup for LumiGrid databases."""

from alembic import context
from sqlalchemy import Connection, MetaData, engine_from_config, text
from sqlalchemy.pool import NullPool

from lumigrid.database import split_multi_host_url


def _adopt_legacy_version_table(
    connection: Connection,
    version_table: str,
) -> None:
    connection.execute(
        text(
            f"""
            DO $$ BEGIN
              IF to_regclass('alembic_version') IS NOT NULL
                 AND to_regclass('{version_table}') IS NULL THEN
                ALTER TABLE alembic_version RENAME TO {version_table};
              END IF;
            END $$;
            """
        )
    )
    connection.commit()


def run_alembic_migrations(
    database_url: str,
    target_metadata: MetaData,
    version_table: str,
) -> None:
    """Run one database's Alembic migrations using its own version table."""

    single_url, extra_connect_args = split_multi_host_url(database_url)

    if context.is_offline_mode():
        context.configure(
            url=single_url,
            target_metadata=target_metadata,
            version_table=version_table,
            literal_binds=True,
            dialect_opts={"paramstyle": "named"},
        )

        with context.begin_transaction():
            context.run_migrations()
        return

    connectable = engine_from_config(
        {"sqlalchemy.url": single_url},
        prefix="sqlalchemy.",
        poolclass=NullPool,
        connect_args={"connect_timeout": 5, **extra_connect_args},
    )

    try:
        with connectable.connect() as connection:
            _adopt_legacy_version_table(connection, version_table)
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                version_table=version_table,
            )

            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()
