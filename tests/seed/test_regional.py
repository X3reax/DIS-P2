
from decimal import Decimal
from uuid import uuid4

import pytest

from lumigrid.models import (
    Device,
    DeviceType,
    EnergySource,
    Installation,
    MarketParticipant,
    Wallet,
)

from scripts.seed.validators import validate_regional_data


def make_valid_dataset():
    participant_id = uuid4()
    installation_id = uuid4()

    participant = MarketParticipant(
        id=participant_id,
        name="Anna Korhonen",
        email="anna.korhonen@example.com",
        region_id="SOUTH_WEST_FINLAND",
        buy_enabled=True,
        sell_enabled=True,
    )

    installation = Installation(
        id=installation_id,
        participant_id=participant_id,
        name="Anna Korhonen - Installation",
        capacity_max_kwh=Decimal("10"),
        production_max_kw=Decimal("5"),
    )

    meter = Device(
        id=uuid4(),
        installation_id=installation_id,
        device_type=DeviceType.METER,
        energy_source=None,
        name="Smart Meter",
        serial_number="LG-000001",
    )

    generator = Device(
        id=uuid4(),
        installation_id=installation_id,
        device_type=DeviceType.GENERATOR,
        energy_source=EnergySource.SOLAR_PANEL,
        name="Generator 1",
        serial_number="LG-000002",
        selling_price_eur_kwh=Decimal("0.10"),
        production_max_kw=Decimal("5"),
    )

    battery = Device(
        id=uuid4(),
        installation_id=installation_id,
        device_type=DeviceType.BATTERY,
        energy_source=None,
        name="Battery 1",
        serial_number="LG-000003",
        capacity_max_kwh=Decimal("10"),
    )

    wallet = Wallet(
        participant_id=participant_id,
        balance_eur=Decimal("0"),
        sold_net_eur=Decimal("0"),
        paid_net_eur=Decimal("0"),
    )

    return [participant], [installation], [meter, generator, battery], [wallet]


def validate(dataset):
    participants, installations, devices, wallets = dataset

    validate_regional_data(
        participants=participants,
        installations=installations,
        devices=devices,
        wallets=wallets,
        expected_regions=["SOUTH_WEST_FINLAND"],
        participants_per_region=1,
    )


def test_valid_dataset_passes():
    validate(make_valid_dataset())


def test_installation_without_meter_fails():
    dataset = make_valid_dataset()
    dataset[2].pop(0)

    with pytest.raises(ValueError, match="expected exactly one meter"):
        validate(dataset)


def test_multiple_meters_fail():
    dataset = make_valid_dataset()
    meter = dataset[2][0]

    dataset[2].append(
        Device(
            id=uuid4(),
            installation_id=meter.installation_id,
            device_type=DeviceType.METER,
            name="Second Meter",
            serial_number="LG-000004",
        )
    )

    with pytest.raises(ValueError, match="expected exactly one meter"):
        validate(dataset)


def test_participant_without_installation_fails():
    dataset = make_valid_dataset()
    dataset[1].clear()

    with pytest.raises(ValueError, match="exactly one installation"):
        validate(dataset)


def test_multiple_installations_per_participant_fail():
    dataset = make_valid_dataset()
    original = dataset[1][0]

    dataset[1].append(
        Installation(
            id=uuid4(),
            participant_id=original.participant_id,
            name="Second Installation",
        )
    )

    with pytest.raises(ValueError, match="exactly one installation"):
        validate(dataset)


def test_missing_wallet_fails():
    dataset = make_valid_dataset()
    dataset[3].clear()

    with pytest.raises(ValueError, match="Wallets do not match"):
        validate(dataset)


def test_duplicate_wallets_fail():
    dataset = make_valid_dataset()
    dataset[3].append(
        Wallet(participant_id=dataset[0][0].id)
    )

    with pytest.raises(ValueError, match="Multiple wallets"):
        validate(dataset)


def test_duplicate_emails_fail():
    dataset = make_valid_dataset()
    dataset[0].append(
        MarketParticipant(
            id=uuid4(),
            name="Another Participant",
            email=dataset[0][0].email,
            region_id="SOUTH_WEST_FINLAND",
        )
    )

    with pytest.raises(ValueError, match="Duplicate participant emails"):
        validate(dataset)


def test_invalid_email_fails():
    dataset = make_valid_dataset()
    dataset[0][0].email = "invalid-email"

    with pytest.raises(ValueError, match="invalid email"):
        validate(dataset)


def test_unexpected_region_fails():
    dataset = make_valid_dataset()
    dataset[0][0].region_id = "UNKNOWN_REGION"

    with pytest.raises(ValueError, match="Unexpected regions"):
        validate(dataset)


def test_duplicate_participant_ids_fail():
    dataset = make_valid_dataset()
    dataset[0].append(
        MarketParticipant(
            id=dataset[0][0].id,
            name="Duplicate",
            email="duplicate@example.com",
            region_id="SOUTH_WEST_FINLAND",
        )
    )

    with pytest.raises(ValueError, match="duplicate participant IDs"):
        validate(dataset)


@pytest.mark.parametrize(
    "mutation, expected_error",
    [
        (lambda d: setattr(d[2][1], "energy_source", None),
         "invalid energy source"),
        (lambda d: setattr(d[2][1], "production_max_kw", None),
         "invalid production capacity"),
        (lambda d: setattr(d[2][1], "capacity_max_kwh", Decimal("2")),
         "cannot have battery capacity"),
        (lambda d: setattr(d[2][1], "selling_price_eur_kwh", None),
         "invalid selling price"),
        (lambda d: setattr(d[2][2], "capacity_max_kwh", None),
         "invalid capacity"),
        (lambda d: setattr(d[2][2], "energy_source", EnergySource.OTHER),
         "cannot have an energy source"),
        (lambda d: setattr(d[2][2], "production_max_kw", Decimal("2")),
         "cannot have production capacity"),
        (lambda d: setattr(d[2][2], "selling_price_eur_kwh", Decimal("0.1")),
         "cannot have a selling price"),
    ],
)
def test_incompatible_device_fields_fail(mutation, expected_error):
    dataset = make_valid_dataset()
    mutation(dataset)

    with pytest.raises(ValueError, match=expected_error):
        validate(dataset)


def test_meter_with_energy_source_fails():
    dataset = make_valid_dataset()
    dataset[2][0].energy_source = EnergySource.SOLAR_PANEL

    with pytest.raises(ValueError, match="Meter cannot have"):
        validate(dataset)


def test_inconsistent_installation_capacity_fails():
    dataset = make_valid_dataset()
    dataset[1][0].capacity_max_kwh = Decimal("99")

    with pytest.raises(ValueError, match="inconsistent battery capacity"):
        validate(dataset)


def test_inconsistent_installation_production_fails():
    dataset = make_valid_dataset()
    dataset[1][0].production_max_kw = Decimal("99")

    with pytest.raises(ValueError, match="inconsistent production capacity"):
        validate(dataset)


def test_negative_device_value_fails():
    dataset = make_valid_dataset()
    dataset[2][1].production_max_kw = Decimal("-5")

    with pytest.raises(ValueError, match="negative production_max_kw"):
        validate(dataset)


def test_negative_installation_value_fails():
    dataset = make_valid_dataset()
    dataset[1][0].capacity_max_kwh = Decimal("-10")

    with pytest.raises(ValueError, match="negative capacity_max_kwh"):
        validate(dataset)


def test_negative_wallet_value_fails():
    dataset = make_valid_dataset()
    dataset[3][0].balance_eur = Decimal("-10")

    with pytest.raises(ValueError, match="negative balance_eur"):
        validate(dataset)


def test_duplicate_device_ids_fail():
    dataset = make_valid_dataset()
    dataset[2][1].id = dataset[2][0].id

    with pytest.raises(ValueError, match="duplicate device IDs"):
        validate(dataset)


def test_duplicate_serial_numbers_fail():
    dataset = make_valid_dataset()
    dataset[2][1].serial_number = dataset[2][0].serial_number

    with pytest.raises(ValueError, match="Duplicate device serial"):
        validate(dataset)


def test_device_with_unknown_installation_fails():
    dataset = make_valid_dataset()
    dataset[2][0].installation_id = uuid4()

    with pytest.raises(ValueError, match="unknown installation"):
        validate(dataset)


def test_installation_with_unknown_participant_fails():
    dataset = make_valid_dataset()
    dataset[1][0].participant_id = uuid4()

    with pytest.raises(ValueError, match="unknown participant"):
        validate(dataset)
