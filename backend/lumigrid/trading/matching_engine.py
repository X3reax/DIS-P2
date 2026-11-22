"""Deterministic regional order matching algorithm."""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from lumigrid.config import round_energy, round_money
from lumigrid.models import OrderSide, OrderStatus

logger = logging.getLogger(__name__)


@dataclass
class MatchableOrder:
    id: uuid.UUID
    participant_id: uuid.UUID
    region_id: str
    interval_start: datetime
    side: OrderSide
    remaining_kwh: Decimal
    price_eur_kwh: Optional[Decimal]
    created_at: datetime
    status: OrderStatus = OrderStatus.OPEN


@dataclass
class MatchProposal:
    buy_order_id: uuid.UUID
    sell_order_id: uuid.UUID
    buyer_id: uuid.UUID
    seller_id: uuid.UUID
    region_id: str
    interval_start: datetime
    kwh: Decimal
    price_eur_kwh: Decimal
    amount_eur: Decimal


def match_orders(
    buy_orders: List[MatchableOrder],
    sell_orders: List[MatchableOrder],
    buyer_balances: Optional[Dict[uuid.UUID, Decimal]] = None,
    max_buyer_price: Optional[Decimal] = None,
) -> List[MatchProposal]:
    """Pure deterministic matching algorithm for a single region and interval.

    Rules:
    1. Region and interval must match.
    2. Sells sorted by ascending price, then created_at, then id.
    3. Buys processed by created_at, then id.
    4. Execution price is seller's price.
    5. No self-trading.
    6. Partial fills supported.
    7. Affordability checked if buyer_balances provided.
    """
    matches: List[MatchProposal] = []

    if not buy_orders or not sell_orders:
        return matches

    # Filter to active/open orders with remaining quantity
    active_buys = [b for b in buy_orders if b.remaining_kwh > Decimal("0.0000")]
    active_sells = [s for s in sell_orders if s.remaining_kwh > Decimal("0.0000") and s.price_eur_kwh is not None]

    # Sort sells: ascending price -> created_at -> id
    sorted_sells = sorted(
        active_sells,
        key=lambda s: (s.price_eur_kwh, s.created_at, str(s.id)),
    )

    # Sort buys: created_at -> id
    sorted_buys = sorted(
        active_buys,
        key=lambda b: (b.created_at, str(b.id)),
    )

    # Track buyer balances if provided
    current_balances: Dict[uuid.UUID, Decimal] = {}
    if buyer_balances is not None:
        current_balances = {k: Decimal(str(v)) for k, v in buyer_balances.items()}

    for buy in sorted_buys:
        if buy.remaining_kwh <= Decimal("0.0000"):
            continue

        for sell in sorted_sells:
            if sell.remaining_kwh <= Decimal("0.0000"):
                continue

            # Region check
            if buy.region_id != sell.region_id or buy.interval_start != sell.interval_start:
                continue

            # Rule: Never match a participant with themselves
            if buy.participant_id == sell.participant_id:
                continue

            # Optional buyer price ceiling check
            if max_buyer_price is not None and sell.price_eur_kwh > max_buyer_price:
                continue

            # Potential match quantity
            match_kwh = min(buy.remaining_kwh, sell.remaining_kwh)
            price = sell.price_eur_kwh

            # Buyer affordability check
            if buyer_balances is not None:
                buyer_bal = current_balances.get(buy.participant_id, Decimal("0.000000"))
                if buyer_bal <= Decimal("0.000000"):
                    # Buyer has no funds left
                    break

                # Max affordable kWh: floor(buyer_bal / price)
                max_affordable_kwh = round_energy(buyer_bal / price)
                if max_affordable_kwh <= Decimal("0.0000"):
                    # Cannot afford even minimum energy unit at this price
                    break

                match_kwh = min(match_kwh, max_affordable_kwh)

            if match_kwh <= Decimal("0.0000"):
                continue

            match_kwh = round_energy(match_kwh)
            amount = round_money(match_kwh * price)

            # Re-verify affordability with rounded monetary amount
            if buyer_balances is not None:
                buyer_bal = current_balances.get(buy.participant_id, Decimal("0.000000"))
                while amount > buyer_bal and match_kwh > Decimal("0.0000"):
                    match_kwh = round_energy(match_kwh - Decimal("0.0001"))
                    amount = round_money(match_kwh * price)

                if match_kwh <= Decimal("0.0000"):
                    break

                current_balances[buy.participant_id] = round_money(buyer_bal - amount)

            proposal = MatchProposal(
                buy_order_id=buy.id,
                sell_order_id=sell.id,
                buyer_id=buy.participant_id,
                seller_id=sell.participant_id,
                region_id=buy.region_id,
                interval_start=buy.interval_start,
                kwh=match_kwh,
                price_eur_kwh=price,
                amount_eur=amount,
            )
            matches.append(proposal)

            # Update remaining quantities
            buy.remaining_kwh = round_energy(buy.remaining_kwh - match_kwh)
            sell.remaining_kwh = round_energy(sell.remaining_kwh - match_kwh)

            if sell.remaining_kwh <= Decimal("0.0000"):
                sell.status = OrderStatus.FILLED
            else:
                sell.status = OrderStatus.PARTIAL

            if buy.remaining_kwh <= Decimal("0.0000"):
                buy.status = OrderStatus.FILLED
                break
            else:
                buy.status = OrderStatus.PARTIAL

    return matches
