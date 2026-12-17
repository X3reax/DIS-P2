"""Concurrency tests to verify protection against double-spending and overfilling."""

import concurrent.futures
import uuid
from datetime import datetime, timezone
from decimal import Decimal
import pytest

from lumigrid.database import get_db_session
from lumigrid.models import (
    MarketParticipant,
    Wallet,
    Order,
    OrderSide,
    OrderStatus,
    Trade,
    WalletLedger,
)
from lumigrid.trading.matching_engine import MatchProposal
from lumigrid.trading.settlement import settle_proposals


@pytest.fixture
def clean_db(prepare_test_databases):
    with get_db_session() as session:
        session.query(WalletLedger).delete()
        session.query(Trade).delete()
        session.query(Order).delete()
        session.query(Wallet).delete()
        session.query(MarketParticipant).delete()
        session.commit()
    yield
    with get_db_session() as session:
        session.query(WalletLedger).delete()
        session.query(Trade).delete()
        session.query(Order).delete()
        session.query(Wallet).delete()
        session.query(MarketParticipant).delete()
        session.commit()


def test_concurrent_wallet_updates_exact_balance(clean_db):
    """Two concurrent workers settle against the same buyer wallet without losing updates.

    Buyer starts at €1.00.
    Proposal 1: 5 kWh @ 0.20 EUR = 1.00 EUR
    Proposal 2: 5 kWh @ 0.20 EUR = 1.00 EUR

    PostgreSQL row-level locking (SELECT ... FOR UPDATE) ensures both updates serialize
    cleanly so final balance is exactly -€1.00 and paid_net_eur is €2.00.
    """
    interval_start = datetime(2026, 11, 21, 15, 0, tzinfo=timezone.utc)
    region = "SOUTH_WEST_FINLAND"

    buyer_id = uuid.uuid4()
    seller1_id = uuid.uuid4()
    seller2_id = uuid.uuid4()

    buy_order_id = uuid.uuid4()
    sell_order1_id = uuid.uuid4()
    sell_order2_id = uuid.uuid4()

    with get_db_session() as session:
        p_buyer = MarketParticipant(id=buyer_id, name="Limited Buyer", region_id=region)
        w_buyer = Wallet(participant_id=buyer_id, balance_eur=Decimal("1.000000"))

        p_s1 = MarketParticipant(id=seller1_id, name="Seller 1", region_id=region)
        w_s1 = Wallet(participant_id=seller1_id, balance_eur=Decimal("0.000000"))

        p_s2 = MarketParticipant(id=seller2_id, name="Seller 2", region_id=region)
        w_s2 = Wallet(participant_id=seller2_id, balance_eur=Decimal("0.000000"))

        bo = Order(
            id=buy_order_id,
            participant_id=buyer_id,
            region_id=region,
            interval_start=interval_start,
            side=OrderSide.BUY,
            initial_kwh=Decimal("10.0000"),
            remaining_kwh=Decimal("10.0000"),
            status=OrderStatus.OPEN,
        )

        so1 = Order(
            id=sell_order1_id,
            participant_id=seller1_id,
            region_id=region,
            interval_start=interval_start,
            side=OrderSide.SELL,
            initial_kwh=Decimal("5.0000"),
            remaining_kwh=Decimal("5.0000"),
            price_eur_kwh=Decimal("0.200000"),
            status=OrderStatus.OPEN,
        )
        so2 = Order(
            id=sell_order2_id,
            participant_id=seller2_id,
            region_id=region,
            interval_start=interval_start,
            side=OrderSide.SELL,
            initial_kwh=Decimal("5.0000"),
            remaining_kwh=Decimal("5.0000"),
            price_eur_kwh=Decimal("0.200000"),
            status=OrderStatus.OPEN,
        )

        session.add_all([p_buyer, w_buyer, p_s1, w_s1, p_s2, w_s2, bo, so1, so2])
        session.commit()

    prop1 = MatchProposal(
        buy_order_id=buy_order_id,
        sell_order_id=sell_order1_id,
        buyer_id=buyer_id,
        seller_id=seller1_id,
        region_id=region,
        interval_start=interval_start,
        kwh=Decimal("5.0000"),
        price_eur_kwh=Decimal("0.200000"),
        amount_eur=Decimal("1.000000"),
    )

    prop2 = MatchProposal(
        buy_order_id=buy_order_id,
        sell_order_id=sell_order2_id,
        buyer_id=buyer_id,
        seller_id=seller2_id,
        region_id=region,
        interval_start=interval_start,
        kwh=Decimal("5.0000"),
        price_eur_kwh=Decimal("0.200000"),
        amount_eur=Decimal("1.000000"),
    )

    def worker(prop):
        with get_db_session() as s:
            return settle_proposals(s, [prop])

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(worker, prop1)
        f2 = executor.submit(worker, prop2)
        r1 = f1.result()
        r2 = f2.result()

    total_trades = len(r1) + len(r2)
    assert total_trades == 2

    with get_db_session() as session:
        b_wallet = session.get(Wallet, buyer_id)
        assert b_wallet.balance_eur == Decimal("-1.000000")
        assert b_wallet.paid_net_eur == Decimal("2.000000")

        trades = session.query(Trade).all()
        assert len(trades) == 2
        assert sum(t.amount_eur for t in trades) == Decimal("2.000000")


def test_concurrent_order_overfill_prevention(clean_db):
    """Two concurrent buyers attempt to fill the same 5 kWh sell order.

    Sell order: 5 kWh.
    Buyer 1 attempts to buy 5 kWh.
    Buyer 2 attempts to buy 5 kWh.
    Only 5 kWh in total should be filled.
    """
    interval_start = datetime(2026, 11, 21, 15, 0, tzinfo=timezone.utc)
    region = "SOUTH_WEST_FINLAND"

    seller_id = uuid.uuid4()
    b1_id = uuid.uuid4()
    b2_id = uuid.uuid4()

    sell_order_id = uuid.uuid4()
    bo1_id = uuid.uuid4()
    bo2_id = uuid.uuid4()

    with get_db_session() as session:
        session.add(MarketParticipant(id=seller_id, name="Seller", region_id=region))
        session.add(Wallet(participant_id=seller_id, balance_eur=Decimal("0.0")))

        session.add(MarketParticipant(id=b1_id, name="Buyer 1", region_id=region))
        session.add(Wallet(participant_id=b1_id, balance_eur=Decimal("50.0")))

        session.add(MarketParticipant(id=b2_id, name="Buyer 2", region_id=region))
        session.add(Wallet(participant_id=b2_id, balance_eur=Decimal("50.0")))

        so = Order(
            id=sell_order_id,
            participant_id=seller_id,
            region_id=region,
            interval_start=interval_start,
            side=OrderSide.SELL,
            initial_kwh=Decimal("5.0000"),
            remaining_kwh=Decimal("5.0000"),
            price_eur_kwh=Decimal("0.200000"),
            status=OrderStatus.OPEN,
        )
        bo1 = Order(
            id=bo1_id,
            participant_id=b1_id,
            region_id=region,
            interval_start=interval_start,
            side=OrderSide.BUY,
            initial_kwh=Decimal("5.0000"),
            remaining_kwh=Decimal("5.0000"),
            status=OrderStatus.OPEN,
        )
        bo2 = Order(
            id=bo2_id,
            participant_id=b2_id,
            region_id=region,
            interval_start=interval_start,
            side=OrderSide.BUY,
            initial_kwh=Decimal("5.0000"),
            remaining_kwh=Decimal("5.0000"),
            status=OrderStatus.OPEN,
        )

        session.add_all([so, bo1, bo2])
        session.commit()

    prop1 = MatchProposal(
        buy_order_id=bo1_id,
        sell_order_id=sell_order_id,
        buyer_id=b1_id,
        seller_id=seller_id,
        region_id=region,
        interval_start=interval_start,
        kwh=Decimal("5.0000"),
        price_eur_kwh=Decimal("0.200000"),
        amount_eur=Decimal("1.000000"),
    )

    prop2 = MatchProposal(
        buy_order_id=bo2_id,
        sell_order_id=sell_order_id,
        buyer_id=b2_id,
        seller_id=seller_id,
        region_id=region,
        interval_start=interval_start,
        kwh=Decimal("5.0000"),
        price_eur_kwh=Decimal("0.200000"),
        amount_eur=Decimal("1.000000"),
    )

    def worker(prop):
        with get_db_session() as s:
            return settle_proposals(s, [prop])

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(worker, prop1)
        f2 = executor.submit(worker, prop2)
        r1 = f1.result()
        r2 = f2.result()

    with get_db_session() as session:
        so_db = session.get(Order, sell_order_id)
        assert so_db.remaining_kwh == Decimal("0.0000")
        assert so_db.status == OrderStatus.FILLED

        trades = session.query(Trade).all()
        total_kwh_traded = sum(t.kwh for t in trades)
        assert total_kwh_traded == Decimal("5.0000")
