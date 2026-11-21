"""Unit tests for automatic order generation."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
import pytest

from lumigrid.models import DeviceType, OrderSide
from lumigrid.trading.position_calculator import ParticipantPosition, ContributingSource
from lumigrid.trading.order_generator import (
    calculate_weighted_price,
    generate_proposed_order,
)


@pytest.fixture
def base_interval():
    return datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)


def test_weighted_price_calculation():
    """Verify weighted average price calculation:
    Solar: 3 kWh @ 0.24
    Battery: 1 kWh @ 0.20
    Weighted: (3 * 0.24 + 1 * 0.20) / 4 = 0.92 / 4 = 0.23
    """
    sources = [
        ContributingSource(
            device_id=uuid.uuid4(),
            device_type=DeviceType.GENERATOR,
            energy_kwh=Decimal("3.0"),
            price_eur_kwh=Decimal("0.24"),
        ),
        ContributingSource(
            device_id=uuid.uuid4(),
            device_type=DeviceType.BATTERY,
            energy_kwh=Decimal("1.0"),
            price_eur_kwh=Decimal("0.20"),
        ),
    ]

    price = calculate_weighted_price(sources)
    assert price == Decimal("0.230000")


def test_generate_buy_order(base_interval):
    """Deficit of 5 kWh produces buy order with None price."""
    p_id = uuid.uuid4()
    pos = ParticipantPosition(
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        net_kwh=Decimal("-5.0000"),
    )

    order = generate_proposed_order(pos)
    assert order is not None
    assert order.side == OrderSide.BUY
    assert order.quantity_kwh == Decimal("5.0000")
    assert order.price_eur_kwh is None


def test_generate_sell_order(base_interval):
    """Surplus of 4 kWh produces sell order with weighted price."""
    p_id = uuid.uuid4()
    gen_id = uuid.uuid4()
    pos = ParticipantPosition(
        participant_id=p_id,
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        net_kwh=Decimal("4.0000"),
        contributing_sources=[
            ContributingSource(
                device_id=gen_id,
                device_type=DeviceType.GENERATOR,
                energy_kwh=Decimal("6.0"),
                price_eur_kwh=Decimal("0.24"),
            )
        ],
    )

    order = generate_proposed_order(pos)
    assert order is not None
    assert order.side == OrderSide.SELL
    assert order.quantity_kwh == Decimal("4.0000")
    assert order.price_eur_kwh == Decimal("0.240000")


def test_disabled_buying(base_interval):
    """Participant with buy_enabled=False produces no buy order."""
    pos = ParticipantPosition(
        participant_id=uuid.uuid4(),
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=False,
        sell_enabled=True,
        net_kwh=Decimal("-5.0000"),
    )

    order = generate_proposed_order(pos)
    assert order is None


def test_disabled_selling(base_interval):
    """Participant with sell_enabled=False produces no sell order."""
    pos = ParticipantPosition(
        participant_id=uuid.uuid4(),
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=False,
        net_kwh=Decimal("4.0000"),
        contributing_sources=[
            ContributingSource(
                device_id=uuid.uuid4(),
                device_type=DeviceType.GENERATOR,
                energy_kwh=Decimal("4.0"),
                price_eur_kwh=Decimal("0.20"),
            )
        ],
    )

    order = generate_proposed_order(pos)
    assert order is None


def test_balanced_produces_no_order(base_interval):
    """Net zero produces no order."""
    pos = ParticipantPosition(
        participant_id=uuid.uuid4(),
        region_id="SOUTH_WEST_FINLAND",
        interval_start=base_interval,
        buy_enabled=True,
        sell_enabled=True,
        net_kwh=Decimal("0.0000"),
    )

    order = generate_proposed_order(pos)
    assert order is None
