
"""Seed the TimescaleDB Readings database."""

import argparse
import logging
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from random import Random

from sqlalchemy import delete, select

from backend.lumigrid.database import (
    SessionLocal,
    ReadingsSessionLocal,
    init_readings_db,
)
from backend.lumigrid.models import Device, DeviceType, EnergySource, Reading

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


def get_device_rng(seed: int, device_id) -> Random:
    """Create a deterministic random generator for one device."""

    return Random(f"lumigrid-readings:{seed}:{device_id}")


def generate_meter_values(rng: Random) -> dict:
    """Generate consumption and grid injection measurements."""

    consumed = Decimal(str(rng.uniform(0.03, 0.70)))
    produced = Decimal(str(rng.uniform(0.0, 0.25)))

    return {
        "produced_kwh": quantize(produced),
        "consumed_kwh": quantize(consumed),
        "discharged_kwh": ZERO,
        "stored_energy_kwh": None,
    }


def generate_generator_values(
    device: Device,
    rng: Random,
    interval_start: datetime,
    interval_minutes: int,
) -> dict:
    """Generate production according to the energy source."""

    max_power = Decimal(str(device.production_max_kw))
    interval_hours = Decimal(interval_minutes) / Decimal("60")

    max_energy = max_power * interval_hours

    source = device.energy_source
    source = source.value if hasattr(source, "value") else str(source)

    local_hour = (
        interval_start.hour
        + interval_start.minute / 60
        + 2
    ) % 24

    if source == EnergySource.SOLAR_PANEL.value:
        if 6 <= local_hour <= 20:
            daylight = math.sin(
                math.pi * (local_hour - 6) / 14
            )
            factor = max(0.0, daylight) * rng.uniform(0.35, 1.0)
        else:
            factor = 0.0

    elif source == EnergySource.WIND_TURBINE.value:
        factor = rng.uniform(0.10, 0.80)

    elif source == EnergySource.HYDRO_DAM.value:
        factor = rng.uniform(0.45, 0.75)

    elif source == EnergySource.NUCLEAR_PLANT.value:
        factor = rng.uniform(0.85, 0.95)

    else:
        factor = rng.uniform(0.10, 0.70)

    produced = max_energy * Decimal(str(factor))

    return {
        "produced_kwh": quantize(produced),
        "consumed_kwh": ZERO,
        "discharged_kwh": ZERO,
        "stored_energy_kwh": None,
    }


def generate_battery_values(
    device: Device,
    rng: Random,
    previous_energy: Decimal,
) -> tuple[dict, Decimal]:
    """Generate battery charging/discharging and remaining energy."""

    capacity = Decimal(str(device.capacity_max_kwh))

    max_flow = capacity * Decimal("0.08")
    action = rng.random()

    consumed = ZERO
    discharged = ZERO
    stored = previous_energy

    if action < 0.40 and stored < capacity:
        # Charging: consumed energy is converted into stored energy.
        available_space = capacity - stored
        consumed = min(
            max_flow,
            available_space / BATTERY_EFFICIENCY,
        )
        stored += consumed * BATTERY_EFFICIENCY

    elif action < 0.75 and stored > ZERO:
        # Discharging: stored energy decreases by the withdrawn amount.
        discharged = min(
            max_flow,
            stored * BATTERY_EFFICIENCY,
        )
        stored -= discharged / BATTERY_EFFICIENCY

    stored = min(max(stored, ZERO), capacity)

    values = {
        "produced_kwh": ZERO,
        "consumed_kwh": quantize(consumed),
        "discharged_kwh": quantize(discharged),
        "stored_energy_kwh": quantize(stored),
    }

    return values, stored


def generate_readings(
    devices: list[Device],
    seed: int,
    history_hours: int,
    interval_minutes: int,
    now: datetime | None = None,
) -> list[Reading]:
    """Generate deterministic readings for active devices."""

    timestamps = get_interval_window(
        history_hours,
        interval_minutes,
        now,
    )

    readings = []

    for device in sorted(devices, key=lambda item: str(item.id)):
        if not device.active:
            continue

        rng = get_device_rng(seed, device.id)
        previous_energy = ZERO

        if device.device_type == DeviceType.BATTERY:
            capacity = Decimal(str(device.capacity_max_kwh))
            previous_energy = quantize(
                capacity * Decimal(str(rng.uniform(0.20, 0.80)))
            )

        for interval_start in timestamps:
            if device.device_type == DeviceType.METER:
                values = generate_meter_values(rng)

            elif device.device_type == DeviceType.GENERATOR:
                values = generate_generator_values(
                    device,
                    rng,
                    interval_start,
                    interval_minutes,
                )

            elif device.device_type == DeviceType.BATTERY:
                values, previous_energy = generate_battery_values(
                    device,
                    rng,
                    previous_energy,
                )

            else:
                raise ValueError(
                    f"Unsupported device type: {device.device_type}"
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


def ensure_readings_database_empty(session) -> None:
    """Prevent accidental duplicate seeding."""

    existing = session.scalars(
        select(Reading).limit(1)
    ).first()

    if existing is not None:
        raise ValueError(
            "Readings database is not empty. "
            "Use --reset to replace existing readings."
        )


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
                logger.warning("Resetting Readings database.")
                reset_readings_database(readings_session)
            else:
                ensure_readings_database_empty(readings_session)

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
