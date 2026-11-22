"""Monthly wallet reset logic (resets to €0.00 on the 1st of each UTC month)."""

import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumigrid.config import round_money
from lumigrid.models import (
    MarketParticipant,
    SettlementType,
    Wallet,
    WalletMonthlyReset,
    utc_now,
)

logger = logging.getLogger(__name__)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def month_start_utc(dt: datetime) -> datetime:
    """Return the 1st of the UTC month at 00:00:00Z for the given datetime."""
    utc_dt = _ensure_utc(dt)
    return utc_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def next_month_start_utc(dt: datetime) -> datetime:
    """Return the 1st of the next UTC month at 00:00:00Z."""
    cur = month_start_utc(dt)
    if cur.month == 12:
        return cur.replace(year=cur.year + 1, month=1)
    return cur.replace(month=cur.month + 1)


def classify_settlement(balance_eur: Decimal) -> SettlementType:
    """Classify monthly closing balance: positive -> REFUND, negative -> INVOICE, zero -> ZERO."""
    bal = round_money(Decimal(balance_eur))
    if bal > Decimal("0.000000"):
        return SettlementType.REFUND
    if bal < Decimal("0.000000"):
        return SettlementType.INVOICE
    return SettlementType.ZERO


def reset_due_wallets(
    session: Session,
    region_id: Optional[str] = None,
    participant_id: Optional[uuid.UUID] = None,
    as_of: Optional[datetime] = None,
) -> List[WalletMonthlyReset]:
    """Reset any wallets whose billing_period_start precedes the current UTC month's 1st day.

    Locks due wallets in ascending participant_id order, records an immutable
    WalletMonthlyReset snapshot (with REFUND/INVOICE/ZERO), and resets balance_eur,
    sold_net_eur, and paid_net_eur to €0.00.
    """
    now_dt = _ensure_utc(as_of) if as_of is not None else utc_now()
    target_period_start = month_start_utc(now_dt)

    stmt = select(Wallet).order_by(Wallet.participant_id.asc()).with_for_update()
    if region_id is not None:
        stmt = stmt.join(MarketParticipant, Wallet.participant_id == MarketParticipant.id).where(
            MarketParticipant.region_id == region_id
        )
    if participant_id is not None:
        stmt = stmt.where(Wallet.participant_id == participant_id)

    wallets = list(session.scalars(stmt).all())
    created_resets: List[WalletMonthlyReset] = []

    for wallet in wallets:
        w_period = _ensure_utc(wallet.billing_period_start)
        if w_period >= target_period_start:
            continue

        closing_bal = round_money(Decimal(wallet.balance_eur))
        closing_sold = round_money(Decimal(wallet.sold_net_eur))
        closing_paid = round_money(Decimal(wallet.paid_net_eur))
        s_type = classify_settlement(closing_bal)

        existing = session.scalar(
            select(WalletMonthlyReset).where(
                WalletMonthlyReset.participant_id == wallet.participant_id,
                WalletMonthlyReset.billing_period_start == w_period,
            )
        )
        if not existing:
            reset_row = WalletMonthlyReset(
                id=uuid.uuid4(),
                participant_id=wallet.participant_id,
                billing_period_start=w_period,
                billing_period_end=target_period_start,
                closing_balance_eur=closing_bal,
                closing_sold_net_eur=closing_sold,
                closing_paid_net_eur=closing_paid,
                settlement_type=s_type,
                reset_at=now_dt,
            )
            session.add(reset_row)
            created_resets.append(reset_row)

        wallet.last_settlement_balance_eur = closing_bal
        wallet.last_settlement_type = s_type
        wallet.last_reset_at = now_dt
        wallet.billing_period_start = target_period_start
        wallet.balance_eur = Decimal("0.000000")
        wallet.sold_net_eur = Decimal("0.000000")
        wallet.paid_net_eur = Decimal("0.000000")

        logger.info(
            "Monthly wallet reset for participant %s (period %s -> %s): closing €%s (%s)",
            wallet.participant_id,
            w_period.date().isoformat(),
            target_period_start.date().isoformat(),
            closing_bal,
            s_type.value,
        )

    if created_resets:
        session.flush()

    return created_resets
