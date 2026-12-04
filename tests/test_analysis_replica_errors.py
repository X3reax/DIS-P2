import uuid
from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from lumigrid.api import analysis_app
from lumigrid.api.analysis_app import AnalysisSessionProvider, get_analysis_provider
from lumigrid.models import Base, ReadingsBase

REGIONS = ["SOUTH_WEST_FINLAND", "NORTH_FINLAND", "SOUTH_EAST_FINLAND"]


def test_replica_outage_is_readable_and_isolated_to_its_region(monkeypatch):
    market_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    readings_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=market_engine)
    ReadingsBase.metadata.create_all(bind=readings_engine)
    market_factory = sessionmaker(bind=market_engine)
    readings_factory = sessionmaker(bind=readings_engine)

    class UnavailableSession:
        def _raise_connection_error(self, *args, **kwargs):
            raise OperationalError("connect", {}, OSError("connection refused"))

        execute = _raise_connection_error
        scalars = _raise_connection_error
        get = _raise_connection_error

        def close(self):
            pass

    provider = AnalysisSessionProvider()
    provider._db_factories = {region: market_factory for region in REGIONS}
    provider._db_factories["SOUTH_WEST_FINLAND"] = UnavailableSession
    provider._ts_factories = {region: readings_factory for region in REGIONS}
    provider._initialized = True
    analysis_app.app.dependency_overrides[get_analysis_provider] = lambda: provider

    try:
        with TestClient(analysis_app.app) as client:
            summary = client.get(
                f"/v1/analysis/participant/SOUTH_WEST_FINLAND/{uuid.uuid4()}/summary"
            )
            assert summary.status_code == 503
            assert "SOUTH_WEST_FINLAND" in summary.json()["detail"]
            assert "replica could not be reached" in summary.json()["detail"]

            provider._db_factories["SOUTH_WEST_FINLAND"] = market_factory

            def compute_summary(region_id, db, ts):
                if region_id == "SOUTH_WEST_FINLAND":
                    raise OperationalError("connect", {}, OSError("connection refused"))
                return SimpleNamespace(
                    latest_processed_interval=None,
                    total_production_kwh=Decimal("0"),
                    total_consumption_kwh=Decimal("0"),
                    total_energy_traded_kwh=Decimal("0"),
                    trade_count=0,
                    total_monetary_volume_eur=Decimal("0"),
                    average_execution_price_eur_kwh=None,
                    unmatched_energy_kwh=Decimal("0"),
                    active_devices=0,
                    total_devices=0,
                    participant_count=0,
                    latest_production_kw=Decimal("0"),
                    latest_consumption_kw=Decimal("0"),
                    surplus_deficit_kw=Decimal("0"),
                    sparkline_production_kw=[],
                    sparkline_consumption_kw=[],
                )

            monkeypatch.setattr(analysis_app, "compute_region_summary", compute_summary)
            overview = client.get("/v1/analysis/overview?period=24h")
            assert overview.status_code == 200
            region_status = {
                region["region_id"]: region["online"]
                for region in overview.json()["regions"]
            }
            assert region_status == {
                "SOUTH_WEST_FINLAND": False,
                "NORTH_FINLAND": True,
                "SOUTH_EAST_FINLAND": True,
            }
    finally:
        analysis_app.app.dependency_overrides.clear()
        market_engine.dispose()
        readings_engine.dispose()
