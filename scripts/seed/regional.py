
"""Seed the Regional Market database."""

import argparse
import logging
from decimal import Decimal
from random import Random

from sqlalchemy import delete, select

from lumigrid.database import SessionLocal
from lumigrid.models import (
    MarketParticipant,
    Installation,
    Device,
    Wallet,
    DeviceType,
    EnergySource,
    RegionId,
    WalletLedger,
    WalletMonthlyReset,
    Trade,
    Order,
    IntervalRun
)

from scripts.seed.validators import validate_regional_data
from scripts.seed.common import load_config, make_id
from scripts.seed.identity import (
    build_population,
    device_id,
    device_serial,
    installation_id,
    participant_rng,
)
from scripts.seed.generators import (
    random_integer,
    random_decimal,
    random_energy_source,
    random_resource_type,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def _get_range(config: dict) -> tuple[int, int]:
    """Extract and validate a min/max range."""
    minimum = config["min"]
    maximum = config["max"]

    if minimum < 0 or minimum > maximum:
        raise ValueError(f"Invalid range: min={minimum}, max={maximum}")

    return minimum, maximum


def seed_participants(session, config: dict, seed: int) -> tuple[list, list, list]:
    """Create the market participants (and wallets) of the selected regions.

    Identity comes from scripts.seed.identity and never depends on the region
    or on which regions are seeded in this run.
    """
    regions = [RegionId(region).value for region in config["regions"]]

    if not regions or config["participants_per_region"] < 0:
        raise ValueError("Invalid regions or participants_per_region.")

    population = build_population(config, seed)
    selected = [person for person in population if person.region in regions]

    existing_emails = {
        email.casefold()
        for email in session.scalars(
            select(MarketParticipant.email).where(MarketParticipant.email.is_not(None))
        )
    }

    participants, wallets, numbers = [], [], []

    for person in selected:
        if session.get(MarketParticipant, person.id):
            raise ValueError(
                f"Participant {person.id} already exists. "
                "The seed may already have been executed."
            )
        if person.email.casefold() in existing_emails:
            raise ValueError(f"E-mail {person.email} already exists in this database.")

        participant = MarketParticipant(
            id=person.id,
            name=person.name,
            email=person.email,
            region_id=person.region,
            buy_enabled=True,
            sell_enabled=True,
        )
        wallet = Wallet(
            participant_id=person.id,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        )

        session.add_all([participant, wallet])
        participants.append(participant)
        wallets.append(wallet)
        numbers.append(person.number)

    logger.info("Prepared %d market participants.", len(participants))
    return participants, wallets, numbers


def seed_installations(session, participants: list, numbers: list, config: dict, seed: int):
    # Number of installation components (generators + batteries).
    # One installation has one mandatory meter upon creation, so ignored. 
    resource_min, resource_max = _get_range(
        config["resources_per_installation"]
    )

    installations = []
    devices = []

    for participant, number in zip(participants, numbers):
        rng = participant_rng(seed, number)
        slot = 0

        # Exactly one installation per participant
        inst_id = installation_id(number)

        installation = Installation(
            id=inst_id,
            participant_id=participant.id,
            name=f"{participant.name} - Installation",
        )

        session.add(installation)
        installations.append(installation)

        # Every installation has exactly one mandatory meter
        meter = Device(
            id=device_id(number, slot),
            installation_id=inst_id,
            device_type=DeviceType.METER,
            energy_source=None,
            name="Smart Meter",
            device_model="LumiGrid Smart Meter",
            serial_number=device_serial(number, slot),
            active=True,
        )
        session.add(meter)
        devices.append(meter)
        slot += 1

        # Generate 0 to 4 optional resources
        resource_count = random_integer(
            rng, resource_min, resource_max
        )
        resource_types = (
            ["GENERATOR"]
            + [random_resource_type(rng) for _ in range(resource_count - 1)]
            if resource_count
            else []
        )

        total_capacity = Decimal("0")
        total_production = Decimal("0")

        generator_count = 0
        battery_count = 0

        for resource_type in resource_types:
            new_device_id = device_id(number, slot)

            if resource_type == "GENERATOR":
                generator_count += 1

                energy_source = EnergySource(
                    random_energy_source(
                        Random(f"lumigrid-energy-source:{seed}:{number}:{slot}"),
                        participant.region_id,
                    )
                )
                production = random_decimal(rng, 3, 10)
                capacity = None
                price = random_decimal(rng, 0.05, 0.25)

                # Keep the total production of the installation consistent
                total_production += production
                device_name = f"Generator {generator_count}"

            else:
                battery_count += 1

                energy_source = None
                production = None
                capacity = random_decimal(rng, 5, 15)
                price = None

                # Keep the total capacity of the installation consistent
                total_capacity += capacity
                device_name = f"Battery {battery_count}"

            device = Device(
                id=new_device_id,
                installation_id=inst_id,
                device_type=DeviceType[resource_type],
                energy_source=energy_source,
                name=device_name,
                device_model=f"LumiGrid {resource_type.title()}",
                serial_number=device_serial(number, slot),
                active=True,
                selling_price_eur_kwh=price,
                production_max_kw=production,
                capacity_max_kwh=capacity,
            )
            session.add(device)
            devices.append(device)
            slot += 1


        installation.capacity_max_kwh = (
            total_capacity if total_capacity > 0 else None
        )
        installation.production_max_kw = (
            total_production if total_production > 0 else None
        )

    logger.info("Prepared %d installations and %d devices.", len(installations), len(devices))
    return installations, devices


def seed_featured_participants(
    session,
    participant_specs: list[dict],
    regions: list[str],
) -> tuple[list[MarketParticipant], list[Installation], list[Device], list[Wallet]]:
    participants = []
    installations = []
    devices = []
    wallets = []

    for number, spec in enumerate(participant_specs, start=1):
        if spec["region_id"] not in regions:
            continue

        participant_id = make_id("FEATURED_USER", number)
        installation_id = make_id("FEATURED_INSTALLATION", number)
        participant = MarketParticipant(
            id=participant_id,
            name=spec["name"],
            email=spec["email"],
            region_id=spec["region_id"],
            buy_enabled=True,
            sell_enabled=True,
        )
        wallet = Wallet(
            participant_id=participant_id,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        )
        installation = Installation(
            id=installation_id,
            participant_id=participant_id,
            name=f"{spec['name']} - Installation",
        )

        participant_devices = [
            Device(
                id=make_id("FEATURED_DEVICE", number * 100),
                installation_id=installation_id,
                device_type=DeviceType.METER,
                name="Smart Meter",
                device_model="LumiGrid Smart Meter",
                serial_number=f"LG-FP{number:06d}-D00",
                active=True,
            )
        ]

        for slot, resource in enumerate(spec.get("resources", []), start=1):
            device_type = DeviceType[resource["device_type"]]
            device = Device(
                id=make_id("FEATURED_DEVICE", number * 100 + slot),
                installation_id=installation_id,
                device_type=device_type,
                energy_source=(
                    EnergySource[resource["energy_source"]]
                    if resource.get("energy_source")
                    else None
                ),
                name=resource["name"],
                device_model=f"LumiGrid {device_type.name.title()}",
                serial_number=f"LG-FP{number:06d}-D{slot:02d}",
                active=True,
                selling_price_eur_kwh=(
                    Decimal(str(resource["selling_price_eur_kwh"]))
                    if resource.get("selling_price_eur_kwh") is not None
                    else None
                ),
                production_max_kw=(
                    Decimal(str(resource["production_max_kw"]))
                    if resource.get("production_max_kw") is not None
                    else None
                ),
                capacity_max_kwh=(
                    Decimal(str(resource["capacity_max_kwh"]))
                    if resource.get("capacity_max_kwh") is not None
                    else None
                ),
            )
            participant_devices.append(device)

        installation.capacity_max_kwh = sum(
            (
                device.capacity_max_kwh or Decimal("0.0000")
                for device in participant_devices
                if device.device_type == DeviceType.BATTERY
            ),
            Decimal("0.0000"),
        ) or None
        installation.production_max_kw = sum(
            (
                device.production_max_kw or Decimal("0.0000")
                for device in participant_devices
                if device.device_type == DeviceType.GENERATOR
            ),
            Decimal("0.0000"),
        ) or None

        session.add_all([participant, wallet, installation, *participant_devices])
        participants.append(participant)
        wallets.append(wallet)
        installations.append(installation)
        devices.extend(participant_devices)

    logger.info(
        "Prepared %d featured participants, %d installations, and %d devices.",
        len(participants),
        len(installations),
        len(devices),
    )
    return participants, installations, devices, wallets


def regional_already_seeded(session) -> bool:
    return session.scalar(select(MarketParticipant.id).limit(1)) is not None


def reset_regional_database(session) -> None:
    """Delete Regional data in foreign-key-safe order."""
    session.execute(delete(WalletLedger))
    session.execute(delete(Trade))
    session.execute(delete(Order))
    session.execute(delete(IntervalRun))
    session.execute(delete(Device))
    session.execute(delete(Installation))
    session.execute(delete(WalletMonthlyReset))
    session.execute(delete(Wallet))
    session.execute(delete(MarketParticipant))
    session.flush()


def run_seed(config_path=None, dry_run: bool = False, reset: bool = False, region: str | None = None,):
    """Execute the Regional seed in a single transaction."""

    config = load_config(config_path)
    seed = config["seed"]
    regional_config = dict(config["regional"])
    all_regions = [RegionId(value).value for value in regional_config["regions"]]

    # Identity is generated for ALL regions; the run only selects a slice.
    regional_config["all_regions"] = all_regions

    if region is not None:
        selected_region = RegionId(region).value

        if selected_region not in all_regions:
            raise ValueError(f"Unknown region: {selected_region}")

        regional_config["regions"] = [selected_region]

    with SessionLocal() as session:
        try:
            if reset:
                reset_regional_database(session)
            
            elif regional_already_seeded(session):
                logger.info("Regional database already seeded; skipping (use --reset to recreate).")
                return {"skipped": True}

            participants, wallets, numbers = seed_participants(session, regional_config, seed)
            installations, devices = seed_installations(session, participants, numbers, regional_config, seed)
            featured_specs = regional_config.get("featured_participants", [])
            featured = seed_featured_participants(
                session,
                featured_specs,
                regional_config["regions"],
            )
            featured_participants, featured_installations, featured_devices, featured_wallets = featured
            participants.extend(featured_participants)
            installations.extend(featured_installations)
            devices.extend(featured_devices)
            wallets.extend(featured_wallets)

            expected_participants_per_region = {
                region: regional_config["participants_per_region"]
                + sum(spec["region_id"] == region for spec in featured_specs)
                for region in regional_config["regions"]
            }

            validate_regional_data(
                participants=participants,
                installations=installations,
                devices=devices,
                wallets=wallets,
                expected_regions=regional_config["regions"],
                participants_per_region=expected_participants_per_region,
            )

            session.flush()

            summary = {
                "participants": len(participants),
                "wallets": len(wallets),
                "installations": len(installations),
                "devices": len(devices),
            }

            if dry_run:
                session.rollback()
                logger.info("Regional dry-run completed. No data committed.")
            else:
                session.commit()
                logger.info("Regional seed committed successfully.")

            logger.info("Regional seed summary: %s", summary)
            return summary

        except Exception:
            session.rollback()
            logger.exception("Regional seed failed. Transaction rolled back.")
            raise


def main():
    parser = argparse.ArgumentParser(description="Seed the LumiGrid Regional database.")

    parser.add_argument(
        "--config",
        help="Path to a custom seed configuration JSON file."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Execute the seed without committing database changes."
    )
    parser.add_argument(
        "--reset", action="store_true",
        help="Delete existing Regional data before seeding.",
    )
    parser.add_argument(
        "--region", choices=[region.value for region in RegionId],
        help="Seed only the specified region.",
    )

    args = parser.parse_args()
    run_seed(config_path=args.config, dry_run=args.dry_run, reset=args.reset, region=args.region)


if __name__ == "__main__":
    main()
