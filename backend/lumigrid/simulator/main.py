"""LumiGrid Smart Meter Simulator."""

import json
import logging
import signal
import sys
import time
import uuid
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Dict, List, Optional

from kafka import KafkaProducer
from sqlalchemy import select

from lumigrid.config import get_settings
from lumigrid.database import get_db_session
from lumigrid.models import Device, DeviceType, Installation, MarketParticipant
from lumigrid.schemas import ReadingEvent

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] [simulator]: %(message)s")
logger = logging.getLogger("simulator")

# Global stop flag for clean shutdown
RUNNING = True


def signal_handler(sig, frame):
    global RUNNING
    logger.info("Shutdown signal received. Stopping simulator...")
    RUNNING = False


signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


def align_to_15_minute_boundary(dt: datetime) -> datetime:
    """Align a datetime to the previous 15-minute boundary."""
    minute = (dt.minute // 15) * 15
    return dt.replace(minute=minute, second=0, microsecond=0)


def create_kafka_producer(servers: str, max_retries: int = 15) -> KafkaProducer:
    """Create a Kafka producer with connection retries."""
    for attempt in range(1, max_retries + 1):
        try:
            producer = KafkaProducer(
                bootstrap_servers=servers.split(","),
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                acks="all",
                retries=3,
                request_timeout_ms=10000,
            )
            logger.info("Kafka producer connected successfully to %s", servers)
            return producer
        except Exception as e:
            logger.warning("Kafka producer connection attempt %d/%d failed: %s. Retrying in 2s...", attempt, max_retries, e)
            time.sleep(2)
    raise RuntimeError(f"Could not connect to Kafka bootstrap servers: {servers}")


def fetch_active_devices(region_id: str) -> List[Device]:
    """Load active devices for participants registered in the target region."""
    with get_db_session() as session:
        stmt = (
            select(Device)
            .join(Installation, Device.installation_id == Installation.id)
            .join(MarketParticipant, Installation.participant_id == MarketParticipant.id)
            .where(
                MarketParticipant.region_id == region_id,
                Device.active == True,
            )
        )
        devices = list(session.scalars(stmt).all())
        return devices


def generate_reading_for_device(device: Device, interval_start: datetime) -> ReadingEvent:
    """Generate deterministic simulated readings matching the reference scenario."""
    name_lower = device.name.lower()

    produced = Decimal("0.0000")
    consumed = Decimal("0.0000")
    discharged = Decimal("0.0000")
    stored = None

    # Reference Scenario mappings
    # Participant A
    if "meter a" in name_lower:
        consumed = Decimal("2.0000")
    elif "solar a" in name_lower or "gen a" in name_lower:
        produced = Decimal("6.0000")

    # Participant B
    elif "meter b" in name_lower:
        consumed = Decimal("1.0000")
    elif "wind turbine b" in name_lower or "gen b" in name_lower:
        produced = Decimal("3.0000")

    # Participant C
    elif "meter c" in name_lower:
        consumed = Decimal("5.0000")

    # Participant D
    elif "meter d" in name_lower:
        consumed = Decimal("2.0000")
    elif "solar array d" in name_lower or "gen d1" in name_lower:
        produced = Decimal("3.0000")
    elif "biomass gen d" in name_lower or "gen d2" in name_lower:
        produced = Decimal("2.0000")

    # Participant E
    elif "meter e" in name_lower:
        consumed = Decimal("1.0000")
    elif "battery" in name_lower and "e" in name_lower:
        discharged = Decimal("2.0000")
        stored = Decimal("10.0000")

    # Participant F
    elif "meter f" in name_lower:
        consumed = Decimal("1.0000")
    elif "gen f" in name_lower:
        produced = Decimal("3.0000")

    # Participant G
    elif "meter g" in name_lower:
        consumed = Decimal("5.0000")

    # Participant H (North Finland)
    elif "meter h" in name_lower:
        consumed = Decimal("2.0000")
    elif "wind turbine h" in name_lower or "gen h" in name_lower:
        produced = Decimal("5.0000")

    # Defaults based on type if unspecified (time-of-day aware & capped by device limits)
    else:
        hour = interval_start.hour
        if device.device_type == DeviceType.METER:
            # Realistic household consumption curve (morning/evening peaks)
            base_kw = Decimal("1.4") if 7 <= hour <= 22 else Decimal("0.7")
            consumed = (base_kw * Decimal("0.25")).quantize(Decimal("0.0001"))
        elif device.device_type == DeviceType.GENERATOR:
            # Solar-like daytime curve or steady wind
            if 6 <= hour <= 20:
                factor = Decimal("0.70") if 10 <= hour <= 15 else Decimal("0.35")
            else:
                factor = Decimal("0.15")
            max_kwh = (
                (device.production_max_kw * Decimal("0.25"))
                if device.production_max_kw is not None and device.production_max_kw > 0
                else Decimal("2.5000")
            )
            produced = min(max_kwh, (max_kwh * factor).quantize(Decimal("0.0001")))
        elif device.device_type == DeviceType.BATTERY:
            cap = (
                device.capacity_max_kwh
                if device.capacity_max_kwh is not None and device.capacity_max_kwh > 0
                else Decimal("10.0000")
            )
            discharged = min(Decimal("1.0000"), (cap * Decimal("0.15")).quantize(Decimal("0.0001")))
            stored = (cap * Decimal("0.75")).quantize(Decimal("0.0001"))

    return ReadingEvent(
        event_id=uuid.uuid4(),
        device_id=device.id,
        interval_start=interval_start,
        produced_kwh=produced,
        consumed_kwh=consumed,
        discharged_kwh=discharged,
        stored_energy_kwh=stored,
        timestamp=datetime.now(timezone.utc),
    )


def run_simulator(
    single_interval: bool = False,
    start_time: Optional[datetime] = None,
) -> None:
    """Run the smart meter simulator loop."""
    settings = get_settings()
    topic = settings.kafka_topic_readings
    logger.info("Starting simulator for region: %s (Topic: %s)", settings.region_id, topic)

    producer = create_kafka_producer(settings.effective_kafka_servers)

    current_interval = start_time or align_to_15_minute_boundary(datetime.now(timezone.utc))

    interval_count = 0
    while RUNNING:
        devices = fetch_active_devices(settings.region_id)
        if not devices:
            logger.warning("No active devices found for region %s. Sleeping 5s...", settings.region_id)
            time.sleep(5)
            continue

        events_sent = 0
        for dev in devices:
            event = generate_reading_for_device(dev, current_interval)
            payload = event.model_dump(mode="json")
            producer.send(topic, key=str(dev.id).encode("utf-8"), value=payload)
            events_sent += 1

        producer.flush()
        interval_count += 1
        logger.info(
            "Published %d device readings for interval %s to topic %s (Cycle #%d)",
            events_sent,
            current_interval.isoformat(),
            topic,
            interval_count,
        )

        if single_interval:
            break

        # Advance simulated interval
        current_interval += timedelta(minutes=15)

        # Sleep policy
        if settings.simulation_mode.upper() == "DEMO":
            sleep_duration = settings.demo_interval_seconds
        else:
            sleep_duration = 15 * 60

        logger.debug("Sleeping for %d seconds before next interval...", sleep_duration)
        for _ in range(int(sleep_duration)):
            if not RUNNING:
                break
            time.sleep(1)

    producer.close()
    logger.info("Simulator terminated.")


if __name__ == "__main__":
    run_simulator()
