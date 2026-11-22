"""Database engines, session factories, and initialization utilities."""

import logging
from contextlib import contextmanager
from typing import Generator
from sqlalchemy import create_engine, text, Engine
from sqlalchemy.orm import sessionmaker, Session

from lumigrid.config import get_settings
from lumigrid.models import Base, GlobalBase, ReadingsBase

logger = logging.getLogger(__name__)

settings = get_settings()


def build_engine(url: str, readonly: bool = False) -> Engine:
    """Create a SQLAlchemy engine, safely handling SQLite vs PostgreSQL options."""
    is_sqlite = url.startswith("sqlite")
    kwargs: dict = {"pool_pre_ping": True}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_size"] = 20
        kwargs["max_overflow"] = 10
        if readonly:
            kwargs["execution_options"] = {"postgresql_readonly": True}
    return create_engine(url, **kwargs)


market_engine = build_engine(settings.market_db_url)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=market_engine)

readings_engine = build_engine(settings.readings_db_url)
ReadingsSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=readings_engine)

global_engine = build_engine(settings.effective_global_db_url)
GlobalSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=global_engine)


@contextmanager
def get_db_session() -> Generator[Session, None, None]:
    """Provide a transactional scope around a series of regional market operations."""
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


@contextmanager
def get_global_db_session() -> Generator[Session, None, None]:
    """Provide a transactional scope for global entry layer database operations."""
    session: Session = GlobalSessionLocal()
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


def get_global_db() -> Generator[Session, None, None]:
    """FastAPI dependency for global database session."""
    with get_global_db_session() as session:
        yield session


def init_market_db() -> None:
    """Create all market tables directly (or via Alembic)."""
    Base.metadata.create_all(bind=market_engine)
    logger.info("Market database tables initialized successfully.")


def init_global_db() -> None:
    """Create all global entry layer tables."""
    GlobalBase.metadata.create_all(bind=global_engine)
    logger.info("Global database tables initialized successfully.")


def init_readings_db() -> None:
    """Create readings table and configure TimescaleDB hypertable."""
    is_sqlite = settings.readings_db_url.startswith("sqlite")
    if not is_sqlite:
        with readings_engine.begin() as conn:
            try:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;"))
                logger.info("TimescaleDB extension enabled.")
            except Exception as e:
                logger.warning("Could not create timescaledb extension: %s", e)

    ReadingsBase.metadata.create_all(bind=readings_engine)

    if not is_sqlite:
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
