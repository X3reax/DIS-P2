"""Database engines, session factories, and initialization utilities."""

import re
import logging
from contextlib import contextmanager
from typing import Generator
from sqlalchemy import create_engine, text, Engine
from sqlalchemy.orm import sessionmaker, Session

from backend.lumigrid.config import get_settings
from backend.lumigrid.models import Base, GlobalBase, ReadingsBase

logger = logging.getLogger(__name__)

settings = get_settings()


_HOSTS_RE = re.compile(r"^(?P<prefix>[\w+]+://(?:[^@/]*@)?)(?P<hosts>[^/?]+)(?P<rest>.*)$")


def split_multi_host_url(url: str, readonly: bool = False) -> tuple[str, dict]:
    """postgresql+psycopg://u:p@primary:5432,standby:5432/db -> (single-host URL, connect_args)."""
    match = _HOSTS_RE.match(url)
    if not match or "," not in match.group("hosts"):
        return url, {}
    hosts, ports = [], []
    for item in match.group("hosts").split(","):
        host, _, port = item.partition(":")
        hosts.append(host)
        ports.append(port or "5432")
    single_url = f"{match.group('prefix')}{hosts[0]}:{ports[0]}{match.group('rest')}"
    return single_url, {
        "host": ",".join(hosts),
        "port": ",".join(ports),
        "target_session_attrs": "any" if readonly else "read-write",
    }


def build_engine(url: str, readonly: bool = False) -> Engine:
    """Create a SQLAlchemy engine, safely handling SQLite vs PostgreSQL options."""
    is_sqlite = url.startswith("sqlite")
    kwargs: dict = {"pool_pre_ping": True}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        url, connect_args = split_multi_host_url(url, readonly)
        if connect_args:
            kwargs["connect_args"] = connect_args
        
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

market_replica_engine = None
MarketReplicaSessionLocal = None

if settings.market_replica_db_url:
    market_replica_engine = build_engine(settings.market_replica_db_url, readonly=True)
    MarketReplicaSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=market_replica_engine)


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
    """Verify that the market database is reachable."""
    with market_engine.connect():
        logger.info("Market database connection verified.")


def init_global_db() -> None:
    """Verify that the global database is reachable."""
    with global_engine.connect():
        logger.info("Global database connection verified.")


def init_readings_db() -> None:
    """Verify that the readings database is reachable."""
    with readings_engine.connect():
        logger.info("Readings database connection verified.")