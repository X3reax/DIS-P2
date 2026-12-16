"""Kafka reading consumer for TimescaleDB ingestion."""

import json
import logging
import signal
import sys
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, Optional, Tuple

from kafka import KafkaConsumer
from kafka.serializer import Deserializer
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from lumigrid.config import get_settings
from lumigrid.database import get_db_session, get_readings_db_session
from lumigrid.models import Device, DeviceType, Installation, MarketParticipant, Reading
from lumigrid.schemas import ReadingEvent

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] [consumer]: %(message)s")
logger = logging.getLogger("consumer")

RUNNING = True


class ReadingEventDeserializer(Deserializer):
    """Deserialize reading-event JSON from UTF-8 bytes.

    Accepts deserialize(topic, data) and deserialize(topic, headers, data),
    because kafka-python versions differ in whether they pass headers.
    """

    def deserialize(self, topic: str, *args: Any) -> Any:
        data = args[-1]
        return json.loads(data.decode("utf-8"))


def signal_handler(sig, frame):
    global RUNNING
    logger.info("Shutdown signal received. Stopping consumer...")
    RUNNING = False


signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


class DeviceValidator:
    """Validates device existence, regional assignment, and basic physical limits."""

    def __init__(self, region_id: str, cache_ttl_seconds: int = 60):
        self.region_id = region_id
        self.cache_ttl = cache_ttl_seconds
        self._cache: Dict[uuid.UUID, Tuple[float, Optional[dict]]] = {}

    def get_device_info(self, device_id: uuid.UUID) -> Optional[dict]:
        now = time.time()
        if device_id in self._cache:
            ts, data = self._cache[device_id]
            if now - ts < self.cache_ttl:
                return data

        with get_db_session() as session:
            stmt = (
                select(Device, MarketParticipant.region_id)
                .join(Installation, Device.installation_id == Installation.id)
                .join(MarketParticipant, Installation.participant_id == MarketParticipant.id)
                .where(Device.id == device_id)
            )
            row = session.execute(stmt).first()
            if not row:
                self._cache[device_id] = (now, None)
                return None

            device, reg_id = row
            info = {
                "id": device.id,
                "region_id": reg_id,
                "device_type": device.device_type,
                "active": device.active,
                "production_max_kw": device.production_max_kw,
                "capacity_max_kwh": device.capacity_max_kwh,
            }
            self._cache[device_id] = (now, info)
            return info

    def validate_reading(self, event: ReadingEvent) -> Tuple[bool, Optional[str]]:
        dev = self.get_device_info(event.device_id)
        if not dev:
            return False, f"Device {event.device_id} not registered"

        if dev["region_id"] != self.region_id:
            return False, f"Device {event.device_id} belongs to region {dev['region_id']}, expected {self.region_id}"

        # Energy checks
        if event.produced_kwh < Decimal("0.0000"):
            return False, "Negative production value"
        if event.consumed_kwh < Decimal("0.0000"):
            return False, "Negative consumption value"
        if event.discharged_kwh < Decimal("0.0000"):
            return False, "Negative discharge value"
        if event.stored_energy_kwh is not None and event.stored_energy_kwh < Decimal("0.0000"):
            return False, "Negative stored energy value"

        # Check production limit for generator
        if dev["device_type"] == DeviceType.GENERATOR and dev["production_max_kw"] is not None:
            max_kwh = dev["production_max_kw"] * Decimal("0.25")
            if event.produced_kwh > max_kwh:
                return False, f"Production {event.produced_kwh} exceeds 15-min limit {max_kwh}"

        return True, None


def insert_reading_to_timescale(event: ReadingEvent) -> bool:
    """Insert reading into TimescaleDB hypertable with ON CONFLICT DO NOTHING."""
    stmt = (
        insert(Reading)
        .values(
            device_id=event.device_id,
            interval_start=event.interval_start,
            produced_kwh=event.produced_kwh,
            consumed_kwh=event.consumed_kwh,
            discharged_kwh=event.discharged_kwh,
            stored_energy_kwh=event.stored_energy_kwh,
            received_at=datetime.now(timezone.utc),
        )
        .on_conflict_do_nothing(index_elements=["device_id", "interval_start"])
    )

    with get_readings_db_session() as session:
        session.execute(stmt)
        session.commit()
    return True


def create_kafka_consumer(topic: str, servers: str, max_retries: int = 15) -> KafkaConsumer:
    """Create a Kafka consumer with manual offset commit."""
    for attempt in range(1, max_retries + 1):
        try:
            consumer = KafkaConsumer(
                topic,
                bootstrap_servers=servers.split(","),
                group_id=f"reading_consumer_{topic}",
                enable_auto_commit=False,
                auto_offset_reset="earliest",
                value_deserializer=ReadingEventDeserializer(),
                consumer_timeout_ms=1000,
            )
            logger.info("Kafka consumer connected to %s (Topic: %s)", servers, topic)
            return consumer
        except Exception as e:
            logger.warning("Kafka consumer connection attempt %d/%d failed: %s. Retrying in 2s...", attempt, max_retries, e)
            time.sleep(2)
    raise RuntimeError(f"Could not connect Kafka consumer to {servers}")


def run_consumer(single_poll: bool = False) -> int:
    """Run the Kafka reading ingestion consumer loop."""
    settings = get_settings()
    topic = settings.kafka_topic_readings
    logger.info("Starting reading consumer for region %s...", settings.region_id)

    validator = DeviceValidator(settings.region_id)
    consumer = create_kafka_consumer(topic, settings.effective_kafka_servers)

    total_inserted = 0
    try:
        while RUNNING:
            msg_pack = consumer.poll(timeout_ms=1000)
            if not msg_pack:
                if single_poll:
                    break
                continue

            for tp, messages in msg_pack.items():
                for message in messages:
                    try:
                        raw_data = message.value
                        event = ReadingEvent(**raw_data)

                        # Validate
                        is_valid, error = validator.validate_reading(event)
                        if not is_valid:
                            logger.warning("Rejected reading event %s: %s", event.event_id, error)
                            consumer.commit()
                            continue

                        # Store in TimescaleDB with retry
                        inserted = False
                        while RUNNING and not inserted:
                            try:
                                insert_reading_to_timescale(event)
                                inserted = True
                                total_inserted += 1
                                logger.debug(
                                    "Stored reading for device %s (interval %s)",
                                    event.device_id,
                                    event.interval_start,
                                )
                            except Exception as db_err:
                                logger.error("TimescaleDB insert failed: %s. Retrying in 2s...", db_err)
                                time.sleep(2)

                        # Commit offset only after DB insertion succeeds
                        consumer.commit()

                    except Exception as e:
                        logger.error("Failed to process message offset %d: %s", message.offset, e)

            if single_poll:
                break

    finally:
        consumer.close()
        logger.info("Reading consumer shut down. Total inserted: %d", total_inserted)

    return total_inserted


if __name__ == "__main__":
    run_consumer()
