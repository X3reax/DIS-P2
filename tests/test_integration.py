"""End-to-end integration tests for LumiGrid trading pipeline and reference scenario."""

import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from kafka import KafkaProducer
from kafka.serializer import Serializer
from sqlalchemy import select

from lumigrid.config import get_settings
from lumigrid.database import get_db_session, get_readings_db_session
from lumigrid.ingestion.consumer import run_consumer
from lumigrid.models import (
    Device,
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
from fixtures.scenario import (
    GEN_A_ID,
    GEN_B_ID,
    GEN_H_ID,
    METER_A_ID,
    METER_B_ID,
    METER_C_ID,
    METER_H_ID,
    PARTICIPANT_A_ID,
    PARTICIPANT_B_ID,
    PARTICIPANT_C_ID,
    PARTICIPANT_H_ID,
    test_databases,
)


_UNSET = object()


class IntegrationEventSerializer(Serializer):
    def serialize(self, topic: str, headers_or_data: object, data: object = _UNSET) -> bytes:
        payload = headers_or_data if data is _UNSET else data
        return json.dumps(payload).encode("utf-8")


@pytest.fixture
def clean_environment(test_databases):
    """Reset and re-seed clean database state."""
    test_databases.reset()
    yield


def test_kafka_ingestion_reaches_timescaledb(clean_environment, isolated_kafka_topic):
    """Publish a Kafka event and verify the consumer stores it in TimescaleDB."""
    settings = get_settings()
    topic = settings.kafka_topic_readings
    interval = datetime(2026, 11, 21, 13, 0, tzinfo=timezone.utc)

    producer = KafkaProducer(
        bootstrap_servers=settings.effective_kafka_servers.split(","),
        value_serializer=IntegrationEventSerializer(),
    )

    event = ReadingEvent(
        event_id=uuid.uuid4(),
        device_id=METER_A_ID,
        interval_start=interval,
        produced_kwh=Decimal("0.0000"),
        consumed_kwh=Decimal("2.5000"),
        discharged_kwh=Decimal("0.0000"),
    )

    producer.send(topic, key=str(METER_A_ID).encode("utf-8"), value=event.model_dump(mode="json"))
    producer.flush()
    producer.close()

    # Poll consumer
    inserted = run_consumer(single_poll=True)

    with get_readings_db_session() as session:
        row = session.query(Reading).filter_by(device_id=METER_A_ID, interval_start=interval).first()
        assert row is not None
        assert row.consumed_kwh == Decimal("2.5000")


def test_mandatory_reference_scenario_abc(clean_environment):
    """Execute the mandatory reference scenario for Participants A, B, and C.

    Participant A: 6 kWh produced, 2 kWh consumed -> sells 4 kWh @ €0.24, initial wallet €0.00
    Participant B: 3 kWh produced, 1 kWh consumed -> sells 2 kWh @ €0.20, initial wallet €0.00
    Participant C: 0 kWh produced, 5 kWh consumed -> buys 5 kWh, initial wallet €5.00

    Expected outcome:
    - 2 trades:
      * Trade 1: Seller B, Buyer C, 2 kWh @ €0.20 = €0.40
      * Trade 2: Seller A, Buyer C, 3 kWh @ €0.24 = €0.72
    - Traded energy: 5.0000 kWh
    - Monetary volume: €1.120000
    - Final Wallets:
      * A: €0.720000
      * B: €0.400000
      * C: €3.880000 (5.00 - 1.12)
    - Unmatched energy: 1.0000 kWh (Seller A retains 1 kWh, status EXPIRED)
    """
    region = "SOUTH_WEST_FINLAND"
    interval = datetime(2026, 11, 21, 14, 0, tzinfo=timezone.utc)

    # 1. Insert readings into TimescaleDB directly for A, B, C
    with get_readings_db_session() as session:
        readings = [
            Reading(device_id=METER_A_ID, interval_start=interval, consumed_kwh=Decimal("2.0000")),
            Reading(device_id=GEN_A_ID, interval_start=interval, produced_kwh=Decimal("6.0000")),
            Reading(device_id=METER_B_ID, interval_start=interval, consumed_kwh=Decimal("1.0000")),
            Reading(device_id=GEN_B_ID, interval_start=interval, produced_kwh=Decimal("3.0000")),
            Reading(device_id=METER_C_ID, interval_start=interval, consumed_kwh=Decimal("5.0000")),
        ]
        session.add_all(readings)
        session.commit()

    # 2. Run interval processing
    manager = IntervalManager(region_id=region)
    result = manager.process_interval(interval)

    assert result["status"] == "completed"
    assert result["trades_count"] == 2

    # 3. Verify database state
    with get_db_session() as session:
        # Wallets
        w_a = session.get(Wallet, PARTICIPANT_A_ID)
        w_b = session.get(Wallet, PARTICIPANT_B_ID)
        w_c = session.get(Wallet, PARTICIPANT_C_ID)

        assert w_a.balance_eur == Decimal("0.720000")
        assert w_a.sold_net_eur == Decimal("0.720000")
        assert w_a.paid_net_eur == Decimal("0.000000")

        assert w_b.balance_eur == Decimal("0.400000")
        assert w_b.sold_net_eur == Decimal("0.400000")
        assert w_b.paid_net_eur == Decimal("0.000000")

        assert w_c.balance_eur == Decimal("-1.120000")
        assert w_c.paid_net_eur == Decimal("1.120000")
        assert w_c.sold_net_eur == Decimal("0.000000")

        # Conservation of funds: initial total = 0.00, final total = 0.72 + 0.40 - 1.12 = 0.00
        total_funds = w_a.balance_eur + w_b.balance_eur + w_c.balance_eur
        assert total_funds == Decimal("0.000000")

        # Trades
        trades = session.query(Trade).filter_by(region_id=region).order_by(Trade.executed_at.asc()).all()
        assert len(trades) == 2

        total_traded_kwh = sum(t.kwh for t in trades)
        assert total_traded_kwh == Decimal("5.0000")

        total_volume = sum(t.amount_eur for t in trades)
        assert total_volume == Decimal("1.120000")

        # Orders
        orders = session.query(Order).filter_by(interval_start=interval).all()
        assert len(orders) == 3

        order_c = next(o for o in orders if o.participant_id == PARTICIPANT_C_ID)
        assert order_c.side == OrderSide.BUY
        assert order_c.initial_kwh == Decimal("5.0000")
        assert order_c.remaining_kwh == Decimal("0.0000")
        assert order_c.status == OrderStatus.FILLED

        order_b = next(o for o in orders if o.participant_id == PARTICIPANT_B_ID)
        assert order_b.side == OrderSide.SELL
        assert order_b.initial_kwh == Decimal("2.0000")
        assert order_b.remaining_kwh == Decimal("0.0000")
        assert order_b.status == OrderStatus.FILLED

        order_a = next(o for o in orders if o.participant_id == PARTICIPANT_A_ID)
        assert order_a.side == OrderSide.SELL
        assert order_a.initial_kwh == Decimal("4.0000")
        assert order_a.remaining_kwh == Decimal("1.0000")
        assert order_a.status == OrderStatus.EXPIRED  # Unmatched remainder expired at interval end

        # Ledger entries
        ledgers = session.query(WalletLedger).all()
        assert len(ledgers) == 4  # 2 entries per trade
        assert sum(l.amount_eur for l in ledgers) == Decimal("0.000000")


def test_replaying_completed_interval_creates_no_duplicate_trades(clean_environment):
    """Calling process_interval on already completed interval does nothing."""
    region = "SOUTH_WEST_FINLAND"
    interval = datetime(2026, 11, 21, 14, 0, tzinfo=timezone.utc)

    # 1. Run first time
    test_mandatory_reference_scenario_abc(clean_environment)

    with get_db_session() as session:
        trade_count_before = session.query(Trade).count()

    # 2. Run again
    manager = IntervalManager(region_id=region)
    res = manager.process_interval(interval)

    assert res["status"] == "skipped"

    with get_db_session() as session:
        trade_count_after = session.query(Trade).count()
        assert trade_count_after == trade_count_before


def test_cross_region_isolation_in_pipeline(clean_environment, test_databases):
    """Participants in NORTH_FINLAND and SOUTH_WEST_FINLAND never trade with each other."""
    interval = datetime(2026, 11, 21, 15, 0, tzinfo=timezone.utc)

    with test_databases.region("SOUTH_WEST_FINLAND"):
        with get_readings_db_session() as r_session:
            # SOUTH_WEST_FINLAND consumer C needs 5 kWh
            r_session.add(Reading(device_id=METER_C_ID, interval_start=interval, consumed_kwh=Decimal("5.0000")))
            r_session.commit()

    with test_databases.region("NORTH_FINLAND"):
        with get_readings_db_session() as r_session:
            # NORTH_FINLAND prosumer H has surplus 5 kWh
            r_session.add(Reading(device_id=GEN_H_ID, interval_start=interval, produced_kwh=Decimal("6.0000")))
            r_session.add(Reading(device_id=METER_H_ID, interval_start=interval, consumed_kwh=Decimal("1.0000")))
            r_session.commit()

    with test_databases.region("SOUTH_WEST_FINLAND"):
        sw_res = IntervalManager(region_id="SOUTH_WEST_FINLAND").process_interval(interval)
    with test_databases.region("NORTH_FINLAND"):
        nf_res = IntervalManager(region_id="NORTH_FINLAND").process_interval(interval)

    assert sw_res["trades_count"] == 0
    assert nf_res["trades_count"] == 0

    with test_databases.region("SOUTH_WEST_FINLAND"):
        with get_db_session() as session:
            assert session.query(Trade).count() == 0
            c_wallet = session.get(Wallet, PARTICIPANT_C_ID)
            assert c_wallet.balance_eur == Decimal("0.000000")
    with test_databases.region("NORTH_FINLAND"):
        with get_db_session() as session:
            h_wallet = session.get(Wallet, PARTICIPANT_H_ID)
            assert h_wallet.balance_eur == Decimal("0.000000")


def test_db_failure_rollback_no_partial_settlement(clean_environment):
    """A database failure during settlement rolls back the entire trade atomically."""
    from lumigrid.trading.matching_engine import MatchProposal
    from lumigrid.trading.settlement import settle_single_trade

    interval = datetime(2026, 11, 21, 15, 15, tzinfo=timezone.utc)
    buy_order_id = uuid.uuid4()
    sell_order_id = uuid.uuid4()

    with get_db_session() as session:
        session.add(Order(
            id=buy_order_id,
            participant_id=PARTICIPANT_C_ID,
            region_id="SOUTH_WEST_FINLAND",
            interval_start=interval,
            side=OrderSide.BUY,
            initial_kwh=Decimal("2.0000"),
            remaining_kwh=Decimal("2.0000"),
            price_eur_kwh=None,
            status=OrderStatus.OPEN,
        ))
        session.add(Order(
            id=sell_order_id,
            participant_id=PARTICIPANT_B_ID,
            region_id="SOUTH_WEST_FINLAND",
            interval_start=interval,
            side=OrderSide.SELL,
            initial_kwh=Decimal("2.0000"),
            remaining_kwh=Decimal("2.0000"),
            price_eur_kwh=Decimal("0.200000"),
            status=OrderStatus.OPEN,
        ))
        session.commit()

    proposal = MatchProposal(
        buy_order_id=buy_order_id,
        sell_order_id=sell_order_id,
        buyer_id=PARTICIPANT_C_ID,
        seller_id=PARTICIPANT_B_ID,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=interval,
        kwh=Decimal("2.0000"),
        price_eur_kwh=Decimal("0.200000"),
        amount_eur=Decimal("0.400000"),
    )

    with pytest.raises(RuntimeError, match="Simulated DB failure"):
        with get_db_session() as session:
            orig_flush = session.flush

            def fail_on_flush(*args, **kwargs):
                orig_flush(*args, **kwargs)
                raise RuntimeError("Simulated DB failure")

            session.flush = fail_on_flush
            settle_single_trade(session, proposal)

    with get_db_session() as session:
        assert session.query(Trade).count() == 0
        assert session.query(WalletLedger).count() == 0
        assert session.get(Wallet, PARTICIPANT_C_ID).balance_eur == Decimal("0.000000")
        assert session.get(Wallet, PARTICIPANT_B_ID).balance_eur == Decimal("0.000000")
        assert session.get(Order, buy_order_id).remaining_kwh == Decimal("2.0000")
        assert session.get(Order, sell_order_id).remaining_kwh == Decimal("2.0000")


def test_engine_restart_mid_processing_recovery(clean_environment):
    """If the engine crashes while PROCESSING after creating orders, restarting recovers cleanly without duplicates."""
    region = "SOUTH_WEST_FINLAND"
    interval = datetime(2026, 11, 21, 15, 30, tzinfo=timezone.utc)

    # Seed readings for A, B, C
    with get_readings_db_session() as r_session:
        r_session.add(Reading(device_id=GEN_A_ID, interval_start=interval, produced_kwh=Decimal("6.0000")))
        r_session.add(Reading(device_id=METER_A_ID, interval_start=interval, consumed_kwh=Decimal("2.0000")))
        r_session.add(Reading(device_id=GEN_B_ID, interval_start=interval, produced_kwh=Decimal("3.0000")))
        r_session.add(Reading(device_id=METER_B_ID, interval_start=interval, consumed_kwh=Decimal("1.0000")))
        r_session.add(Reading(device_id=METER_C_ID, interval_start=interval, consumed_kwh=Decimal("5.0000")))
        r_session.commit()

    # Simulate a crashed engine: stale PROCESSING interval_run + pre-existing orders
    with get_db_session() as session:
        session.add(IntervalRun(
            region_id=region,
            interval_start=interval,
            status=IntervalStatus.PROCESSING,
            started_at=datetime.now(timezone.utc) - timedelta(minutes=10),
        ))
        session.add(Order(
            participant_id=PARTICIPANT_A_ID,
            region_id=region,
            interval_start=interval,
            side=OrderSide.SELL,
            initial_kwh=Decimal("4.0000"),
            remaining_kwh=Decimal("4.0000"),
            price_eur_kwh=Decimal("0.240000"),
            status=OrderStatus.OPEN,
        ))
        session.commit()

    # Restarted engine recovers and completes the interval
    res = IntervalManager(region_id=region).process_interval(interval)
    assert res["status"] == "completed"
    assert res["trades_count"] == 2

    with get_db_session() as session:
        # Still only 3 orders (A's existing order was reused, not duplicated)
        assert session.query(Order).filter(Order.interval_start == interval).count() == 3
        assert session.query(Trade).count() == 2
        assert session.get(Wallet, PARTICIPANT_A_ID).balance_eur == Decimal("0.720000")
        assert session.get(Wallet, PARTICIPANT_B_ID).balance_eur == Decimal("0.400000")
        assert session.get(Wallet, PARTICIPANT_C_ID).balance_eur == Decimal("-1.120000")
        run = session.query(IntervalRun).filter(
            IntervalRun.region_id == region,
            IntervalRun.interval_start == interval,
        ).one()
        assert run.status == IntervalStatus.COMPLETED
