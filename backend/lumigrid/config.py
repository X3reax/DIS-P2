"""LumiGrid configuration settings."""

from pathlib import Path
from functools import lru_cache
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

# Invariant rounding policies
ENERGY_PLACES = Decimal("0.0001")
MONEY_PLACES = Decimal("0.000001")
ROUNDING_MODE = ROUND_HALF_UP


def round_energy(val: Decimal) -> Decimal:
    return val.quantize(ENERGY_PLACES, rounding=ROUNDING_MODE)


def round_money(val: Decimal) -> Decimal:
    return val.quantize(MONEY_PLACES, rounding=ROUNDING_MODE)


def parse_region_url_map(raw: str) -> Dict[str, str]:
    """Parse comma-separated REGION=URL pairs into a dict."""
    result: Dict[str, str] = {}
    if not raw:
        return result
    for part in raw.split(","):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        v = v.strip().rstrip("/")
        if k and v:
            result[k] = v
    return result


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Regional settings
    region_id: str = Field(default="SOUTH_WEST_FINLAND", alias="REGION_ID")

    # Transactional PostgreSQL (market, wallets, orders, trades)
    postgres_user: str = Field(default="lumigrid", alias="POSTGRES_USER")
    postgres_password: str = Field(default="lumigrid_secret", alias="POSTGRES_PASSWORD")
    postgres_host: str = Field(default="localhost", alias="POSTGRES_HOST")
    postgres_port: int = Field(default=5432, alias="POSTGRES_PORT")
    postgres_db: str = Field(default="lumigrid_market", alias="POSTGRES_DB")
    database_url: Optional[str] = Field(default=None, alias="DATABASE_URL")

    market_replica_db_url: str | None = None

    # Global Entry Layer PostgreSQL (users, administrators, action catalog, audit log)
    global_database_url: Optional[str] = Field(default=None, alias="GLOBAL_DATABASE_URL")

    # TimescaleDB (meter readings)
    timescale_user: str = Field(default="lumigrid", alias="TIMESCALE_USER")
    timescale_password: str = Field(default="lumigrid_secret", alias="TIMESCALE_PASSWORD")
    timescale_host: str = Field(default="localhost", alias="TIMESCALE_HOST")
    timescale_port: int = Field(default=5432, alias="TIMESCALE_PORT")
    timescale_db: str = Field(default="lumigrid_readings", alias="TIMESCALE_DB")
    timescale_url: Optional[str] = Field(default=None, alias="TIMESCALE_URL")

    # Apache Kafka
    kafka_bootstrap_servers: str = Field(default="localhost:9092", alias="KAFKA_BOOTSTRAP_SERVERS")

    # Simulation and Trading Timing
    simulation_mode: str = Field(default="DEMO", alias="SIMULATION_MODE")
    demo_interval_seconds: int = Field(default=5, alias="DEMO_INTERVAL_SECONDS")
    interval_timeout_seconds: int = Field(default=10, alias="INTERVAL_TIMEOUT_SECONDS")
    
    # Must equal "seed" in scripts/seed/config/default.json so live readings continue the seeded history
    simulation_seed: int = Field(default=42, alias="SIMULATION_SEED")

    # Auth & JWT
    jwt_secret: str = Field(
        default="lumigrid-mockup-dev-secret-change-in-prod",
        alias="JWT_SECRET",
    )
    jwt_expire_minutes: int = Field(default=480, alias="JWT_EXPIRE_MINUTES")

    # Global API routing & Analysis Layer
    region_api_urls: str = Field(
        default="SOUTH_WEST_FINLAND=http://localhost:8001",
        alias="REGION_API_URLS",
    )
    analysis_api_url: Optional[str] = Field(default=None, alias="ANALYSIS_API_URL")
    analysis_region_db_urls: str = Field(default="", alias="ANALYSIS_REGION_DB_URLS")
    analysis_region_ts_urls: str = Field(default="", alias="ANALYSIS_REGION_TS_URLS")

    # API
    api_host: str = Field(default="0.0.0.0", alias="API_HOST")
    api_port: int = Field(default=8000, alias="API_PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    @staticmethod
    def _is_host_resolvable(hostname: str) -> bool:
        import socket
        try:
            socket.gethostbyname(hostname)
            return True
        except socket.gaierror:
            return False

    def _resolve_host(self, host: str) -> str:
        if not self._is_host_resolvable(host):
            return "localhost"
        return host

    def _resolve_host_url(self, url: str) -> str:
        replacements = {
            # Regional on port 5432
            "postgres": ("localhost", "5432"),
            # Readings on port 5433
            "timescaledb": ("localhost", "5433"),
            # Global on port 5434
            "postgres-global": ("localhost", "5434"),
        }

        for docker_host, (local_host, local_port) in replacements.items():
            if f"@{docker_host}:" in url and not self._is_host_resolvable(docker_host):
                import re   # regular expression handler

                url = re.sub(
                    rf"@{re.escape(docker_host)}:\d+",
                    f"@{local_host}:{local_port}",
                    url,
                )

        return url

    @property
    def market_db_url(self) -> str:
        if self.database_url:
            return self._resolve_host_url(self.database_url)
        host = self._resolve_host(self.postgres_host)
        port = self.postgres_port
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}@"
            f"{host}:{port}/{self.postgres_db}"
        )

    @property
    def effective_global_db_url(self) -> str:
        if self.global_database_url:
            return self._resolve_host_url(self.global_database_url)
        return self.market_db_url

    @property
    def readings_db_url(self) -> str:
        if self.timescale_url:
            return self._resolve_host_url(self.timescale_url)
        host = self._resolve_host(self.timescale_host)
        port = 5433 if host == "localhost" and self.timescale_port == 5432 else self.timescale_port
        return (
            f"postgresql+psycopg://{self.timescale_user}:{self.timescale_password}@"
            f"{host}:{port}/{self.timescale_db}"
        )

    @property
    def parsed_region_api_urls(self) -> Dict[str, str]:
        return parse_region_url_map(self.region_api_urls)

    @property
    def parsed_analysis_region_db_urls(self) -> Dict[str, str]:
        return {
            k: self._resolve_host_url(v)
            for k, v in parse_region_url_map(self.analysis_region_db_urls).items()
        }

    @property
    def parsed_analysis_region_ts_urls(self) -> Dict[str, str]:
        return {
            k: self._resolve_host_url(v)
            for k, v in parse_region_url_map(self.analysis_region_ts_urls).items()
        }

    @property
    def effective_kafka_servers(self) -> str:
        servers = self.kafka_bootstrap_servers
        if "kafka:" in servers and not self._is_host_resolvable("kafka"):
            return servers.replace("kafka:9092", "localhost:9094")
        return servers

    @property
    def kafka_topic_readings(self) -> str:
        clean_region = self.region_id.lower().replace("-", "_")
        return f"readings.{clean_region}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
