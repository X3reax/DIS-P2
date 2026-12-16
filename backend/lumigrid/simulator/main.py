"""LumiGrid Smart Meter Simulator."""

import json
import logging
import signal
import time
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, List, Optional, Tuple

from kafka import KafkaProducer
from kafka.serializer import Serializer
from sqlalchemy import select

from backend.lumigrid.config import get_settings
from backend.lumigrid.database import get_db_session, get_readings_db_session
from backend.lumigrid.models import Device, Installation, MarketParticipant, Reading
from backend.lumigrid.schemas import ReadingEvent
from backend.lumigrid.simulator.profiles import device_reading

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] [simulator]: %(message)s")
logger = logging.getLogger("simulator")

# Global stop flag for clean shutdown
RUNNING = True


_UNSET = object()


class ReadingEventSerializer(Serializer):
    """Serialize reading events as UTF-8 JSON (compatible with kafka-python and kafka-python-ng)."""

    def serialize(self, topic: str, headers_or_data: Any, data: Any = _UNSET) -> bytes:
        payload = headers_or_data if data is _UNSET else data
        return json.dumps(payload).encode("utf-8")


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


def next_interval_start(now: datetime, latest_interval: Optional[datetime]) -> datetime:
    """Continue after stored readings without replaying seeded intervals."""
    current_interval = align_to_15_minute_boundary(now.astimezone(timezone.utc))
    if latest_interval is None:
        return current_interval

    if latest_interval.tzinfo is None:
        latest_interval = latest_interval.replace(tzinfo=timezone.utc)
    else:
        latest_interval = latest_interval.astimezone(timezone.utc)

    return max(current_interval, latest_interval + timedelta(minutes=15))


def create_kafka_producer(servers: str, max_retries: int = 15) -> KafkaProducer:
    """Create a Kafka producer with connection retries."""
    for attempt in range(1, max_retries + 1):
        try:
            producer = KafkaProducer(
                bootstrap_servers=servers.split(","),
                value_serializer=ReadingEventSerializer(),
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
    """Generate a smooth, deterministic reading (same model as the Readings seed)."""
    settings = get_settings()
    values = device_reading(
        device.device_type,
        device.id,
        interval_start,
        seed=settings.simulation_seed,
        interval_minutes=15,
        energy_source=device.energy_source,
        production_max_kw=device.production_max_kw,
        capacity_max_kwh=device.capacity_max_kwh,
    )
    produced = values["produced_kwh"]
    consumed = values["consumed_kwh"]
    discharged = values["discharged_kwh"]
    stored = values["stored_energy_kwh"]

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
    mode = settings.simulation_mode.upper()
    logger.info("Starting simulator for region: %s (Topic: %s, Mode: %s)", settings.region_id, topic, mode)

    producer = create_kafka_producer(settings.effective_kafka_servers)

    if start_time is not None:
        current_interval = start_time
    else:
        with get_readings_db_session() as session:
            latest_interval = session.scalar(
                select(Reading.interval_start)
                .order_by(Reading.interval_start.desc())
                .limit(1)
            )
        current_interval = next_interval_start(datetime.now(timezone.utc), latest_interval)

    interval_count = 0

    try:
        while RUNNING:

            # In real-time mode, publish only after the interval has ended.
            # DEMO publish immediately and use accelerated timing.
            if mode != "DEMO" and not single_interval:
                interval_end = current_interval + timedelta(minutes=15)

                while RUNNING and datetime.now(timezone.utc) < interval_end:
                    time.sleep(1)

                if not RUNNING:
                    break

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

            # Advance to the next 15-minute interval.
            current_interval += timedelta(minutes=15)

            # DEMO uses accelerated simulation.
            # Normal mode waits for the next interval boundary in the loop.
            if mode == "DEMO":
                sleep_duration = settings.demo_interval_seconds
                logger.debug("Sleeping for %d seconds before next interval...", sleep_duration)
                for _ in range(int(sleep_duration)):
                    if not RUNNING:
                        break
                    time.sleep(1)

    finally:
        producer.close()
        logger.info("Simulator terminated.")


if __name__ == "__main__":
    run_simulator()
