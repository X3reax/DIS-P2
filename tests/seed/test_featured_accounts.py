from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal

from scripts.seed.common import load_config
from scripts.seed.regional import (
    seed_featured_participants,
    seed_installations,
    seed_participants,
)
from scripts.seed.readings import generate_readings
from scripts.seed.validators import validate_regional_data
from lumigrid.models import DeviceType, EnergySource
from lumigrid.simulator.profiles import local_hour
from lumigrid.trading.position_calculator import (
    DeviceInfo,
    DeviceReadingData,
    calculate_participant_position,
)


class MemorySession:
    def scalars(self, _statement):
        return []

    def get(self, _model, _entity_id):
        return None

    def add(self, _entity):
        pass

    def add_all(self, _entities):
        pass


def test_featured_participants_preserve_generated_seed_and_resources():
    config = load_config()
    regional_config = dict(config["regional"])
    regional_config["all_regions"] = list(regional_config["regions"])
    session = MemorySession()

    generated, generated_wallets, numbers = seed_participants(
        session,
        regional_config,
        config["seed"],
    )
    installations, devices = seed_installations(
        session,
        generated,
        numbers,
        regional_config,
        config["seed"],
    )
    featured = seed_featured_participants(
        session,
        regional_config["featured_participants"],
        regional_config["regions"],
    )
    participants, feature_installations, feature_devices, feature_wallets = featured

    all_participants = generated + participants
    all_installations = installations + feature_installations
    all_devices = devices + feature_devices
    all_wallets = generated_wallets + feature_wallets

    assert len(generated) == 30
    assert len(all_participants) == 35
    assert Counter(participant.region_id for participant in all_participants) == {
        "SOUTH_EAST_FINLAND": 11,
        "SOUTH_WEST_FINLAND": 12,
        "NORTH_FINLAND": 12,
    }
    assert len(all_installations) == 35
    assert len(all_devices) == 111

    expected_resources = {
        "Olavi Mäkinen": {
            DeviceType.BATTERY: (None, "10.0", None),
        },
        "Matteo Vellei": {
            DeviceType.GENERATOR: (EnergySource.SOLAR_PANEL, "5.0", "0.15"),
            DeviceType.BATTERY: (None, "10.0", None),
        },
        "Andrea Laisa": {
            DeviceType.GENERATOR: (EnergySource.WIND_TURBINE, "5.0", "0.15"),
            DeviceType.BATTERY: (None, "10.0", None),
        },
        "Antonio Oliva": {
            DeviceType.GENERATOR: (EnergySource.SOLAR_PANEL, "5.0", "0.15"),
            DeviceType.BATTERY: (None, "10.0", None),
        },
        "Simon Ihrig": {},
    }
    expected_regions = {
        "Olavi Mäkinen": "NORTH_FINLAND",
        "Matteo Vellei": "SOUTH_WEST_FINLAND",
        "Andrea Laisa": "NORTH_FINLAND",
        "Antonio Oliva": "SOUTH_EAST_FINLAND",
        "Simon Ihrig": "SOUTH_WEST_FINLAND",
    }

    for participant in participants:
        assert participant.region_id == expected_regions[participant.name]
        participant_installations = [
            installation
            for installation in feature_installations
            if installation.participant_id == participant.id
        ]
        assert len(participant_installations) == 1
        installation = participant_installations[0]
        participant_devices = [
            device
            for device in feature_devices
            if device.installation_id == installation.id
        ]
        meters = [
            device
            for device in participant_devices
            if device.device_type == DeviceType.METER
        ]
        assert len(meters) == 1

        resources = {
            device.device_type: device
            for device in participant_devices
            if device.device_type != DeviceType.METER
        }
        expected = expected_resources[participant.name]
        assert set(resources) == set(expected)
        expected_capacity = Decimal("10.0000") if DeviceType.BATTERY in expected else None
        expected_production = Decimal("5.0000") if DeviceType.GENERATOR in expected else None
        assert installation.capacity_max_kwh == expected_capacity
        assert installation.production_max_kw == expected_production
        for device_type, (source, rated_value, price) in expected.items():
            device = resources[device_type]
            assert device.energy_source == source
            assert str(device.production_max_kw or device.capacity_max_kwh) == rated_value
            assert (
                str(device.selling_price_eur_kwh)
                if device.selling_price_eur_kwh is not None
                else None
            ) == price

    validate_regional_data(
        participants=all_participants,
        installations=all_installations,
        devices=all_devices,
        wallets=all_wallets,
        expected_regions=regional_config["regions"],
        participants_per_region={
            "SOUTH_EAST_FINLAND": 11,
            "SOUTH_WEST_FINLAND": 12,
            "NORTH_FINLAND": 12,
        },
    )


def test_generated_seed_resources_follow_residential_constraints():
    config = load_config()
    regional_config = config["regional"]
    session = MemorySession()
    participants, _, numbers = seed_participants(
        session,
        regional_config,
        config["seed"],
    )
    installations, devices = seed_installations(
        session,
        participants,
        numbers,
        regional_config,
        config["seed"],
    )

    installations_by_participant = {
        installation.participant_id: installation for installation in installations
    }
    devices_by_installation = defaultdict(list)
    for device in devices:
        devices_by_installation[device.installation_id].append(device)

    sources_by_region = defaultdict(Counter)
    for participant in participants:
        installation = installations_by_participant[participant.id]
        participant_devices = devices_by_installation[installation.id]
        generators = [
            device
            for device in participant_devices
            if device.device_type == DeviceType.GENERATOR
        ]
        batteries = [
            device
            for device in participant_devices
            if device.device_type == DeviceType.BATTERY
        ]

        assert not batteries or generators
        for generator in generators:
            assert generator.energy_source in {
                EnergySource.SOLAR_PANEL,
                EnergySource.WIND_TURBINE,
            }
            assert Decimal("3") <= generator.production_max_kw <= Decimal("10")
            assert Decimal("0.05") <= generator.selling_price_eur_kwh <= Decimal("0.25")
            sources_by_region[participant.region_id][generator.energy_source] += 1

        for battery in batteries:
            assert Decimal("5") <= battery.capacity_max_kwh <= Decimal("15")

    assert (
        sources_by_region["NORTH_FINLAND"][EnergySource.WIND_TURBINE]
        > sources_by_region["NORTH_FINLAND"][EnergySource.SOLAR_PANEL]
    )
    for region in ("SOUTH_WEST_FINLAND", "SOUTH_EAST_FINLAND"):
        assert sources_by_region[region][EnergySource.SOLAR_PANEL] > sources_by_region[region][
            EnergySource.WIND_TURBINE
        ]


def test_featured_seeded_readings_respect_limits_and_positions():
    config = load_config()
    regional_config = config["regional"]
    participants, installations, devices, _ = seed_featured_participants(
        MemorySession(),
        regional_config["featured_participants"],
        regional_config["regions"],
    )
    readings = generate_readings(
        devices=devices,
        seed=config["seed"],
        history_hours=168,
        interval_minutes=15,
        now=datetime(2026, 12, 16, 19, 45, tzinfo=timezone.utc),
    )

    readings_by_device = defaultdict(list)
    readings_by_interval = defaultdict(dict)
    for reading in readings:
        readings_by_device[reading.device_id].append(reading)
        readings_by_interval[reading.interval_start][reading.device_id] = DeviceReadingData(
            device_id=reading.device_id,
            interval_start=reading.interval_start,
            produced_kwh=reading.produced_kwh,
            consumed_kwh=reading.consumed_kwh,
            discharged_kwh=reading.discharged_kwh,
            stored_energy_kwh=reading.stored_energy_kwh,
        )

    intervals = sorted(readings_by_interval)
    assert len(intervals) == 672

    for device in devices:
        device_readings = readings_by_device[device.id]
        assert len(device_readings) == 672

        if device.device_type == DeviceType.GENERATOR:
            interval_limit = device.production_max_kw * Decimal("0.25")
            assert all(
                Decimal("0") <= reading.produced_kwh <= interval_limit
                for reading in device_readings
            )
            if device.energy_source == EnergySource.SOLAR_PANEL:
                assert all(
                    reading.produced_kwh == 0
                    for reading in device_readings
                    if not 6 <= local_hour(reading.interval_start) <= 20
                )
        elif device.device_type == DeviceType.BATTERY:
            assert all(
                reading.stored_energy_kwh is not None
                and Decimal("0") <= reading.stored_energy_kwh <= Decimal("10")
                for reading in device_readings
            )

    installations_by_participant = {
        installation.participant_id: installation for installation in installations
    }
    devices_by_installation = defaultdict(list)
    for device in devices:
        devices_by_installation[device.installation_id].append(device)

    for participant in participants:
        participant_devices = devices_by_installation[
            installations_by_participant[participant.id].id
        ]
        meters = [
            device
            for device in participant_devices
            if device.device_type == DeviceType.METER
        ]
        generators = [
            device
            for device in participant_devices
            if device.device_type == DeviceType.GENERATOR
        ]
        surplus_intervals = 0
        deficit_intervals = 0
        position_devices = [
            DeviceInfo(
                id=device.id,
                device_type=device.device_type,
                name=device.name,
                active=device.active,
                selling_price_eur_kwh=device.selling_price_eur_kwh,
                production_max_kw=device.production_max_kw,
                capacity_max_kwh=device.capacity_max_kwh,
            )
            for device in participant_devices
        ]

        for interval_start in intervals:
            position = calculate_participant_position(
                participant_id=participant.id,
                region_id=participant.region_id,
                interval_start=interval_start,
                buy_enabled=participant.buy_enabled,
                sell_enabled=participant.sell_enabled,
                devices=position_devices,
                readings_by_device=readings_by_interval[interval_start],
            )
            surplus_intervals += int(position.net_kwh > 0)
            deficit_intervals += int(position.net_kwh < 0)

        if generators:
            assert surplus_intervals > 0
        if participant.name == "Simon Ihrig":
            meter_readings = readings_by_device[meters[0].id]
            assert all(reading.consumed_kwh > 0 for reading in meter_readings)
            assert all(
                reading.produced_kwh == 0 and reading.discharged_kwh == 0
                for reading in meter_readings
            )
            assert deficit_intervals == 672
