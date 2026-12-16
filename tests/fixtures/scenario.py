"""Isolated database fixtures for the legacy integration scenarios."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from typing import Iterator
from uuid import UUID, uuid5

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

import lumigrid.database as db_mod
from lumigrid.auth import hash_password
from lumigrid.models import (
    Administrator,
    AdministratorAction,
    Base,
    Device,
    DeviceType,
    EnergySource,
    GlobalBase,
    Installation,
    MarketParticipant,
    Order,
    OrderSide,
    OrderStatus,
    ReadingsBase,
    Reading,
    Trade,
    User,
    UserRole,
    Wallet,
    WalletLedger,
)


REGIONS = {
    "SOUTH_WEST_FINLAND": "south_west",
    "NORTH_FINLAND": "north",
    "SOUTH_EAST_FINLAND": "south_east",
}
SEED_NAMESPACE = UUID("a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d")

PARTICIPANT_A_ID = uuid5(SEED_NAMESPACE, "participant_a")
PARTICIPANT_B_ID = uuid5(SEED_NAMESPACE, "participant_b")
PARTICIPANT_C_ID = uuid5(SEED_NAMESPACE, "participant_c")
PARTICIPANT_F_ID = uuid5(SEED_NAMESPACE, "participant_f")
PARTICIPANT_H_ID = uuid5(SEED_NAMESPACE, "participant_h_north")
PARTICIPANT_SE1_ID = uuid5(SEED_NAMESPACE, "participant_se_solar")

METER_A_ID = uuid5(SEED_NAMESPACE, "meter_a")
GEN_A_ID = uuid5(SEED_NAMESPACE, "gen_a")
METER_B_ID = uuid5(SEED_NAMESPACE, "meter_b")
GEN_B_ID = uuid5(SEED_NAMESPACE, "gen_b")
METER_C_ID = uuid5(SEED_NAMESPACE, "meter_c")
METER_F_ID = uuid5(SEED_NAMESPACE, "meter_f")
GEN_F_ID = uuid5(SEED_NAMESPACE, "gen_f")
METER_H_ID = uuid5(SEED_NAMESPACE, "meter_h")
GEN_H_ID = uuid5(SEED_NAMESPACE, "gen_h")

ADMIN_SAM_ID = uuid5(SEED_NAMESPACE, "admin_sam_taylor")
ADMIN_OPERATOR_ID = uuid5(SEED_NAMESPACE, "admin_grid_operator")
ADMIN_ANALYST_ID = uuid5(SEED_NAMESPACE, "admin_market_analyst")


def _read_test_urls(variable: str, expected: dict[str, str]) -> dict[str, str]:
    raw = os.environ.get(variable, "")
    if not raw:
        raise RuntimeError(f"{variable} must contain URLs for all test databases.")

    urls: dict[str, str] = {}
    for entry in raw.split(";"):
        region, separator, url = entry.partition("=")
        if not separator or not region or not url:
            raise RuntimeError(f"Invalid {variable} entry: {entry!r}")
        if region in urls:
            raise RuntimeError(f"Duplicate region in {variable}: {region}")
        urls[region] = url

    if set(urls) != set(expected):
        raise RuntimeError(
            f"{variable} must define exactly {sorted(expected)}; found {sorted(urls)}."
        )

    for region, url in urls.items():
        database_name = make_url(url).database
        if database_name != expected[region]:
            raise RuntimeError(
                f"Refusing non-test database in {variable} for {region}: {database_name!r}"
            )
        lowered = database_name.lower()
        if "test" not in lowered and (
            lowered.startswith("lumigrid_market_")
            or lowered.startswith("lumigrid_readings_")
            or lowered == "lumigrid_global"
        ):
            raise RuntimeError(f"Refusing demo database URL: {database_name}")

    return urls


def _test_database_url(variable: str, expected_name: str) -> str:
    url = os.environ.get(variable, "")
    if not url:
        raise RuntimeError(f"{variable} must point to {expected_name}.")
    database_name = make_url(url).database
    if database_name != expected_name:
        raise RuntimeError(
            f"Refusing {variable} database {database_name!r}; expected {expected_name!r}."
        )
    return url


def _device(
    device_id: UUID,
    installation_id: UUID,
    kind: DeviceType,
    name: str,
    serial: str,
    *,
    source: EnergySource | None = None,
    price: str | None = None,
    production: str | None = None,
) -> Device:
    return Device(
        id=device_id,
        installation_id=installation_id,
        device_type=kind,
        energy_source=source,
        name=name,
        device_model="Test fixture device",
        serial_number=serial,
        active=True,
        selling_price_eur_kwh=Decimal(price) if price is not None else None,
        production_max_kw=Decimal(production) if production is not None else None,
    )


def _participant(
    participant_id: UUID,
    name: str,
    email: str,
    region: str,
    installation_name: str,
    installation_key: str,
    devices: list[Device],
    *,
    sell_enabled: bool = True,
) -> MarketParticipant:
    installation_id = uuid5(SEED_NAMESPACE, installation_key)
    for device in devices:
        device.installation_id = installation_id
    installation = Installation(
        id=installation_id,
        participant_id=participant_id,
        name=installation_name,
        devices=devices,
    )
    participant = MarketParticipant(
        id=participant_id,
        name=name,
        email=email,
        region_id=region,
        buy_enabled=True,
        sell_enabled=sell_enabled,
        wallet=Wallet(
            participant_id=participant_id,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        ),
        installations=[installation],
    )
    return participant


def _participants_by_region() -> dict[str, list[MarketParticipant]]:
    sw = [
        _participant(
            PARTICIPANT_A_ID,
            "Alex Rivera (Solar Prosumer)",
            "alex.rivera@lumigrid.fi",
            "SOUTH_WEST_FINLAND",
            "Installation A",
            "inst_a",
            [
                _device(METER_A_ID, uuid5(SEED_NAMESPACE, "inst_a"), DeviceType.METER, "Main Consumption Meter A", "#1001-SW"),
                _device(GEN_A_ID, uuid5(SEED_NAMESPACE, "inst_a"), DeviceType.GENERATOR, "Rooftop Solar A", "#8943-XY", source=EnergySource.SOLAR_PANEL, price="0.240000", production="50.0"),
            ],
        ),
        _participant(
            PARTICIPANT_B_ID,
            "Mikko Korhonen (Wind Prosumer)",
            "mikko.korhonen@lumigrid.fi",
            "SOUTH_WEST_FINLAND",
            "Installation B",
            "inst_b",
            [
                _device(METER_B_ID, uuid5(SEED_NAMESPACE, "inst_b"), DeviceType.METER, "Main Consumption Meter B", "#1002-SW"),
                _device(GEN_B_ID, uuid5(SEED_NAMESPACE, "inst_b"), DeviceType.GENERATOR, "Small Wind Turbine B", "#7721-WT", source=EnergySource.WIND_TURBINE, price="0.200000", production="50.0"),
            ],
        ),
        _participant(
            PARTICIPANT_C_ID,
            "Laura Virtanen (Consumer)",
            "laura.virtanen@lumigrid.fi",
            "SOUTH_WEST_FINLAND",
            "Installation C",
            "inst_c",
            [_device(METER_C_ID, uuid5(SEED_NAMESPACE, "inst_c"), DeviceType.METER, "Main Consumption Meter C", "#1003-SW")],
        ),
        _participant(
            PARTICIPANT_F_ID,
            "Suspended Seller F",
            "suspended.seller@lumigrid.fi",
            "SOUTH_WEST_FINLAND",
            "Installation F",
            "inst_f",
            [
                _device(METER_F_ID, uuid5(SEED_NAMESPACE, "inst_f"), DeviceType.METER, "Main Consumption Meter F", "#1006-SW"),
                _device(GEN_F_ID, uuid5(SEED_NAMESPACE, "inst_f"), DeviceType.GENERATOR, "Micro Gen F", "#6001-SP", source=EnergySource.SOLAR_PANEL, price="0.150000", production="20.0"),
            ],
            sell_enabled=False,
        ),
    ]
    north = [
        _participant(
            PARTICIPANT_H_ID,
            "Olli Makinen (Arctic Wind)",
            "olli.makinen@lumigrid.fi",
            "NORTH_FINLAND",
            "Installation H",
            "inst_h",
            [
                _device(METER_H_ID, uuid5(SEED_NAMESPACE, "inst_h"), DeviceType.METER, "Main Consumption Meter H", "#2001-NF"),
                _device(GEN_H_ID, uuid5(SEED_NAMESPACE, "inst_h"), DeviceType.GENERATOR, "Arctic Wind Turbine H", "#2002-NF", source=EnergySource.WIND_TURBINE, price="0.180000", production="40.0"),
            ],
        )
    ]
    south_east = [
        _participant(
            PARTICIPANT_SE1_ID,
            "Jukka Heikkinen (Lappeenranta Solar)",
            "jukka.heikkinen@lumigrid.fi",
            "SOUTH_EAST_FINLAND",
            "Saimaa Solar Roof",
            "inst_se1",
            [
                _device(uuid5(SEED_NAMESPACE, "meter_se1"), uuid5(SEED_NAMESPACE, "inst_se1"), DeviceType.METER, "Saimaa Meter", "#3001-SE"),
                _device(uuid5(SEED_NAMESPACE, "gen_se1"), uuid5(SEED_NAMESPACE, "inst_se1"), DeviceType.GENERATOR, "Saimaa Solar Array", "#3002-SE", source=EnergySource.SOLAR_PANEL, price="0.210000", production="45.0"),
            ],
        )
    ]
    return {
        "SOUTH_WEST_FINLAND": sw,
        "NORTH_FINLAND": north,
        "SOUTH_EAST_FINLAND": south_east,
    }


class TestDatabases:
    def __init__(self) -> None:
        expected_markets = {
            region: f"lumigrid_test_market_{slug}" for region, slug in REGIONS.items()
        }
        expected_readings = {
            region: f"lumigrid_test_readings_{slug}" for region, slug in REGIONS.items()
        }
        self.market_urls = _read_test_urls("TEST_MARKET_DATABASE_URLS", expected_markets)
        self.readings_urls = _read_test_urls("TEST_READINGS_DATABASE_URLS", expected_readings)
        self.global_url = _test_database_url("GLOBAL_DATABASE_URL", "lumigrid_test_global")
        _test_database_url("DATABASE_URL", expected_markets["SOUTH_WEST_FINLAND"])
        _test_database_url("TIMESCALE_URL", expected_readings["SOUTH_WEST_FINLAND"])

        self.market_engines = {
            region: create_engine(url, pool_pre_ping=True)
            for region, url in self.market_urls.items()
        }
        self.readings_engines = {
            region: create_engine(url, pool_pre_ping=True)
            for region, url in self.readings_urls.items()
        }
        self.global_engine = create_engine(self.global_url, pool_pre_ping=True)
        self.market_factories = {
            region: sessionmaker(
                autocommit=False,
                autoflush=False,
                bind=engine,
                expire_on_commit=False,
            )
            for region, engine in self.market_engines.items()
        }
        self.readings_factories = {
            region: sessionmaker(autocommit=False, autoflush=False, bind=engine)
            for region, engine in self.readings_engines.items()
        }
        self.global_factory = sessionmaker(
            autocommit=False, autoflush=False, bind=self.global_engine
        )

    def close(self) -> None:
        for engine in (*self.market_engines.values(), *self.readings_engines.values()):
            engine.dispose()
        self.global_engine.dispose()

    def reset(self, *, seed_history: bool = False) -> None:
        for engine in self.market_engines.values():
            Base.metadata.drop_all(bind=engine)
            Base.metadata.create_all(bind=engine)
            engine.dispose()
        for engine in self.readings_engines.values():
            ReadingsBase.metadata.drop_all(bind=engine)
            ReadingsBase.metadata.create_all(bind=engine)
            engine.dispose()
        GlobalBase.metadata.drop_all(bind=self.global_engine)
        GlobalBase.metadata.create_all(bind=self.global_engine)
        self.global_engine.dispose()
        db_mod.market_engine.dispose()
        db_mod.readings_engine.dispose()
        db_mod.global_engine.dispose()
        db_mod.market_engine = db_mod.build_engine(
            self.market_urls["SOUTH_WEST_FINLAND"]
        )
        db_mod.SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=db_mod.market_engine,
        )
        db_mod.readings_engine = db_mod.build_engine(
            self.readings_urls["SOUTH_WEST_FINLAND"]
        )
        db_mod.ReadingsSessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=db_mod.readings_engine,
        )
        db_mod.global_engine = db_mod.build_engine(self.global_url)
        db_mod.GlobalSessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=db_mod.global_engine,
        )

        participants = _participants_by_region()
        for region, region_participants in participants.items():
            with self.market_factories[region]() as session:
                session.add_all(region_participants)
                session.flush()
                self._seed_readings(region, region_participants)
                session.commit()

        self._seed_global_users(participants)
        if seed_history:
            self._seed_trade_history()

    def _seed_readings(
        self,
        region: str,
        participants: list[MarketParticipant],
    ) -> None:
        interval = datetime.now(timezone.utc).replace(
            minute=(datetime.now(timezone.utc).minute // 15) * 15,
            second=0,
            microsecond=0,
        ) - timedelta(minutes=15)
        energy = {
            METER_A_ID: {"consumed_kwh": Decimal("2.0000")},
            GEN_A_ID: {"produced_kwh": Decimal("6.0000")},
            METER_B_ID: {"consumed_kwh": Decimal("1.0000")},
            GEN_B_ID: {"produced_kwh": Decimal("3.0000")},
            METER_C_ID: {"consumed_kwh": Decimal("5.0000")},
            METER_F_ID: {"consumed_kwh": Decimal("1.0000")},
            GEN_F_ID: {"produced_kwh": Decimal("2.0000")},
            METER_H_ID: {"consumed_kwh": Decimal("1.0000")},
            GEN_H_ID: {"produced_kwh": Decimal("6.0000")},
        }
        readings = []
        for participant in participants:
            for installation in participant.installations:
                for device in installation.devices:
                    values = energy.get(device.id, {})
                    readings.append(
                        Reading(
                            device_id=device.id,
                            interval_start=interval,
                            produced_kwh=values.get("produced_kwh", Decimal("0.0000")),
                            consumed_kwh=values.get("consumed_kwh", Decimal("0.0000")),
                            discharged_kwh=Decimal("0.0000"),
                        )
                    )
        with self.readings_factories[region]() as session:
            session.add_all(readings)
            session.commit()

    def _seed_global_users(
        self,
        participants: dict[str, list[MarketParticipant]],
    ) -> None:
        with self.global_factory() as session:
            for region_participants in participants.values():
                for participant in region_participants:
                    session.add(
                        User(
                            id=participant.id,
                            legal_full_name=participant.name,
                            email=participant.email,
                            password_hash=hash_password("password123"),
                            role=UserRole.MARKET_PARTICIPANT,
                            region_id=participant.region_id,
                        )
                    )

            for user_id, name, email, password, level in [
                (ADMIN_SAM_ID, "Sam Taylor", "sam.taylor@lumigrid.fi", "admin123", 5),
                (ADMIN_OPERATOR_ID, "Grid Operator", "operator@lumigrid.fi", "operator123", 2),
                (ADMIN_ANALYST_ID, "Market Analyst", "analyst@lumigrid.fi", "analyst123", 1),
            ]:
                user = User(
                    id=user_id,
                    legal_full_name=name,
                    email=email,
                    password_hash=hash_password(password),
                    role=UserRole.ADMINISTRATOR,
                    region_id=None,
                )
                user.administrator = Administrator(id=user_id, admin_level=level)
                session.add(user)

            action = AdministratorAction(
                id=uuid5(SEED_NAMESPACE, "action_CREATE_ADMIN"),
                action="CREATE_ADMIN",
                reason="Test fixture action",
                minimum_required_level=4,
            )
            session.add(action)
            session.commit()

    def _seed_trade_history(self) -> None:
        executed_at = datetime.now(timezone.utc) - timedelta(minutes=30)
        buy_id = uuid5(SEED_NAMESPACE, "history_buy_order")
        sell_id = uuid5(SEED_NAMESPACE, "history_sell_order")
        trade_id = uuid5(SEED_NAMESPACE, "history_trade")
        with self.market_factories["SOUTH_WEST_FINLAND"]() as session:
            session.add_all(
                [
                    Order(
                        id=buy_id,
                        participant_id=PARTICIPANT_C_ID,
                        region_id="SOUTH_WEST_FINLAND",
                        interval_start=executed_at,
                        side=OrderSide.BUY,
                        initial_kwh=Decimal("2.0000"),
                        remaining_kwh=Decimal("0.0000"),
                        status=OrderStatus.FILLED,
                    ),
                    Order(
                        id=sell_id,
                        participant_id=PARTICIPANT_A_ID,
                        region_id="SOUTH_WEST_FINLAND",
                        interval_start=executed_at,
                        side=OrderSide.SELL,
                        initial_kwh=Decimal("2.0000"),
                        remaining_kwh=Decimal("0.0000"),
                        price_eur_kwh=Decimal("0.240000"),
                        status=OrderStatus.FILLED,
                    ),
                ]
            )
            session.flush()
            trade = Trade(
                id=trade_id,
                buy_order_id=buy_id,
                sell_order_id=sell_id,
                region_id="SOUTH_WEST_FINLAND",
                kwh=Decimal("2.0000"),
                price_eur_kwh=Decimal("0.240000"),
                amount_eur=Decimal("0.480000"),
                executed_at=executed_at,
            )
            session.add(trade)
            session.flush()
            session.add_all(
                [
                    WalletLedger(
                        trade_id=trade_id,
                        participant_id=PARTICIPANT_A_ID,
                        amount_eur=Decimal("0.480000"),
                    ),
                    WalletLedger(
                        trade_id=trade_id,
                        participant_id=PARTICIPANT_C_ID,
                        amount_eur=Decimal("-0.480000"),
                    ),
                ]
            )
            session.commit()

    @contextmanager
    def region(self, region: str) -> Iterator[None]:
        old_market = db_mod.SessionLocal
        old_readings = db_mod.ReadingsSessionLocal
        old_market_engine = db_mod.market_engine
        old_readings_engine = db_mod.readings_engine
        db_mod.SessionLocal = self.market_factories[region]
        db_mod.ReadingsSessionLocal = self.readings_factories[region]
        db_mod.market_engine = self.market_engines[region]
        db_mod.readings_engine = self.readings_engines[region]
        try:
            yield
        finally:
            db_mod.SessionLocal = old_market
            db_mod.ReadingsSessionLocal = old_readings
            db_mod.market_engine = old_market_engine
            db_mod.readings_engine = old_readings_engine


@pytest.fixture(scope="session")
def test_databases() -> Iterator[TestDatabases]:
    databases = TestDatabases()
    try:
        yield databases
    finally:
        databases.close()
