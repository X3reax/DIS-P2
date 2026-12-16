
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from scripts.seed import readings as readings_seed
from lumigrid.models import DeviceType, EnergySource
from lumigrid.simulator.profiles import local_hour
from scripts.seed.readings import (
    generate_readings,
    get_interval_window,
    reset_readings_database,
    run_seed,
)
from scripts.seed.validators import validate_readings_data


NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)


def make_devices():
    return [
        NS(
            id="meter-1",
            device_type=DeviceType.METER,
            active=True,
            energy_source=None,
            production_max_kw=None,
            capacity_max_kwh=None,
        ),
        NS(
            id="generator-1",
            device_type=DeviceType.GENERATOR,
            active=True,
            energy_source=EnergySource.SOLAR_PANEL,
            production_max_kw=Decimal("10"),
            capacity_max_kwh=None,
        ),
        NS(
            id="battery-1",
            device_type=DeviceType.BATTERY,
            active=True,
            energy_source=None,
            production_max_kw=None,
            capacity_max_kwh=Decimal("20"),
        ),
        NS(
            id="inactive-meter",
            device_type=DeviceType.METER,
            active=False,
            energy_source=None,
            production_max_kw=None,
            capacity_max_kwh=None,
        ),
    ]


def generate(devices=None, seed=42):
    return generate_readings(
        devices=devices or make_devices(),
        seed=seed,
        history_hours=24,
        interval_minutes=15,
        now=NOW,
    )


def test_interval_window_contains_96_intervals():
    timestamps = get_interval_window(24, 15, NOW)

    assert len(timestamps) == 96
    assert timestamps[0] == datetime(
        2026, 11, 25, 12, 0, tzinfo=timezone.utc
    )
    assert timestamps[-1] == datetime(
        2026, 11, 26, 11, 45, tzinfo=timezone.utc
    )

    assert all(
        (timestamps[i + 1] - timestamps[i]).total_seconds() == 900
        for i in range(len(timestamps) - 1)
    )


def test_interval_window_requires_divisible_history():
    with pytest.raises(ValueError, match="divisible"):
        get_interval_window(24, 17, NOW)


def test_interval_window_requires_timezone_aware_datetime():
    with pytest.raises(ValueError, match="timezone-aware"):
        get_interval_window(
            24,
            15,
            datetime(2026, 11, 26, 12, 0),
        )


def test_generates_readings_only_for_active_devices():
    readings = generate()

    assert len(readings) == 3 * 96
    assert {
        reading.device_id for reading in readings
    } == {"meter-1", "generator-1", "battery-1"}


def test_generation_is_deterministic():
    first = generate()
    second = generate()

    first_values = [
        (
            item.device_id,
            item.interval_start,
            item.produced_kwh,
            item.consumed_kwh,
            item.discharged_kwh,
            item.stored_energy_kwh,
        )
        for item in first
    ]

    second_values = [
        (
            item.device_id,
            item.interval_start,
            item.produced_kwh,
            item.consumed_kwh,
            item.discharged_kwh,
            item.stored_energy_kwh,
        )
        for item in second
    ]

    assert first_values == second_values


def test_different_seeds_generate_different_values():
    first = generate(seed=42)
    second = generate(seed=99)

    assert [
        item.consumed_kwh for item in first if item.device_id == "meter-1"
    ] != [
        item.consumed_kwh for item in second if item.device_id == "meter-1"
    ]


def test_meter_has_consumption_and_injection():
    readings = generate()

    meter_readings = [
        item for item in readings if item.device_id == "meter-1"
    ]

    assert all(item.consumed_kwh >= 0 for item in meter_readings)
    assert all(item.produced_kwh >= 0 for item in meter_readings)
    assert all(item.discharged_kwh == 0 for item in meter_readings)
    assert all(item.stored_energy_kwh is None for item in meter_readings)


def test_solar_generator_has_no_night_production():
    readings = generate()

    generator_readings = [
        item for item in readings if item.device_id == "generator-1"
    ]

    night_readings = [
        item for item in generator_readings
        if not 6 <= local_hour(item.interval_start) <= 20
    ]

    assert all(item.produced_kwh == 0 for item in night_readings)


def test_local_hour_uses_helsinki_summer_and_winter_offsets():
    winter_noon_utc = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    summer_noon_utc = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)

    assert local_hour(winter_noon_utc) == 14
    assert local_hour(summer_noon_utc) == 15


def test_generator_does_not_exceed_maximum_power():
    devices = make_devices()
    readings = generate(devices)

    generator_readings = [
        item for item in readings if item.device_id == "generator-1"
    ]

    maximum = Decimal("10") * Decimal("0.25")

    assert all(
        item.produced_kwh <= maximum
        for item in generator_readings
    )


def test_battery_values_respect_capacity():
    readings = generate()

    battery_readings = [
        item for item in readings if item.device_id == "battery-1"
    ]

    assert all(item.produced_kwh == 0 for item in battery_readings)
    assert all(
        item.stored_energy_kwh is not None
        and Decimal("0") <= item.stored_energy_kwh <= Decimal("20")
        for item in battery_readings
    )


def test_generated_dataset_passes_validation():
    devices = make_devices()
    readings = generate(devices)

    validate_readings_data(
        readings=readings,
        devices=devices,
        interval_minutes=15,
        expected_readings_per_device=96,
    )


def test_duplicate_reading_primary_key_fails():
    devices = make_devices()
    readings = generate(devices)

    readings.append(readings[0])

    with pytest.raises(ValueError, match="Duplicate reading primary key"):
        validate_readings_data(readings, devices, 15, 96)


def test_unknown_device_fails():
    devices = make_devices()
    readings = generate(devices)

    readings[0].device_id = "unknown-device"

    with pytest.raises(ValueError, match="unknown device"):
        validate_readings_data(readings, devices, 15, 96)


def test_negative_reading_fails():
    devices = make_devices()
    readings = generate(devices)

    readings[0].consumed_kwh = Decimal("-1")

    with pytest.raises(ValueError, match="invalid consumed_kwh"):
        validate_readings_data(readings, devices, 15, 96)


def test_battery_over_capacity_fails():
    devices = make_devices()
    readings = generate(devices)

    battery_reading = next(
        item for item in readings if item.device_id == "battery-1"
    )
    battery_reading.stored_energy_kwh = Decimal("21")

    with pytest.raises(ValueError, match="exceeds maximum capacity"):
        validate_readings_data(readings, devices, 15, 96)


def test_reset_readings_database_deletes_records():
    session = MagicMock()

    reset_readings_database(session)

    session.execute.assert_called_once()
    session.flush.assert_called_once()

    statement = session.execute.call_args.args[0]

    assert statement.table.name == "readings"


def test_seed_skips_when_readings_already_exist(monkeypatch):
    monkeypatch.setattr(
        readings_seed,
        "load_config",
        lambda _config_path: {
            "seed": 42,
            "readings": {"history_hours": 24, "interval_minutes": 15},
        },
    )
    monkeypatch.setattr(readings_seed, "init_readings_db", lambda: None)

    regional_context = MagicMock()
    regional_context.__enter__.return_value.scalars.return_value.all.return_value = (
        make_devices()
    )
    monkeypatch.setattr(
        readings_seed, "SessionLocal", lambda: regional_context
    )

    readings_context = MagicMock()
    readings_session = readings_context.__enter__.return_value
    readings_session.scalar.return_value = "existing-reading"
    monkeypatch.setattr(
        readings_seed, "ReadingsSessionLocal", lambda: readings_context
    )

    assert run_seed() == {"skipped": True}
