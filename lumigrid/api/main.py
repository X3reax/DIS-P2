"""FastAPI inspection service for LumiGrid distributed electricity trading engine."""

import logging
import uuid
from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumigrid.config import get_settings, round_energy, round_money
from lumigrid.database import get_db, get_readings_db
from lumigrid.models import (
    Device,
    Installation,
    IntervalRun,
    IntervalStatus,
    MarketParticipant,
    Order,
    OrderStatus,
    Reading,
    Trade,
    Wallet,
    WalletLedger,
)
from lumigrid.schemas import (
    IntervalRunSchema,
    MarketParticipantSchema,
    OrderSchema,
    RegionalSummarySchema,
    TradeSchema,
    WalletLedgerSchema,
    WalletSchema,
)

logger = logging.getLogger("api")

app = FastAPI(
    title="LumiGrid Inspection API",
    description="Read-only REST interface for inspecting LumiGrid trading state, orders, trades, and wallets.",
    version="0.1.0",
)


@app.get("/health", status_code=status.HTTP_200_OK)
def health_check(
    db: Session = Depends(get_db),
    readings_db: Session = Depends(get_readings_db),
):
    """Check connectivity to PostgreSQL and TimescaleDB."""
    try:
        db.execute(select(1)).scalar()
        readings_db.execute(select(1)).scalar()
        return {
            "status": "healthy",
            "postgres": "connected",
            "timescaledb": "connected",
            "timestamp": datetime.utcnow().isoformat(),
        }
    except Exception as e:
        logger.error("Health check failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database connectivity check failed: {e}",
        )


@app.get("/v1/participants", response_model=List[MarketParticipantSchema])
def list_participants(
    region_id: Optional[str] = Query(None, description="Filter by region ID"),
    db: Session = Depends(get_db),
):
    """List market participants and their device installations."""
    query = select(MarketParticipant)
    if region_id:
        query = query.where(MarketParticipant.region_id == region_id)
    participants = db.scalars(query).all()
    return participants


@app.get("/v1/participants/{participant_id}", response_model=MarketParticipantSchema)
def get_participant(
    participant_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    """Get single market participant details."""
    participant = db.get(MarketParticipant, participant_id)
    if not participant:
        raise HTTPException(status_code=404, detail="Participant not found")
    return participant


@app.get("/v1/participants/{participant_id}/wallet", response_model=WalletSchema)
def get_participant_wallet(
    participant_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    """Get participant wallet balance and net totals."""
    wallet = db.get(Wallet, participant_id)
    if not wallet:
        raise HTTPException(status_code=404, detail="Wallet not found for participant")
    return wallet


@app.get("/v1/orders", response_model=List[OrderSchema])
def list_orders(
    region_id: Optional[str] = Query(None, description="Filter by region ID"),
    participant_id: Optional[uuid.UUID] = Query(None, description="Filter by participant ID"),
    interval_start: Optional[datetime] = Query(None, description="Filter by interval start"),
    status: Optional[OrderStatus] = Query(None, description="Filter by order status"),
    db: Session = Depends(get_db),
):
    """List orders with optional filtering."""
    query = select(Order).order_by(Order.created_at.desc())
    if region_id:
        query = query.where(Order.region_id == region_id)
    if participant_id:
        query = query.where(Order.participant_id == participant_id)
    if interval_start:
        query = query.where(Order.interval_start == interval_start)
    if status:
        query = query.where(Order.status == status)

    orders = db.scalars(query).all()
    return orders


@app.get("/v1/trades", response_model=List[TradeSchema])
def list_trades(
    region_id: Optional[str] = Query(None, description="Filter by region ID"),
    interval_start: Optional[datetime] = Query(None, description="Filter by interval start"),
    participant_id: Optional[uuid.UUID] = Query(None, description="Filter by buyer or seller participant ID"),
    db: Session = Depends(get_db),
):
    """List executed trades with optional filtering."""
    query = select(Trade).order_by(Trade.executed_at.desc())
    if region_id:
        query = query.where(Trade.region_id == region_id)
    if participant_id:
        # Join on Buy Order or Sell Order
        query = query.join(Order, (Trade.buy_order_id == Order.id) | (Trade.sell_order_id == Order.id)).where(
            Order.participant_id == participant_id
        )
    if interval_start:
        query = query.join(Order, Trade.buy_order_id == Order.id).where(Order.interval_start == interval_start)

    trades = db.scalars(query).all()
    return trades


@app.get("/v1/intervals", response_model=List[IntervalRunSchema])
def list_intervals(
    region_id: Optional[str] = Query(None, description="Filter by region ID"),
    status: Optional[IntervalStatus] = Query(None, description="Filter by interval run status"),
    db: Session = Depends(get_db),
):
    """List interval runs and their processing status."""
    query = select(IntervalRun).order_by(IntervalRun.interval_start.desc())
    if region_id:
        query = query.where(IntervalRun.region_id == region_id)
    if status:
        query = query.where(IntervalRun.status == status)

    intervals = db.scalars(query).all()
    return intervals


@app.get("/v1/regions/{region_id}/summary", response_model=RegionalSummarySchema)
def get_regional_summary(
    region_id: str,
    db: Session = Depends(get_db),
    readings_db: Session = Depends(get_readings_db),
):
    """Get aggregated regional statistics for the trading engine."""
    # 1. Latest completed interval
    latest_interval_stmt = (
        select(IntervalRun.interval_start)
        .where(
            IntervalRun.region_id == region_id,
            IntervalRun.status == IntervalStatus.COMPLETED,
        )
        .order_by(IntervalRun.interval_start.desc())
        .limit(1)
    )
    latest_interval = db.scalar(latest_interval_stmt)

    # 2. Trades aggregation
    trades_stmt = (
        select(
            func.coalesce(func.sum(Trade.kwh), Decimal("0.0000")),
            func.count(Trade.id),
            func.coalesce(func.sum(Trade.amount_eur), Decimal("0.000000")),
        )
        .where(Trade.region_id == region_id)
    )
    total_traded_kwh, trade_count, total_volume_eur = db.execute(trades_stmt).one()

    # Average price
    avg_price = None
    if total_traded_kwh > Decimal("0.0000"):
        avg_price = round_money(total_volume_eur / total_traded_kwh)

    # 3. Unmatched energy from orders (EXPIRED or PARTIAL with remaining_kwh)
    unmatched_stmt = (
        select(func.coalesce(func.sum(Order.remaining_kwh), Decimal("0.0000")))
        .where(
            Order.region_id == region_id,
            Order.status.in_([OrderStatus.EXPIRED, OrderStatus.PARTIAL]),
        )
    )
    unmatched_energy = db.scalar(unmatched_stmt) or Decimal("0.0000")

    # 4. Total production and consumption from TimescaleDB readings for active devices in this region
    dev_stmt = (
        select(Device.id)
        .join(Installation, Device.installation_id == Installation.id)
        .join(MarketParticipant, Installation.participant_id == MarketParticipant.id)
        .where(MarketParticipant.region_id == region_id)
    )
    reg_device_ids = list(db.scalars(dev_stmt).all())

    total_prod = Decimal("0.0000")
    total_cons = Decimal("0.0000")

    if reg_device_ids:
        r_stmt = (
            select(
                func.coalesce(func.sum(Reading.produced_kwh + Reading.discharged_kwh), Decimal("0.0000")),
                func.coalesce(func.sum(Reading.consumed_kwh), Decimal("0.0000")),
            )
            .where(Reading.device_id.in_(reg_device_ids))
        )
        total_prod, total_cons = readings_db.execute(r_stmt).one()

    return RegionalSummarySchema(
        region_id=region_id,
        latest_processed_interval=latest_interval,
        total_production_kwh=round_energy(total_prod),
        total_consumption_kwh=round_energy(total_cons),
        total_energy_traded_kwh=round_energy(total_traded_kwh),
        trade_count=trade_count,
        total_monetary_volume_eur=round_money(total_volume_eur),
        average_execution_price_eur_kwh=avg_price,
        unmatched_energy_kwh=round_energy(unmatched_energy),
    )


if __name__ == "__main__":
    import uvicorn
    settings = get_settings()
    uvicorn.run("lumigrid.api.main:app", host=settings.api_host, port=settings.api_port, reload=False)
