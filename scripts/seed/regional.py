
"""Seed the Regional Market database."""

import argparse
import logging
from decimal import Decimal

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
from scripts.seed.common import load_config, make_rng, make_id
from scripts.seed.generators import (
    random_name,
    random_email,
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


def seed_participants(session, config: dict, rng) -> list:
    """Create market participants and their wallets."""

    regions = [RegionId(region).value for region in config["regions"]]
    participants_per_region = config["participants_per_region"]

    if not regions or participants_per_region < 0:
        raise ValueError("Invalid regions or participants_per_region.")

    existing_emails = {
        email.casefold()
        for email in session.scalars(
            select(MarketParticipant.email).where(
                MarketParticipant.email.is_not(None)
            )
        )
    }

    participants = []
    wallets = []
    user_number = 1

    for region in regions:
        for _ in range(participants_per_region):
            # ID format = USER-00000001, USER-00000002, ...
            participant_id = make_id("USER", user_number)

            if session.get(MarketParticipant, participant_id):
                raise ValueError(
                    f"Participant {participant_id} already exists. "
                    "The seed may already have been executed."
                )

            name = random_name(rng)

            email_number = 0
            email = random_email(name, email_number)

            # Check for a similar email in the database, to avoid duplicating them
            while email.casefold() in existing_emails:
                # email format = {name}.{surname}[{number} (optional)]@example.com
                email_number += 1
                email = random_email(name, email_number)

            existing_emails.add(email.casefold())

            participant = MarketParticipant(
                id=participant_id,
                name=name,
                email=email,
                region_id=region,
                buy_enabled=True,
                sell_enabled=True,
            )

            wallet = Wallet(
                participant_id=participant_id,
                balance_eur=Decimal("0.000000"),
                sold_net_eur=Decimal("0.000000"),
                paid_net_eur=Decimal("0.000000"),
            )

            session.add_all([participant, wallet])
            participants.append(participant)
            wallets.append(wallet)

            user_number += 1

    logger.info("Prepared %d market participants.", len(participants))
    return participants, wallets



def seed_installations(session, participants: list, config: dict, rng):
    # Number of installation components (generators + batteries).
    # One installation has one mandatory meter upon creation, so ignored. 
    resource_min, resource_max = _get_range(
        config["resources_per_installation"]
    )

    installation_number = 1
    device_number = 1

    installations = []
    devices = []

    for participant in participants:
        # Exactly one installation per participant
        installation_id = make_id("INSTALLATION", installation_number)

        installation = Installation(
            id=installation_id,
            participant_id=participant.id,
            name=f"{participant.name} - Installation",
        )

        session.add(installation)
        installations.append(installation)

        # Every installation has exactly one mandatory meter
        meter = Device(
            id=make_id("DEVICE", device_number),
            installation_id=installation_id,
            device_type=DeviceType.METER,
            energy_source=None,
            name="Smart Meter",
            device_model="LumiGrid Smart Meter",
            serial_number=f"LG-DEVICE-{device_number:06d}",
            active=True,
        )
        session.add(meter)
        devices.append(meter)
        device_number += 1

        # Generate 0 to 4 optional resources
        resource_count = random_integer(
            rng, resource_min, resource_max
        )

        total_capacity = Decimal("0")
        total_production = Decimal("0")

        generator_count = 0
        battery_count = 0

        for _ in range(resource_count):
            resource_type = random_resource_type(rng)
            device_id = make_id("DEVICE", device_number)

            if resource_type == "GENERATOR":
                generator_count += 1

                energy_source = EnergySource(
                    random_energy_source(rng)
                )
                production = random_decimal(rng, 1, 10)
                capacity = None
                price = random_decimal(rng, 0.05, 0.25)

                # Keep the total production of the installation consistent
                total_production += production
                device_name = f"Generator {generator_count}"

            else:
                battery_count += 1

                energy_source = None
                production = None
                capacity = random_decimal(rng, 5, 30)
                price = None

                # Keep the total capacity of the installation consistent
                total_capacity += capacity
                device_name = f"Battery {battery_count}"

            device = Device(
                id=device_id,
                installation_id=installation_id,
                device_type=DeviceType[resource_type],
                energy_source=energy_source,
                name=device_name,
                device_model=f"LumiGrid {resource_type.title()}",
                serial_number=f"LG-DEVICE-{device_number:06d}",
                active=True,
                selling_price_eur_kwh=price,
                production_max_kw=production,
                capacity_max_kwh=capacity,
            )
            session.add(device)
            devices.append(device)
            device_number += 1


        installation.capacity_max_kwh = (
            total_capacity if total_capacity > 0 else None
        )
        installation.production_max_kw = (
            total_production if total_production > 0 else None
        )

        installation_number += 1

    logger.info("Prepared %d installations and %d devices.", installation_number - 1, device_number - 1)
    return installations, devices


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


def run_seed(config_path=None, dry_run: bool = False, reset: bool = False):
    """Execute the Regional seed in a single transaction."""

    config = load_config(config_path)
    rng = make_rng(config["seed"])
    regional_config = config["regional"]

    with SessionLocal() as session:
        try:
            if reset:
                logger.warning("Resetting Regional database.")
                reset_regional_database(session)

            participants, wallets = seed_participants(session, config["regional"], rng)
            installations, devices = seed_installations(session, participants, config["regional"], rng)

            validate_regional_data(
                participants=participants,
                installations=installations,
                devices=devices,
                wallets=wallets,
                expected_regions=regional_config["regions"],
                participants_per_region=regional_config[
                    "participants_per_region"
                ],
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

    args = parser.parse_args()
    run_seed(config_path=args.config, dry_run=args.dry_run, reset=args.reset)


if __name__ == "__main__":
    main()
