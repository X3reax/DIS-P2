"""Atomic ACID financial settlement of energy trades."""

import logging
import time
import uuid
from decimal import Decimal
from typing import List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from lumigrid.config import round_energy, round_money
from lumigrid.models import (
    Device,
    DeviceType,
    Installation,
    MarketParticipant,
    Order,
    OrderStatus,
    Trade,
    Wallet,
    WalletLedger,
)
from lumigrid.trading.matching_engine import MatchProposal

logger = logging.getLogger(__name__)

MAX_RETRIES = 5
INITIAL_BACKOFF = 0.05  # 50 ms


class SettlementError(Exception):
    """Base exception for settlement failures."""
    pass


def is_retryable_db_error(e: Exception) -> bool:
    """Check if exception is a deadlock or serialization conflict."""
    if isinstance(e, (OperationalError, DBAPIError)):
        orig = getattr(e, "orig", None)
        pgcode = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
        # 40001: serialization_failure, 40P01: deadlock_detected
        if pgcode in ("40001", "40P01"):
            return True
        err_msg = str(e).lower()
        if "deadlock detected" in err_msg or "could not serialize" in err_msg:
            return True
    return False


def settle_single_trade(
    session: Session,
    proposal: MatchProposal,
) -> Optional[Trade]:
    """Execute a single trade atomically inside a PostgreSQL transaction.

    Steps:
    1. Lock orders in deterministic order (ascending order ID).
    2. Lock participants in deterministic order (ascending participant ID).
    3. Lock wallets in deterministic order (ascending participant ID).
    4. Verify buyer and seller permissions.
    5. Verify order remaining quantities.
    6. Compute maximum affordable quantity based on locked buyer wallet balance.
    7. Execute trade, update orders, update wallets, insert ledger entries.
    """
    buyer_id = proposal.buyer_id
    seller_id = proposal.seller_id
    buy_order_id = proposal.buy_order_id
    sell_order_id = proposal.sell_order_id

    # 1. Lock orders in deterministic order to avoid deadlock
    first_order_id, second_order_id = sorted([buy_order_id, sell_order_id])

    stmt_order1 = select(Order).where(Order.id == first_order_id).with_for_update()
    stmt_order2 = select(Order).where(Order.id == second_order_id).with_for_update()

    order_map = {}
    o1 = session.scalar(stmt_order1)
    o2 = session.scalar(stmt_order2)
    if o1:
        order_map[o1.id] = o1
    if o2:
        order_map[o2.id] = o2

    buy_order = order_map.get(buy_order_id)
    sell_order = order_map.get(sell_order_id)

    if not buy_order or not sell_order:
        logger.warning("One or both orders not found: buy=%s, sell=%s", buy_order_id, sell_order_id)
        return None

    if buy_order.status not in (OrderStatus.OPEN, OrderStatus.PARTIAL):
        logger.info("Buy order %s not open/partial (status=%s)", buy_order.id, buy_order.status)
        return None

    if sell_order.status not in (OrderStatus.OPEN, OrderStatus.PARTIAL):
        logger.info("Sell order %s not open/partial (status=%s)", sell_order.id, sell_order.status)
        return None

    # Available remaining quantities
    if buy_order.remaining_kwh <= Decimal("0.0000") or sell_order.remaining_kwh <= Decimal("0.0000"):
        logger.info("Insufficient remaining quantity: buy=%s, sell=%s", buy_order.remaining_kwh, sell_order.remaining_kwh)
        return None

    # 2. Lock participants and wallets in ascending participant ID order
    first_p_id, second_p_id = sorted([buyer_id, seller_id])

    stmt_p1 = select(MarketParticipant).where(MarketParticipant.id == first_p_id).with_for_update()
    stmt_p2 = select(MarketParticipant).where(MarketParticipant.id == second_p_id).with_for_update()

    p_map = {}
    p1 = session.scalar(stmt_p1)
    p2 = session.scalar(stmt_p2)
    if p1:
        p_map[p1.id] = p1
    if p2:
        p_map[p2.id] = p2

    buyer = p_map.get(buyer_id)
    seller = p_map.get(seller_id)

    if not buyer or not seller:
        logger.warning("Buyer or seller participant record missing: buyer=%s, seller=%s", buyer_id, seller_id)
        return None

    if not buyer.buy_enabled:
        logger.warning("Buyer %s trading permissions disabled (buy_enabled=False)", buyer_id)
        return None

    if not seller.sell_enabled:
        logger.warning("Seller %s trading permissions disabled (sell_enabled=False)", seller_id)
        return None

    # Recheck seller's supplying devices and price snapshot when devices are registered
    supply_devices = list(
        session.scalars(
            select(Device)
            .join(Installation, Device.installation_id == Installation.id)
            .where(
                Installation.participant_id == seller_id,
                Device.device_type.in_([DeviceType.GENERATOR, DeviceType.BATTERY]),
            )
        ).all()
    )
    if supply_devices:
        active_priced = [
            d for d in supply_devices if d.active and d.selling_price_eur_kwh is not None
        ]
        if not active_priced:
            logger.warning(
                "Seller %s has no active priced supplying devices; rejecting stale offer %s",
                seller_id,
                sell_order_id,
            )
            return None
        prices = [round_money(d.selling_price_eur_kwh) for d in active_priced]
        if round_money(proposal.price_eur_kwh) < min(prices) or round_money(proposal.price_eur_kwh) > max(prices):
            logger.warning(
                "Offer price %s for sell order %s is outside current active device price range %s..%s; rejecting stale offer",
                proposal.price_eur_kwh,
                sell_order_id,
                min(prices),
                max(prices),
            )
            return None

    # 3. Lock wallets in ascending participant ID order
    stmt_w1 = select(Wallet).where(Wallet.participant_id == first_p_id).with_for_update()
    stmt_w2 = select(Wallet).where(Wallet.participant_id == second_p_id).with_for_update()

    w_map = {}
    w1 = session.scalar(stmt_w1)
    w2 = session.scalar(stmt_w2)
    if w1:
        w_map[w1.participant_id] = w1
    if w2:
        w_map[w2.participant_id] = w2

    buyer_wallet = w_map.get(buyer_id)
    seller_wallet = w_map.get(seller_id)

    if not buyer_wallet or not seller_wallet:
        logger.warning("Buyer or seller wallet missing: buyer=%s, seller=%s", buyer_id, seller_id)
        return None

    # 4. Check price consistency
    price = sell_order.price_eur_kwh
    if price is None or price <= Decimal("0.000000"):
        logger.warning("Sell order %s has invalid price %s", sell_order.id, price)
        return None

    # 5. Determine actual execution quantity
    max_kwh = min(proposal.kwh, buy_order.remaining_kwh, sell_order.remaining_kwh)
    if max_kwh <= Decimal("0.0000"):
        return None

    # 6. Affordability check based on buyer locked balance
    if buyer_wallet.balance_eur <= Decimal("0.000000"):
        logger.info("Buyer %s has zero or negative balance %s", buyer_id, buyer_wallet.balance_eur)
        return None

    max_affordable_kwh = round_energy(buyer_wallet.balance_eur / price)
    actual_kwh = min(max_kwh, max_affordable_kwh)
    actual_kwh = round_energy(actual_kwh)

    if actual_kwh <= Decimal("0.0000"):
        logger.info("Buyer %s cannot afford minimum energy unit at price %s", buyer_id, price)
        return None

    actual_amount = round_money(actual_kwh * price)

    # Adjust down if rounding caused amount to slightly exceed balance
    while actual_amount > buyer_wallet.balance_eur and actual_kwh > Decimal("0.0000"):
        actual_kwh = round_energy(actual_kwh - Decimal("0.0001"))
        actual_amount = round_money(actual_kwh * price)

    if actual_kwh <= Decimal("0.0000"):
        return None

    # 7. Apply financial balance updates
    buyer_wallet.balance_eur = round_money(buyer_wallet.balance_eur - actual_amount)
    buyer_wallet.paid_net_eur = round_money(buyer_wallet.paid_net_eur + actual_amount)

    seller_wallet.balance_eur = round_money(seller_wallet.balance_eur + actual_amount)
    seller_wallet.sold_net_eur = round_money(seller_wallet.sold_net_eur + actual_amount)

    # 8. Update order quantities and statuses
    buy_order.remaining_kwh = round_energy(buy_order.remaining_kwh - actual_kwh)
    if buy_order.remaining_kwh <= Decimal("0.0000"):
        buy_order.status = OrderStatus.FILLED
    else:
        buy_order.status = OrderStatus.PARTIAL

    sell_order.remaining_kwh = round_energy(sell_order.remaining_kwh - actual_kwh)
    if sell_order.remaining_kwh <= Decimal("0.0000"):
        sell_order.status = OrderStatus.FILLED
    else:
        sell_order.status = OrderStatus.PARTIAL

    # 9. Create Trade
    trade = Trade(
        id=uuid.uuid4(),
        buy_order_id=buy_order.id,
        sell_order_id=sell_order.id,
        region_id=proposal.region_id,
        kwh=actual_kwh,
        price_eur_kwh=price,
        amount_eur=actual_amount,
    )
    session.add(trade)
    session.flush()

    # 10. Create auditable Ledger entries (buyer debit, seller credit)
    debit_entry = WalletLedger(
        id=uuid.uuid4(),
        trade_id=trade.id,
        participant_id=buyer_id,
        amount_eur=-actual_amount,  # negative debit
    )
    credit_entry = WalletLedger(
        id=uuid.uuid4(),
        trade_id=trade.id,
        participant_id=seller_id,
        amount_eur=actual_amount,  # positive credit
    )
    session.add(debit_entry)
    session.add(credit_entry)

    logger.info(
        "Settled Trade %s: %s kWh @ %s €/kWh = €%s (Buyer %s -> Seller %s)",
        trade.id,
        actual_kwh,
        price,
        actual_amount,
        buyer_id,
        seller_id,
    )
    return trade


def execute_settlement_with_retry(
    session: Session,
    proposal: MatchProposal,
) -> Optional[Trade]:
    """Execute settlement inside a transaction with bounded retries on serialization/deadlock."""
    backoff = INITIAL_BACKOFF
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with session.begin_nested():
                trade = settle_single_trade(session, proposal)
                return trade
        except Exception as e:
            if is_retryable_db_error(e) and attempt < MAX_RETRIES:
                logger.warning(
                    "Settlement attempt %d failed due to transient DB error: %s. Retrying in %.3fs...",
                    attempt,
                    e,
                    backoff,
                )
                time.sleep(backoff)
                backoff *= 2
            else:
                logger.error("Settlement failed on attempt %d: %s", attempt, e)
                raise
    return None


def settle_proposals(
    session: Session,
    proposals: List[MatchProposal],
) -> List[Trade]:
    """Settle a list of proposed matches in sequence, committing each successful trade."""
    settled_trades: List[Trade] = []
    for prop in proposals:
        try:
            trade = execute_settlement_with_retry(session, prop)
            if trade:
                settled_trades.append(trade)
                session.commit()
            else:
                session.rollback()
        except Exception as e:
            session.rollback()
            logger.error("Failed to settle proposal between %s and %s: %s", prop.buy_order_id, prop.sell_order_id, e)
    return settled_trades


def expire_unmatched_interval_orders(session: Session, region_id: str, interval_start) -> int:
    """Mark remaining open or partial orders for an interval as EXPIRED."""
    unmatched_orders = (
        session.query(Order)
        .filter(
            Order.region_id == region_id,
            Order.interval_start == interval_start,
            Order.status.in_([OrderStatus.OPEN, OrderStatus.PARTIAL]),
        )
        .all()
    )

    count = 0
    for order in unmatched_orders:
        order.status = OrderStatus.EXPIRED
        count += 1

    session.flush()
    logger.info("Marked %d unmatched orders as EXPIRED for interval %s", count, interval_start)
    return count
