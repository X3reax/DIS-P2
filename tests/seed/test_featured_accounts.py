from collections import Counter

from scripts.seed.common import load_config
from scripts.seed.regional import (
    seed_featured_participants,
    seed_installations,
    seed_participants,
)
from scripts.seed.validators import validate_regional_data
from lumigrid.models import DeviceType, EnergySource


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
    assert len(all_participants) == 34
    assert Counter(participant.region_id for participant in all_participants) == {
        "SOUTH_EAST_FINLAND": 10,
        "SOUTH_WEST_FINLAND": 14,
        "NORTH_FINLAND": 10,
    }
    assert len(all_installations) == 34
    assert len(all_devices) == 109

    expected_resources = {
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

    for participant in participants:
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
            "SOUTH_EAST_FINLAND": 10,
            "SOUTH_WEST_FINLAND": 14,
            "NORTH_FINLAND": 10,
        },
    )
