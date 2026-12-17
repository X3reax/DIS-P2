"""Integration tests for atomic financial settlement and ledger invariants."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
import pytest

from lumigrid.config import round_money, round_energy
from lumigrid.database import get_db_session
from lumigrid.models import (
    Device,
    DeviceType,
    Installation,
    MarketParticipant,
    Wallet,
    Order,
    OrderSide,
    OrderStatus,
    Trade,
    WalletLedger,
    WalletMonthlyReset,
)
from lumigrid.trading.matching_engine import MatchProposal
from lumigrid.trading.settlement import settle_proposals, expire_unmatched_interval_orders


@pytest.fixture
def clean_db(prepare_test_databases):
    with get_db_session() as session:
        session.query(WalletMonthlyReset).delete()
        session.query(WalletLedger).delete()
        session.query(Trade).delete()
        session.query(Order).delete()
        session.query(Device).delete()
        session.query(Installation).delete()
        session.query(Wallet).delete()
        session.query(MarketParticipant).delete()
        session.commit()
    yield
    with get_db_session() as session:
        session.query(WalletMonthlyReset).delete()
        session.query(WalletLedger).delete()
        session.query(Trade).delete()
        session.query(Order).delete()
        session.query(Device).delete()
        session.query(Installation).delete()
        session.query(Wallet).delete()
        session.query(MarketParticipant).delete()
        session.commit()


def test_atomic_trade_settlement_and_invariants(clean_db):
    """Test full atomic trade execution and verify all financial invariants."""
    interval_start = datetime(2026, 11, 21, 14, 0, tzinfo=timezone.utc)
    region = "SOUTH_WEST_FINLAND"

    buyer_id = uuid.uuid4()
    seller_id = uuid.uuid4()
    buy_order_id = uuid.uuid4()
    sell_order_id = uuid.uuid4()

    with get_db_session() as session:
        # Setup participants
        p_buyer = MarketParticipant(id=buyer_id, name="Test Buyer", region_id=region)
        w_buyer = Wallet(participant_id=buyer_id, balance_eur=Decimal("10.000000"))

        p_seller = MarketParticipant(id=seller_id, name="Test Seller", region_id=region)
        w_seller = Wallet(participant_id=seller_id, balance_eur=Decimal("0.000000"))

        # Setup orders: 5 kWh @ 0.20 EUR/kWh
        buy_order = Order(
            id=buy_order_id,
            participant_id=buyer_id,
            region_id=region,
            interval_start=interval_start,
            side=OrderSide.BUY,
            initial_kwh=Decimal("5.0000"),
            remaining_kwh=Decimal("5.0000"),
            price_eur_kwh=None,
            status=OrderStatus.OPEN,
        )

        sell_order = Order(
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

        session.add_all([p_buyer, w_buyer, p_seller, w_seller, buy_order, sell_order])
        session.commit()

    # Initial system total funds
    initial_system_funds = Decimal("10.000000")

    # Match proposal: 3 kWh @ 0.20 EUR = 0.60 EUR
    proposal = MatchProposal(
        buy_order_id=buy_order_id,
        sell_order_id=sell_order_id,
        buyer_id=buyer_id,
        seller_id=seller_id,
        region_id=region,
        interval_start=interval_start,
        kwh=Decimal("3.0000"),
        price_eur_kwh=Decimal("0.200000"),
        amount_eur=Decimal("0.600000"),
    )

    with get_db_session() as session:
        trades = settle_proposals(session, [proposal])
        assert len(trades) == 1
        trade = trades[0]

        assert trade.kwh == Decimal("3.0000")
        assert trade.price_eur_kwh == Decimal("0.200000")
        assert trade.amount_eur == Decimal("0.600000")

    # Verify state in DB
    with get_db_session() as session:
        b_wallet = session.get(Wallet, buyer_id)
        s_wallet = session.get(Wallet, seller_id)

        assert b_wallet.balance_eur == Decimal("9.400000")
        assert b_wallet.paid_net_eur == Decimal("0.600000")
        assert b_wallet.sold_net_eur == Decimal("0.000000")

        assert s_wallet.balance_eur == Decimal("0.600000")
        assert s_wallet.sold_net_eur == Decimal("0.600000")
        assert s_wallet.paid_net_eur == Decimal("0.000000")

        # Invariant: Conservation of money
        current_funds = b_wallet.balance_eur + s_wallet.balance_eur
        assert current_funds == initial_system_funds

        # Orders updated to PARTIAL
        b_ord = session.get(Order, buy_order_id)
        s_ord = session.get(Order, sell_order_id)

        assert b_ord.remaining_kwh == Decimal("2.0000")
        assert b_ord.status == OrderStatus.PARTIAL

        assert s_ord.remaining_kwh == Decimal("2.0000")
        assert s_ord.status == OrderStatus.PARTIAL

        # Ledger entries
        ledgers = session.query(WalletLedger).filter_by(trade_id=trade.id).all()
        assert len(ledgers) == 2

        debit = next(l for l in ledgers if l.participant_id == buyer_id)
        credit = next(l for l in ledgers if l.participant_id == seller_id)

        assert debit.amount_eur == Decimal("-0.600000")
        assert credit.amount_eur == Decimal("0.600000")
        assert debit.amount_eur + credit.amount_eur == Decimal("0.000000")


def test_postpaid_zero_balance_buyer_goes_negative(clean_db):
    """In post-paid monthly billing, a buyer starting at €0.00 can buy and accrue a negative balance."""
    interval_start = datetime(2026, 11, 21, 14, 0, tzinfo=timezone.utc)
    region = "SOUTH_WEST_FINLAND"

    buyer_id = uuid.uuid4()
    seller_id = uuid.uuid4()
    buy_order_id = uuid.uuid4()
    sell_order_id = uuid.uuid4()

    with get_db_session() as session:
        session.add(MarketParticipant(id=buyer_id, name="Postpaid Buyer", region_id=region))
        session.add(Wallet(participant_id=buyer_id, balance_eur=Decimal("0.000000")))

        session.add(MarketParticipant(id=seller_id, name="Seller", region_id=region))
        session.add(Wallet(participant_id=seller_id, balance_eur=Decimal("0.000000")))

        session.add(
            Order(
                id=buy_order_id,
                participant_id=buyer_id,
                region_id=region,
                interval_start=interval_start,
                side=OrderSide.BUY,
                initial_kwh=Decimal("5.0000"),
                remaining_kwh=Decimal("5.0000"),
                status=OrderStatus.OPEN,
            )
        )
        session.add(
            Order(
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
        )
        session.commit()

    proposal = MatchProposal(
        buy_order_id=buy_order_id,
        sell_order_id=sell_order_id,
        buyer_id=buyer_id,
        seller_id=seller_id,
        region_id=region,
        interval_start=interval_start,
        kwh=Decimal("5.0000"),
        price_eur_kwh=Decimal("0.200000"),
        amount_eur=Decimal("1.000000"),
    )

    with get_db_session() as session:
        trades = settle_proposals(session, [proposal])
        assert len(trades) == 1

    with get_db_session() as session:
        b_wallet = session.get(Wallet, buyer_id)
        s_wallet = session.get(Wallet, seller_id)
        assert b_wallet.balance_eur == Decimal("-1.000000")
        assert b_wallet.paid_net_eur == Decimal("1.000000")
        assert s_wallet.balance_eur == Decimal("1.000000")
        assert b_wallet.balance_eur + s_wallet.balance_eur == Decimal("0.000000")

        b_ord = session.get(Order, buy_order_id)
        assert b_ord.remaining_kwh == Decimal("0.0000")
        assert b_ord.status == OrderStatus.FILLED


def test_expire_unmatched_orders(clean_db):
    """Verify expire_unmatched_interval_orders marks OPEN/PARTIAL as EXPIRED."""
    interval_start = datetime(2026, 11, 21, 14, 0, tzinfo=timezone.utc)
    region = "SOUTH_WEST_FINLAND"

    p_id = uuid.uuid4()
    with get_db_session() as session:
        session.add(MarketParticipant(id=p_id, name="Test", region_id=region))
        session.add(Wallet(participant_id=p_id, balance_eur=Decimal("0.0")))
        session.add(
            Order(
                id=uuid.uuid4(),
                participant_id=p_id,
                region_id=region,
                interval_start=interval_start,
                side=OrderSide.SELL,
                initial_kwh=Decimal("4.0"),
                remaining_kwh=Decimal("2.0"),
                price_eur_kwh=Decimal("0.20"),
                status=OrderStatus.PARTIAL,
            )
        )
        session.commit()

    with get_db_session() as session:
        count = expire_unmatched_interval_orders(session, region, interval_start)
        session.commit()
        assert count == 1

    with get_db_session() as session:
        orders = session.query(Order).filter_by(interval_start=interval_start).all()
        assert len(orders) == 1
        assert orders[0].status == OrderStatus.EXPIRED
        assert orders[0].remaining_kwh == Decimal("2.0000")


def test_stale_device_price_rejected(clean_db):
    """Settlement rejects a sell offer whose price no longer matches active supplying devices."""
    interval_start = datetime(2026, 11, 21, 14, 15, tzinfo=timezone.utc)
    region = "SOUTH_WEST_FINLAND"

    buyer_id = uuid.uuid4()
    seller_id = uuid.uuid4()
    inst_id = uuid.uuid4()
    dev_id = uuid.uuid4()
    buy_order_id = uuid.uuid4()
    sell_order_id = uuid.uuid4()

    with get_db_session() as session:
        session.add(MarketParticipant(id=buyer_id, name="Buyer", region_id=region))
        session.add(Wallet(participant_id=buyer_id, balance_eur=Decimal("10.000000")))

        session.add(MarketParticipant(id=seller_id, name="Seller", region_id=region))
        session.add(Wallet(participant_id=seller_id, balance_eur=Decimal("0.000000")))
        session.add(Installation(id=inst_id, participant_id=seller_id, name="Solar"))
        # Device price changed to 0.30, while order snapshot was 0.20
        session.add(Device(
            id=dev_id,
            installation_id=inst_id,
            device_type=DeviceType.GENERATOR,
            name="Solar Gen",
            active=True,
            selling_price_eur_kwh=Decimal("0.300000"),
            production_max_kw=Decimal("10.0"),
        ))

        session.add(Order(
            id=buy_order_id,
            participant_id=buyer_id,
            region_id=region,
            interval_start=interval_start,
            side=OrderSide.BUY,
            initial_kwh=Decimal("2.0000"),
            remaining_kwh=Decimal("2.0000"),
            price_eur_kwh=None,
            status=OrderStatus.OPEN,
        ))
        session.add(Order(
            id=sell_order_id,
            participant_id=seller_id,
            region_id=region,
            interval_start=interval_start,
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
        buyer_id=buyer_id,
        seller_id=seller_id,
        region_id=region,
        interval_start=interval_start,
        kwh=Decimal("2.0000"),
        price_eur_kwh=Decimal("0.200000"),
        amount_eur=Decimal("0.400000"),
    )

    with get_db_session() as session:
        trades = settle_proposals(session, [proposal])
        session.commit()
    assert len(trades) == 0

    with get_db_session() as session:
        assert session.query(Trade).count() == 0
        assert session.get(Wallet, buyer_id).balance_eur == Decimal("10.000000")
