"""Unit tests for deterministic order matching algorithm."""

import uuid
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import pytest

from lumigrid.models import OrderSide, OrderStatus
from lumigrid.trading.matching_engine import MatchableOrder, match_orders


@pytest.fixture
def base_interval():
    return datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)


def test_reference_scenario_abc(base_interval):
    """Verify Section 13 mandatory reference scenario:
    Sell B: 2 kWh @ €0.20
    Sell A: 4 kWh @ €0.24
    Buy C: 5 kWh (Wallet: €5.00)

    Expected matches:
    Trade 1: B & C, 2 kWh @ €0.20 = €0.40
    Trade 2: A & C, 3 kWh @ €0.24 = €0.72

    Expected result:
    5 kWh traded, C pays €1.12, B gets €0.40, A gets €0.72, A retains 1 kWh.
    """
    p_a = uuid.uuid4()
    p_b = uuid.uuid4()
    p_c = uuid.uuid4()

    now = datetime.now(timezone.utc)

    order_b = MatchableOrder(
        id=uuid.uuid4(),
        participant_id=p_b,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        side=OrderSide.SELL,
        remaining_kwh=Decimal("2.0000"),
        price_eur_kwh=Decimal("0.200000"),
        created_at=now,
    )

    order_a = MatchableOrder(
        id=uuid.uuid4(),
        participant_id=p_a,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        side=OrderSide.SELL,
        remaining_kwh=Decimal("4.0000"),
        price_eur_kwh=Decimal("0.240000"),
        created_at=now + timedelta(seconds=1),
    )

    order_c = MatchableOrder(
        id=uuid.uuid4(),
        participant_id=p_c,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        side=OrderSide.BUY,
        remaining_kwh=Decimal("5.0000"),
        price_eur_kwh=None,
        created_at=now + timedelta(seconds=2),
    )

    buyer_wallets = {p_c: Decimal("5.000000")}

    matches = match_orders(
        buy_orders=[order_c],
        sell_orders=[order_a, order_b],  # Pass in reverse order to ensure sorting works
        buyer_balances=buyer_wallets,
    )

    assert len(matches) == 2

    # Match 1: B & C
    m1 = matches[0]
    assert m1.seller_id == p_b
    assert m1.buyer_id == p_c
    assert m1.kwh == Decimal("2.0000")
    assert m1.price_eur_kwh == Decimal("0.200000")
    assert m1.amount_eur == Decimal("0.400000")

    # Match 2: A & C
    m2 = matches[1]
    assert m2.seller_id == p_a
    assert m2.buyer_id == p_c
    assert m2.kwh == Decimal("3.0000")
    assert m2.price_eur_kwh == Decimal("0.240000")
    assert m2.amount_eur == Decimal("0.720000")

    # Final order states
    assert order_b.remaining_kwh == Decimal("0.0000")
    assert order_b.status == OrderStatus.FILLED

    assert order_c.remaining_kwh == Decimal("0.0000")
    assert order_c.status == OrderStatus.FILLED

    assert order_a.remaining_kwh == Decimal("1.0000")
    assert order_a.status == OrderStatus.PARTIAL


def test_no_self_trading(base_interval):
    """A participant must never match against their own orders."""
    p_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    sell_order = MatchableOrder(
        id=uuid.uuid4(),
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        side=OrderSide.SELL,
        remaining_kwh=Decimal("3.0000"),
        price_eur_kwh=Decimal("0.200000"),
        created_at=now,
    )

    buy_order = MatchableOrder(
        id=uuid.uuid4(),
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        side=OrderSide.BUY,
        remaining_kwh=Decimal("3.0000"),
        price_eur_kwh=None,
        created_at=now + timedelta(seconds=1),
    )

    matches = match_orders(
        buy_orders=[buy_order],
        sell_orders=[sell_order],
        buyer_balances={p_id: Decimal("100.0")},
    )

    assert len(matches) == 0
    assert buy_order.remaining_kwh == Decimal("3.0000")
    assert sell_order.remaining_kwh == Decimal("3.0000")


def test_cross_region_isolation(base_interval):
    """Orders from different regions must not match."""
    p_buyer = uuid.uuid4()
    p_seller = uuid.uuid4()
    now = datetime.now(timezone.utc)

    sell_north = MatchableOrder(
        id=uuid.uuid4(),
        participant_id=p_seller,
        region_id="NORTH_FINLAND",
        interval_start=base_interval,
        side=OrderSide.SELL,
        remaining_kwh=Decimal("5.0000"),
        price_eur_kwh=Decimal("0.150000"),
        created_at=now,
    )

    buy_south = MatchableOrder(
        id=uuid.uuid4(),
        participant_id=p_buyer,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        side=OrderSide.BUY,
        remaining_kwh=Decimal("5.0000"),
        price_eur_kwh=None,
        created_at=now,
    )

    matches = match_orders(
        buy_orders=[buy_south],
        sell_orders=[sell_north],
        buyer_balances={p_buyer: Decimal("50.0")},
    )

    assert len(matches) == 0


def test_buyer_insufficient_funds_affordable_partial_fill(base_interval):
    """Buyer has only €0.50, but wants 5 kWh @ €0.20 (€1.00 total).
    Can only afford floor(0.50 / 0.20) = 2.5 kWh = €0.50.
    """
    p_buyer = uuid.uuid4()
    p_seller = uuid.uuid4()
    now = datetime.now(timezone.utc)

    sell_order = MatchableOrder(
        id=uuid.uuid4(),
        participant_id=p_seller,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        side=OrderSide.SELL,
        remaining_kwh=Decimal("5.0000"),
        price_eur_kwh=Decimal("0.200000"),
        created_at=now,
    )

    buy_order = MatchableOrder(
        id=uuid.uuid4(),
        participant_id=p_buyer,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        side=OrderSide.BUY,
        remaining_kwh=Decimal("5.0000"),
        price_eur_kwh=None,
        created_at=now,
    )

    matches = match_orders(
        buy_orders=[buy_order],
        sell_orders=[sell_order],
        buyer_balances={p_buyer: Decimal("0.500000")},
    )

    assert len(matches) == 1
    match = matches[0]
    assert match.kwh == Decimal("2.5000")
    assert match.amount_eur == Decimal("0.500000")
    assert buy_order.remaining_kwh == Decimal("2.5000")
    assert buy_order.status == OrderStatus.PARTIAL
    assert sell_order.remaining_kwh == Decimal("2.5000")
    assert sell_order.status == OrderStatus.PARTIAL
