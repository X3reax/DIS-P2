"""Database engines, session factories, and initialization utilities."""

import logging
from contextlib import contextmanager
from typing import Generator
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session

from lumigrid.config import get_settings
from lumigrid.models import Base, ReadingsBase

logger = logging.getLogger(__name__)

settings = get_settings()

market_engine = create_engine(
    settings.market_db_url,
    pool_size=20,
    max_overflow=10,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=market_engine,
)

readings_engine = create_engine(
    settings.readings_db_url,
    pool_size=20,
    max_overflow=10,
    pool_pre_ping=True,
)

ReadingsSessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=readings_engine,
)


@contextmanager
def get_db_session() -> Generator[Session, None, None]:
    """Provide a transactional scope around a series of operations."""
    session: Session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def get_readings_db_session() -> Generator[Session, None, None]:
    """Provide a scope for readings database operations."""
    session: Session = ReadingsSessionLocal()
    try:
        yield session
    finally:
        session.close()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency for market database session."""
    with get_db_session() as session:
        yield session


def get_readings_db() -> Generator[Session, None, None]:
    """FastAPI dependency for readings database session."""
    with get_readings_db_session() as session:
        yield session


def init_market_db() -> None:
    """Create all market tables directly (or via Alembic)."""
    Base.metadata.create_all(bind=market_engine)
    logger.info("Market database tables initialized successfully.")


def init_readings_db() -> None:
    """Create readings table and configure TimescaleDB hypertable."""
    # Create extension and table
    with readings_engine.begin() as conn:
        try:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;"))
            logger.info("TimescaleDB extension enabled.")
        except Exception as e:
            logger.warning("Could not create timescaledb extension (may not be supported or already enabled): %s", e)

    ReadingsBase.metadata.create_all(bind=readings_engine)

    # Convert to hypertable if TimescaleDB extension is active
    with readings_engine.begin() as conn:
        try:
            conn.execute(
                text(
                    "SELECT create_hypertable('readings', 'interval_start', "
                    "if_not_exists => TRUE, migrate_data => TRUE);"
                )
            )
            logger.info("TimescaleDB hypertable created for readings.")
        except Exception as e:
            logger.warning("Hypertable creation check: %s", e)
