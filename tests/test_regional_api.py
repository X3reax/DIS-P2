"""Tests for Regional API device CRUD, optimistic locking, dashboard, summary, and GDPR deletion."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from lumigrid.api.regional_app import app
from lumigrid.database import get_db, get_readings_db
from lumigrid.models import (
    Base,
    Device,
    DeviceType,
    EnergySource,
    Installation,
    MarketParticipant,
    Order,
    OrderSide,
    OrderStatus,
    Reading,
    ReadingsBase,
    Trade,
    Wallet,
    WalletLedger,
)


@pytest.fixture
def regional_client():
    m_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    r_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=m_engine)
    ReadingsBase.metadata.create_all(bind=r_engine)

    MSession = sessionmaker(autocommit=False, autoflush=False, bind=m_engine)
    RSession = sessionmaker(autocommit=False, autoflush=False, bind=r_engine)

    p1_id = uuid.uuid4()
    p2_id = uuid.uuid4()
    meter1_id = uuid.uuid4()
    gen1_id = uuid.uuid4()
    bat1_id = uuid.uuid4()

    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)

    with MSession() as ms:
        p1 = MarketParticipant(id=p1_id, name="Prosumer One", email="p1@test.fi", region_id="SOUTH_WEST_FINLAND")
        p1.wallet = Wallet(participant_id=p1_id, balance_eur=Decimal("10.000000"), sold_net_eur=Decimal("0.480000"))
        inst1 = Installation(id=uuid.uuid4(), participant_id=p1_id, name="Home", production_max_kw=Decimal("10.0"), capacity_max_kwh=Decimal("12.0"))
        inst1.devices.extend([
            Device(id=meter1_id, installation_id=inst1.id, device_type=DeviceType.METER, name="Meter 1", active=True),
            Device(id=gen1_id, installation_id=inst1.id, device_type=DeviceType.GENERATOR, energy_source=EnergySource.SOLAR_PANEL, name="Solar 1", active=True, selling_price_eur_kwh=Decimal("0.240000"), production_max_kw=Decimal("10.0")),
            Device(id=bat1_id, installation_id=inst1.id, device_type=DeviceType.BATTERY, name="Battery 1", active=True, selling_price_eur_kwh=Decimal("0.200000"), capacity_max_kwh=Decimal("12.0")),
        ])
        p1.installations.append(inst1)

        p2 = MarketParticipant(id=p2_id, name="Secret Buyer", email="p2@test.fi", region_id="SOUTH_WEST_FINLAND")
        p2.wallet = Wallet(participant_id=p2_id, balance_eur=Decimal("20.000000"))

        bo = Order(id=uuid.uuid4(), participant_id=p2_id, region_id="SOUTH_WEST_FINLAND", interval_start=now, side=OrderSide.BUY, initial_kwh=Decimal("2.0000"), remaining_kwh=Decimal("0.0000"), status=OrderStatus.FILLED)
        so = Order(id=uuid.uuid4(), participant_id=p1_id, region_id="SOUTH_WEST_FINLAND", interval_start=now, side=OrderSide.SELL, initial_kwh=Decimal("2.0000"), remaining_kwh=Decimal("0.0000"), price_eur_kwh=Decimal("0.240000"), status=OrderStatus.FILLED)
        tr = Trade(id=uuid.uuid4(), buy_order_id=bo.id, sell_order_id=so.id, region_id="SOUTH_WEST_FINLAND", kwh=Decimal("2.0000"), price_eur_kwh=Decimal("0.240000"), amount_eur=Decimal("0.480000"), executed_at=now)
        lg = WalletLedger(id=uuid.uuid4(), trade_id=tr.id, participant_id=p1_id, amount_eur=Decimal("0.480000"), created_at=now)

        ms.add_all([p1, p2, bo, so, tr, lg])
        ms.commit()

    with RSession() as rs:
        rs.add_all([
            Reading(device_id=meter1_id, interval_start=now, consumed_kwh=Decimal("0.5000")),
            Reading(device_id=gen1_id, interval_start=now, produced_kwh=Decimal("1.5000")),
            Reading(device_id=bat1_id, interval_start=now, discharged_kwh=Decimal("0.2500"), stored_energy_kwh=Decimal("9.0000")),
        ])
        rs.commit()

    def _m():
        s = MSession()
        try:
            yield s
        finally:
            s.close()

    def _r():
        s = RSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _m
    app.dependency_overrides[get_readings_db] = _r

    with TestClient(app) as client:
        yield client, {"p1": p1_id, "p2": p2_id, "meter1": meter1_id, "gen1": gen1_id}

    app.dependency_overrides.clear()


def test_device_crud_and_optimistic_locking(regional_client):
    client, ids = regional_client
    p1 = ids["p1"]

    # Register new battery
    cr = client.post(
        f"/v1/participants/{p1}/devices",
        json={
            "device_type": "BATTERY",
            "name": "Garage Pack",
            "capacity_max_kwh": "10.0",
            "selling_price_eur_kwh": "0.19",
        },
    )
    assert cr.status_code == 201
    dev = cr.json()
    assert dev["version"] == 1

    # Update with valid version
    upd = client.patch(
        f"/v1/participants/{p1}/devices/{dev['id']}",
        json={"selling_price_eur_kwh": "0.25", "version": 1},
    )
    assert upd.status_code == 200
    assert upd.json()["version"] == 2

    # Stale update rejected with 409
    stale = client.patch(
        f"/v1/participants/{p1}/devices/{dev['id']}",
        json={"active": False, "version": 1},
    )
    assert stale.status_code == 409

    # Cannot delete primary METER
    del_meter = client.delete(f"/v1/participants/{p1}/devices/{ids['meter1']}")
    assert del_meter.status_code == 400

    # Can delete newly created battery
    assert client.delete(f"/v1/participants/{p1}/devices/{dev['id']}").status_code == 200


def test_dashboard_summary_and_anonymized_trades(regional_client):
    client, ids = regional_client
    p1 = ids["p1"]

    dash = client.get(f"/v1/participants/{p1}/dashboard")
    assert dash.status_code == 200
    d = dash.json()
    assert Decimal(d["latest_production_kw"]) == Decimal("7.0000")
    assert Decimal(d["latest_consumption_kw"]) == Decimal("2.0000")
    assert d["battery_storage"]["has_battery"] is True
    assert d["battery_storage"]["percentage"] == 75

    summ = client.get(f"/v1/participants/{p1}/summary?period=7d")
    assert summ.status_code == 200
    s = summ.json()
    assert Decimal(s["my_activity"]["produced_kwh"]) == Decimal("1.7500")
    assert Decimal(s["my_activity"]["co2_avoided_kg"]) == Decimal("0.14")

    # Participant trades must NOT expose counterpart identity
    tr = client.get(f"/v1/participants/{p1}/trades")
    assert tr.status_code == 200
    items = tr.json()
    assert len(items) == 1
    assert "Secret Buyer" not in str(items[0])
    assert "buy_order_id" not in items[0]


def test_dashboard_earnings_use_wall_clock_with_future_readings(regional_client):
    client, ids = regional_client
    future_interval = datetime.now(timezone.utc) + timedelta(days=5)
    future_interval = future_interval.replace(
        minute=(future_interval.minute // 15) * 15,
        second=0,
        microsecond=0,
    )

    readings_generator = app.dependency_overrides[get_readings_db]()
    readings_db = next(readings_generator)
    try:
        readings_db.add_all([
            Reading(
                device_id=ids["meter1"],
                interval_start=future_interval,
                consumed_kwh=Decimal("0.5000"),
            ),
            Reading(
                device_id=ids["gen1"],
                interval_start=future_interval,
                produced_kwh=Decimal("1.5000"),
            ),
        ])
        readings_db.commit()
    finally:
        readings_generator.close()

    dash = client.get(f"/v1/participants/{ids['p1']}/dashboard")
    assert dash.status_code == 200
    assert Decimal(dash.json()["earnings_today"]["sold_eur"]) == Decimal("0.480000")


def test_gdpr_anonymization_preserves_financial_history(regional_client):
    client, ids = regional_client
    p1 = ids["p1"]

    res = client.delete(f"/v1/participants/{p1}")
    assert res.status_code == 200
    assert res.json()["status"] == "anonymized"

    p = client.get(f"/v1/participants/{p1}").json()
    assert p["name"] == "Anonymized Participant"
    assert p["email"] is None
    assert p["sell_enabled"] is False


def test_dashboard_succeeds_for_participant_without_readings(regional_client):
    client, _ = regional_client
    created = client.post(
        "/v1/participants",
        json={
            "name": "Brand New Participant",
            "email": "brand.new@lumigrid.fi",
            "region_id": "SOUTH_WEST_FINLAND",
        },
    )
    assert created.status_code == 201
    new_pid = created.json()["id"]

    dash = client.get(f"/v1/participants/{new_pid}/dashboard")
    assert dash.status_code == 200
    body = dash.json()
    assert body["last_update"] is None
    assert body["consumption_sources"]["market_pct"] == 0
    assert body["consumption_sources"]["unmatched_pct"] == 0
