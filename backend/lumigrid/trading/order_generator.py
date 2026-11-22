"""Automatic order generation from participant positions."""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from sqlalchemy.orm import Session

from lumigrid.config import round_energy, round_money
from lumigrid.models import Order, OrderSide, OrderStatus
from lumigrid.trading.position_calculator import ParticipantPosition, ContributingSource

logger = logging.getLogger(__name__)


@dataclass
class ProposedOrder:
    participant_id: uuid.UUID
    region_id: str
    interval_start: datetime
    side: OrderSide
    quantity_kwh: Decimal
    price_eur_kwh: Optional[Decimal] = None


def calculate_weighted_price(sources: List[ContributingSource]) -> Optional[Decimal]:
    """Calculate the weighted average selling price for contributing devices."""
    if not sources:
        return None

    total_energy = Decimal("0.0000")
    total_cost = Decimal("0.000000")

    for src in sources:
        if src.energy_kwh > 0 and src.price_eur_kwh is not None:
            total_energy += src.energy_kwh
            total_cost += src.energy_kwh * src.price_eur_kwh

    if total_energy <= Decimal("0.0000"):
        return None

    weighted_price = total_cost / total_energy
    return round_money(weighted_price)


def generate_proposed_order(position: ParticipantPosition) -> Optional[ProposedOrder]:
    """Pure logic to convert a net position into a buy or sell order."""
    if not position.is_valid:
        logger.warning(
            "Skipping order generation for participant %s due to invalid position: %s",
            position.participant_id,
            position.validation_error,
        )
        return None

    # 1. Deficit -> Buy order
    if position.net_kwh < Decimal("0.0000"):
        if not position.buy_enabled:
            logger.info("Participant %s has deficit %s kWh but buy_enabled=False", position.participant_id, position.net_kwh)
            return None

        deficit = round_energy(abs(position.net_kwh))
        return ProposedOrder(
            participant_id=position.participant_id,
            region_id=position.region_id,
            interval_start=position.interval_start,
            side=OrderSide.BUY,
            quantity_kwh=deficit,
            price_eur_kwh=None,
        )

    # 2. Surplus -> Sell order
    elif position.net_kwh > Decimal("0.0000"):
        if not position.sell_enabled:
            logger.info("Participant %s has surplus %s kWh but sell_enabled=False", position.participant_id, position.net_kwh)
            return None

        price = calculate_weighted_price(position.contributing_sources)
        if price is None:
            logger.warning(
                "Participant %s has surplus %s kWh but no valid pricing sources found",
                position.participant_id,
                position.net_kwh,
            )
            return None

        surplus = round_energy(position.net_kwh)
        return ProposedOrder(
            participant_id=position.participant_id,
            region_id=position.region_id,
            interval_start=position.interval_start,
            side=OrderSide.SELL,
            quantity_kwh=surplus,
            price_eur_kwh=price,
        )

    # 3. Balanced -> No order
    return None


def persist_generated_orders(session: Session, proposed_orders: List[ProposedOrder]) -> List[Order]:
    """Persist generated orders into PostgreSQL with idempotency guarantees."""
    persisted: List[Order] = []

    for prop in proposed_orders:
        # Check if order already exists for (participant_id, side, interval_start)
        existing = (
            session.query(Order)
            .filter_by(
                participant_id=prop.participant_id,
                side=prop.side,
                interval_start=prop.interval_start,
            )
            .first()
        )

        if existing:
            logger.debug(
                "Order already exists for participant %s (%s, %s): %s",
                prop.participant_id,
                prop.side.value,
                prop.interval_start,
                existing.id,
            )
            persisted.append(existing)
        else:
            new_order = Order(
                id=uuid.uuid4(),
                participant_id=prop.participant_id,
                region_id=prop.region_id,
                interval_start=prop.interval_start,
                side=prop.side,
                initial_kwh=prop.quantity_kwh,
                remaining_kwh=prop.quantity_kwh,
                price_eur_kwh=prop.price_eur_kwh,
                status=OrderStatus.OPEN,
            )
            session.add(new_order)
            persisted.append(new_order)
            logger.info(
                "Created %s order for participant %s: %s kWh @ %s €/kWh",
                prop.side.value,
                prop.participant_id,
                prop.quantity_kwh,
                prop.price_eur_kwh,
            )

    session.flush()
    return persisted
