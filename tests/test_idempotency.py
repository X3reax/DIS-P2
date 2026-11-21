"""Idempotency and crash-recovery integration tests."""

import uuid
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import pytest

from lumigrid.database import get_db_session, get_readings_db_session
from lumigrid.ingestion.consumer import insert_reading_to_timescale
from lumigrid.models import (
    Device,
    DeviceType,
    Installation,
    IntervalRun,
    IntervalStatus,
    MarketParticipant,
    Order,
    OrderSide,
    OrderStatus,
    Reading,
    Trade,
    Wallet,
    WalletLedger,
)
from lumigrid.schemas import ReadingEvent
from lumigrid.trading.interval_manager import IntervalManager
from lumigrid.trading.order_generator import ProposedOrder, persist_generated_orders


@pytest.fixture
def clean_db():
    with get_db_session() as session:
        session.query(WalletLedger).delete()
        session.query(Trade).delete()
        session.query(Order).delete()
        session.query(IntervalRun).delete()
        session.query(Device).delete()
        session.query(Installation).delete()
        session.query(Wallet).delete()
        session.query(MarketParticipant).delete()
        session.commit()
    with get_readings_db_session() as session:
        session.query(Reading).delete()
        session.commit()
    yield
    with get_db_session() as session:
        session.query(WalletLedger).delete()
        session.query(Trade).delete()
        session.query(Order).delete()
        session.query(IntervalRun).delete()
        session.query(Device).delete()
        session.query(Installation).delete()
        session.query(Wallet).delete()
        session.query(MarketParticipant).delete()
        session.commit()
    with get_readings_db_session() as session:
        session.query(Reading).delete()
        session.commit()


def test_reading_ingestion_idempotency(clean_db):
    """Submitting the exact same reading multiple times must not produce duplicates."""
    device_id = uuid.uuid4()
    interval = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)

    event = ReadingEvent(
        event_id=uuid.uuid4(),
        device_id=device_id,
        interval_start=interval,
        produced_kwh=Decimal("4.5000"),
        consumed_kwh=Decimal("1.2000"),
        discharged_kwh=Decimal("0.0000"),
        stored_energy_kwh=None,
    )

    # Insert 3 times
    insert_reading_to_timescale(event)
    insert_reading_to_timescale(event)
    insert_reading_to_timescale(event)

    with get_readings_db_session() as session:
        rows = session.query(Reading).filter_by(device_id=device_id, interval_start=interval).all()
        assert len(rows) == 1
        assert rows[0].produced_kwh == Decimal("4.5000")


def test_order_generation_idempotency(clean_db):
    """Calling persist_generated_orders repeatedly reuses existing orders without creating duplicates."""
    p_id = uuid.uuid4()
    interval = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
    region = "SOUTH_WEST_FINLAND"

    with get_db_session() as session:
        session.add(MarketParticipant(id=p_id, name="Test P", region_id=region))
        session.add(Wallet(participant_id=p_id, balance_eur=Decimal("10.0")))
        session.commit()

    proposed = [
        ProposedOrder(
            participant_id=p_id,
            region_id=region,
            interval_start=interval,
            side=OrderSide.SELL,
            quantity_kwh=Decimal("5.0000"),
            price_eur_kwh=Decimal("0.200000"),
        )
    ]

    with get_db_session() as session:
        orders1 = persist_generated_orders(session, proposed)
        session.commit()
        assert len(orders1) == 1
        order_id = orders1[0].id

    # Second pass
    with get_db_session() as session:
        orders2 = persist_generated_orders(session, proposed)
        session.commit()
        assert len(orders2) == 1
        assert orders2[0].id == order_id

    # Verify count in database
    with get_db_session() as session:
        all_orders = session.query(Order).all()
        assert len(all_orders) == 1


def test_completed_interval_not_reprocessed(clean_db):
    """An interval marked COMPLETED must not trade again when process_interval is called."""
    interval = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
    region = "SOUTH_WEST_FINLAND"

    with get_db_session() as session:
        session.add(
            IntervalRun(
                region_id=region,
                interval_start=interval,
                status=IntervalStatus.COMPLETED,
            )
        )
        session.commit()

    manager = IntervalManager(region_id=region)
    result = manager.process_interval(interval)

    assert result["status"] == "skipped"


def test_stale_processing_recovery(clean_db):
    """An interval stuck in PROCESSING from a crashed instance is recovered and processed."""
    interval = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
    region = "SOUTH_WEST_FINLAND"

    # Setup participants and devices for A, B, C
    from scripts.seed_database import build_seed_data
    with get_db_session() as session:
        participants = build_seed_data(region)
        for p in participants:
            session.add(p)

        # Insert a crashed IntervalRun started 2 minutes ago
        crashed_run = IntervalRun(
            region_id=region,
            interval_start=interval,
            status=IntervalStatus.PROCESSING,
            started_at=datetime.now(timezone.utc) - timedelta(seconds=120),
        )
        session.add(crashed_run)
        session.commit()

    # Insert readings for A, B, C
    from scripts.seed_database import METER_A_ID, GEN_A_ID, METER_B_ID, GEN_B_ID, METER_C_ID
    with get_readings_db_session() as session:
        readings = [
            Reading(device_id=METER_A_ID, interval_start=interval, consumed_kwh=Decimal("2.0")),
            Reading(device_id=GEN_A_ID, interval_start=interval, produced_kwh=Decimal("6.0")),
            Reading(device_id=METER_B_ID, interval_start=interval, consumed_kwh=Decimal("1.0")),
            Reading(device_id=GEN_B_ID, interval_start=interval, produced_kwh=Decimal("3.0")),
            Reading(device_id=METER_C_ID, interval_start=interval, consumed_kwh=Decimal("5.0")),
        ]
        session.add_all(readings)
        session.commit()

    manager = IntervalManager(region_id=region)
    result = manager.process_interval(interval)

    assert result["status"] == "completed"

    with get_db_session() as session:
        run = session.get(IntervalRun, (region, interval))
        assert run.status == IntervalStatus.COMPLETED
        assert run.last_error == "Recovered from stale PROCESSING"
