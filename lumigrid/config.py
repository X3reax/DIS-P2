"""LumiGrid configuration settings."""

from functools import lru_cache
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional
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

    def _resolve_host_url(self, url: str, is_timescale: bool = False) -> str:
        # If url points to postgres or timescaledb hostname but host cannot resolve it:
        if "@postgres:" in url and not self._is_host_resolvable("postgres"):
            url = url.replace("@postgres:5432", "@localhost:5432").replace("@postgres:", "@localhost:")
        if "@timescaledb:" in url and not self._is_host_resolvable("timescaledb"):
            url = url.replace("@timescaledb:5432", "@localhost:5433").replace("@timescaledb:", "@localhost:5433")
        return url

    @property
    def market_db_url(self) -> str:
        if self.database_url:
            return self._resolve_host_url(self.database_url, is_timescale=False)
        host = self._resolve_host(self.postgres_host)
        port = self.postgres_port
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}@"
            f"{host}:{port}/{self.postgres_db}"
        )

    @property
    def readings_db_url(self) -> str:
        if self.timescale_url:
            return self._resolve_host_url(self.timescale_url, is_timescale=True)
        host = self._resolve_host(self.timescale_host)
        port = 5433 if host == "localhost" and self.timescale_port == 5432 else self.timescale_port
        return (
            f"postgresql+psycopg://{self.timescale_user}:{self.timescale_password}@"
            f"{host}:{port}/{self.timescale_db}"
        )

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
