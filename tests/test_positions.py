"""Unit tests for participant position calculations."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
import pytest

from lumigrid.models import DeviceType
from lumigrid.trading.position_calculator import (
    DeviceInfo,
    DeviceReadingData,
    calculate_participant_position,
)


@pytest.fixture
def base_interval():
    return datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)


def test_positive_net_position_solar(base_interval):
    """Participant A: 6 kWh produced, 2 kWh consumed -> net +4 kWh."""
    p_id = uuid.uuid4()
    meter_id = uuid.uuid4()
    gen_id = uuid.uuid4()

    devices = [
        DeviceInfo(id=meter_id, device_type=DeviceType.METER, name="Meter", active=True),
        DeviceInfo(
            id=gen_id,
            device_type=DeviceType.GENERATOR,
            name="Solar",
            active=True,
            selling_price_eur_kwh=Decimal("0.24"),
            production_max_kw=Decimal("50.0"),  # 50 * 0.25 = 12.5 kWh max
        ),
    ]

    readings = {
        meter_id: DeviceReadingData(device_id=meter_id, interval_start=base_interval, consumed_kwh=Decimal("2.0")),
        gen_id: DeviceReadingData(device_id=gen_id, interval_start=base_interval, produced_kwh=Decimal("6.0")),
    }

    pos = calculate_participant_position(
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        devices=devices,
        readings_by_device=readings,
    )

    assert pos.is_valid is True
    assert pos.total_production_kwh == Decimal("6.0000")
    assert pos.total_consumption_kwh == Decimal("2.0000")
    assert pos.net_kwh == Decimal("4.0000")
    assert len(pos.contributing_sources) == 1
    assert pos.contributing_sources[0].price_eur_kwh == Decimal("0.24")


def test_negative_net_position_consumer(base_interval):
    """Participant C: 0 kWh produced, 5 kWh consumed -> net -5 kWh."""
    p_id = uuid.uuid4()
    meter_id = uuid.uuid4()

    devices = [
        DeviceInfo(id=meter_id, device_type=DeviceType.METER, name="Meter", active=True),
    ]

    readings = {
        meter_id: DeviceReadingData(device_id=meter_id, interval_start=base_interval, consumed_kwh=Decimal("5.0")),
    }

    pos = calculate_participant_position(
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        devices=devices,
        readings_by_device=readings,
    )

    assert pos.is_valid is True
    assert pos.total_production_kwh == Decimal("0.0000")
    assert pos.total_consumption_kwh == Decimal("5.0000")
    assert pos.net_kwh == Decimal("-5.0000")
    assert len(pos.contributing_sources) == 0


def test_zero_net_position(base_interval):
    """Production exactly equals consumption -> net 0."""
    p_id = uuid.uuid4()
    meter_id = uuid.uuid4()
    gen_id = uuid.uuid4()

    devices = [
        DeviceInfo(id=meter_id, device_type=DeviceType.METER, name="Meter", active=True),
        DeviceInfo(
            id=gen_id,
            device_type=DeviceType.GENERATOR,
            name="Gen",
            active=True,
            selling_price_eur_kwh=Decimal("0.20"),
            production_max_kw=Decimal("20.0"),
        ),
    ]

    readings = {
        meter_id: DeviceReadingData(device_id=meter_id, interval_start=base_interval, consumed_kwh=Decimal("3.0")),
        gen_id: DeviceReadingData(device_id=gen_id, interval_start=base_interval, produced_kwh=Decimal("3.0")),
    }

    pos = calculate_participant_position(
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        devices=devices,
        readings_by_device=readings,
    )

    assert pos.is_valid is True
    assert pos.net_kwh == Decimal("0.0000")


def test_battery_discharge_contribution(base_interval):
    """Battery discharge contributes to net position."""
    p_id = uuid.uuid4()
    meter_id = uuid.uuid4()
    bat_id = uuid.uuid4()

    devices = [
        DeviceInfo(id=meter_id, device_type=DeviceType.METER, name="Meter", active=True),
        DeviceInfo(
            id=bat_id,
            device_type=DeviceType.BATTERY,
            name="Battery",
            active=True,
            selling_price_eur_kwh=Decimal("0.22"),
            capacity_max_kwh=Decimal("15.0"),
        ),
    ]

    readings = {
        meter_id: DeviceReadingData(device_id=meter_id, interval_start=base_interval, consumed_kwh=Decimal("1.0")),
        bat_id: DeviceReadingData(
            device_id=bat_id,
            interval_start=base_interval,
            discharged_kwh=Decimal("4.0"),
            stored_energy_kwh=Decimal("10.0"),
        ),
    }

    pos = calculate_participant_position(
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        devices=devices,
        readings_by_device=readings,
    )

    assert pos.is_valid is True
    assert pos.total_discharge_kwh == Decimal("4.0000")
    assert pos.net_kwh == Decimal("3.0000")
    assert len(pos.contributing_sources) == 1
    assert pos.contributing_sources[0].price_eur_kwh == Decimal("0.22")


def test_battery_charging_counts_as_consumption(base_interval):
    p_id = uuid.uuid4()
    meter_id = uuid.uuid4()
    gen_id = uuid.uuid4()
    bat_id = uuid.uuid4()

    devices = [
        DeviceInfo(id=meter_id, device_type=DeviceType.METER, name="Meter", active=True),
        DeviceInfo(
            id=gen_id,
            device_type=DeviceType.GENERATOR,
            name="Generator",
            active=True,
            production_max_kw=Decimal("5.0"),
        ),
        DeviceInfo(
            id=bat_id,
            device_type=DeviceType.BATTERY,
            name="Battery",
            active=True,
            capacity_max_kwh=Decimal("10.0"),
        ),
    ]
    readings = {
        meter_id: DeviceReadingData(
            device_id=meter_id,
            interval_start=base_interval,
            consumed_kwh=Decimal("1.0"),
        ),
        gen_id: DeviceReadingData(
            device_id=gen_id,
            interval_start=base_interval,
            produced_kwh=Decimal("1.2"),
        ),
        bat_id: DeviceReadingData(
            device_id=bat_id,
            interval_start=base_interval,
            consumed_kwh=Decimal("0.2"),
            stored_energy_kwh=Decimal("5.2"),
        ),
    }

    pos = calculate_participant_position(
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        devices=devices,
        readings_by_device=readings,
    )

    assert pos.is_valid is True
    assert pos.total_consumption_kwh == Decimal("1.2000")
    assert pos.net_kwh == Decimal("0.0000")


def test_negative_battery_consumption_is_invalid(base_interval):
    p_id = uuid.uuid4()
    bat_id = uuid.uuid4()
    devices = [
        DeviceInfo(
            id=bat_id,
            device_type=DeviceType.BATTERY,
            name="Battery",
            active=True,
            capacity_max_kwh=Decimal("10.0"),
        ),
    ]
    readings = {
        bat_id: DeviceReadingData(
            device_id=bat_id,
            interval_start=base_interval,
            consumed_kwh=Decimal("-0.2"),
        ),
    }

    pos = calculate_participant_position(
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        devices=devices,
        readings_by_device=readings,
    )

    assert pos.is_valid is False
    assert pos.validation_error == f"Negative consumption on battery {bat_id}"


def test_generator_exceeding_capacity_rejected(base_interval):
    """Production exceeding 15-minute kW capacity limit is invalid."""
    p_id = uuid.uuid4()
    meter_id = uuid.uuid4()
    gen_id = uuid.uuid4()

    devices = [
        DeviceInfo(id=meter_id, device_type=DeviceType.METER, name="Meter", active=True),
        DeviceInfo(
            id=gen_id,
            device_type=DeviceType.GENERATOR,
            name="Small Gen",
            active=True,
            selling_price_eur_kwh=Decimal("0.20"),
            production_max_kw=Decimal("4.0"),  # max 1.0 kWh per 15 min
        ),
    ]

    readings = {
        meter_id: DeviceReadingData(device_id=meter_id, interval_start=base_interval, consumed_kwh=Decimal("0.0")),
        gen_id: DeviceReadingData(device_id=gen_id, interval_start=base_interval, produced_kwh=Decimal("5.0")),  # 5 > 1
    }

    pos = calculate_participant_position(
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        devices=devices,
        readings_by_device=readings,
    )

    assert pos.is_valid is False
    assert "exceeds 15-min limit" in pos.validation_error


def test_inactive_device_ignored(base_interval):
    """Inactive devices are not included in energy calculations."""
    p_id = uuid.uuid4()
    meter_id = uuid.uuid4()
    gen_id = uuid.uuid4()

    devices = [
        DeviceInfo(id=meter_id, device_type=DeviceType.METER, name="Meter", active=True),
        DeviceInfo(
            id=gen_id,
            device_type=DeviceType.GENERATOR,
            name="Decommissioned Solar",
            active=False,
            selling_price_eur_kwh=Decimal("0.20"),
        ),
    ]

    readings = {
        meter_id: DeviceReadingData(device_id=meter_id, interval_start=base_interval, consumed_kwh=Decimal("2.0")),
        gen_id: DeviceReadingData(device_id=gen_id, interval_start=base_interval, produced_kwh=Decimal("10.0")),
    }

    pos = calculate_participant_position(
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        devices=devices,
        readings_by_device=readings,
    )

    assert pos.is_valid is True
    assert pos.total_production_kwh == Decimal("0.0000")
    assert pos.net_kwh == Decimal("-2.0000")
