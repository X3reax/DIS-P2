
"""Seed the TimescaleDB Readings database."""

import argparse
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, select

from backend.lumigrid.database import (
    SessionLocal,
    ReadingsSessionLocal,
    init_readings_db,
)
from backend.lumigrid.models import Device, Reading
from backend.lumigrid.simulator.profiles import device_reading

from scripts.seed.common import load_config
from scripts.seed.validators import validate_readings_data

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

ZERO = Decimal("0.0000")
QUANTUM = Decimal("0.0001")
BATTERY_EFFICIENCY = Decimal("0.95")


def quantize(value: Decimal) -> Decimal:
    return value.quantize(QUANTUM)


def get_interval_window(
    history_hours: int,
    interval_minutes: int,
    now: datetime | None = None,
) -> list[datetime]:
    """Return timestamps for completed historical intervals."""

    if history_hours <= 0 or interval_minutes <= 0:
        raise ValueError("History and interval must be positive.")

    total_minutes = history_hours * 60

    if total_minutes % interval_minutes != 0:
        raise ValueError(
            "History duration must be divisible by interval duration."
        )

    current = now or datetime.now(timezone.utc)

    if current.tzinfo is None:
        raise ValueError("Reference datetime must be timezone-aware.")

    current = current.astimezone(timezone.utc)

    rounded_minute = (
        current.minute - current.minute % interval_minutes
    )

    end = current.replace(
        minute=rounded_minute,
        second=0,
        microsecond=0,
    )

    # Exclude the current incomplete interval.
    end -= timedelta(minutes=interval_minutes)

    count = total_minutes // interval_minutes
    start = end - timedelta(minutes=total_minutes - interval_minutes)

    return [
        start + timedelta(minutes=interval_minutes * index)
        for index in range(count)
    ]


def generate_readings(
    devices: list[Device],
    seed: int,
    history_hours: int,
    interval_minutes: int,
    now: datetime | None = None,
) -> list[Reading]:
    """Generate deterministic, smooth readings for active devices.

    Values come from lumigrid.simulator.profiles (shared with the live
    simulator), so history and live data form one continuous curve.
    """

    timestamps = get_interval_window(
        history_hours,
        interval_minutes,
        now,
    )

    readings = []

    for device in sorted(devices, key=lambda item: str(item.id)):
        if not device.active:
            continue

        for interval_start in timestamps:
            values = device_reading(
                device.device_type,
                device.id,
                interval_start,
                seed=seed,
                interval_minutes=interval_minutes,
                energy_source=device.energy_source,
                production_max_kw=device.production_max_kw,
                capacity_max_kwh=device.capacity_max_kwh,
            )

            readings.append(
                Reading(
                    device_id=device.id,
                    interval_start=interval_start,
                    received_at=interval_start
                    + timedelta(minutes=interval_minutes),
                    **values,
                )
            )

    return readings


def readings_already_seeded(session) -> bool:
    return session.scalar(select(Reading.device_id).limit(1)) is not None


def reset_readings_database(session) -> None:
    """Delete all readings."""

    session.execute(delete(Reading))
    session.flush()


def run_seed(
    config_path=None,
    dry_run: bool = False,
    reset: bool = False,
) -> dict:
    """Generate and store historical readings."""

    config = load_config(config_path)

    seed = config["seed"]
    readings_config = config["readings"]

    history_hours = readings_config["history_hours"]
    interval_minutes = readings_config["interval_minutes"]

    init_readings_db()

    with SessionLocal() as regional_session:
        devices = list(
            regional_session.scalars(
                select(Device).order_by(Device.id)
            ).all()
        )

    active_devices = [device for device in devices if device.active]

    if not active_devices:
        raise ValueError(
            "No active Regional devices found. Run the Regional seed first."
        )

    with ReadingsSessionLocal() as readings_session:
        try:
            if reset:
                reset_readings_database(readings_session)
            elif readings_already_seeded(readings_session):
                logger.info(
                    "Readings database already seeded; skipping "
                    "(use --reset to recreate)."
                )
                return {"skipped": True}

            readings = generate_readings(
                devices=active_devices,
                seed=seed,
                history_hours=history_hours,
                interval_minutes=interval_minutes,
            )

            validate_readings_data(
                readings=readings,
                devices=active_devices,
                interval_minutes=interval_minutes,
                expected_readings_per_device=(
                    history_hours * 60 // interval_minutes
                ),
            )

            readings_session.add_all(readings)
            readings_session.flush()

            summary = {
                "devices": len(active_devices),
                "readings_per_device": (
                    history_hours * 60 // interval_minutes
                ),
                "total_readings": len(readings),
            }

            if dry_run:
                readings_session.rollback()
                logger.info("Readings dry-run completed. No data committed.")
            else:
                readings_session.commit()
                logger.info("Readings seed committed successfully.")

            logger.info("Readings seed summary: %s", summary)

            return summary

        except Exception:
            readings_session.rollback()
            logger.exception("Readings seed failed. Transaction rolled back.")
            raise


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed the TimescaleDB Readings database."
    )

    parser.add_argument("--config", help="Seed configuration JSON.")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Validate and flush, then roll back.",
    )
    parser.add_argument(
        "--reset", action="store_true",
        help="Delete existing readings before seeding.",
    )

    args = parser.parse_args()
    run_seed(config_path=args.config, dry_run=args.dry_run, reset=args.reset)


if __name__ == "__main__":
    main()
