"""Regional FastAPI service for LumiGrid live OLTP operations and telemetry."""

import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from lumigrid.api.queries import (
    compute_participant_dashboard,
    compute_participant_summary,
    compute_region_summary,
    get_anonymized_participant_trades,
)
from lumigrid.config import get_settings
from lumigrid.database import get_db, get_readings_db
from lumigrid.models import (
    Device,
    DeviceType,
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
    WalletMonthlyReset,
)
from lumigrid.schemas import (
    AnonymizedTradeSchema,
    DeviceCreateRequest,
    DeviceSchema,
    DeviceUpdateRequest,
    IntervalRunSchema,
    MarketParticipantSchema,
    OrderSchema,
    ParticipantCreateRequest,
    ParticipantDashboardSchema,
    ParticipantSummarySchema,
    ParticipantUpdateRequest,
    RegionalSummarySchema,
    TradeSchema,
    WalletLedgerSchema,
    WalletMonthlyResetSchema,
    WalletSchema,
)
from lumigrid.trading.wallet_reset import (
    classify_settlement,
    next_month_start_utc,
    reset_due_wallets,
)

logger = logging.getLogger("regional_api")

app = FastAPI(
    title="LumiGrid Regional API",
    description="Regional OLTP service managing participants, devices, wallets, orders, trades, and telemetry.",
    version="0.2.0",
)


def _recalculate_installation_totals(installation: Installation) -> None:
    """Recompute installation aggregate capacity_max_kwh and production_max_kw from its devices."""
    total_prod = sum(
        (d.production_max_kw or Decimal("0.0000"))
        for d in installation.devices
        if d.device_type == DeviceType.GENERATOR and d.production_max_kw is not None
    )
    total_cap = sum(
        (d.capacity_max_kwh or Decimal("0.0000"))
        for d in installation.devices
        if d.device_type == DeviceType.BATTERY and d.capacity_max_kwh is not None
    )
    installation.production_max_kw = total_prod if total_prod > 0 else None
    installation.capacity_max_kwh = total_cap if total_cap > 0 else None


@app.get("/health", status_code=status.HTTP_200_OK)
def health_check(
    db: Session = Depends(get_db),
    readings_db: Session = Depends(get_readings_db),
):
    """Check connectivity to regional PostgreSQL and TimescaleDB."""
    settings = get_settings()
    try:
        db.execute(select(1)).scalar()
        readings_db.execute(select(1)).scalar()

        participant_count = db.scalar(select(func.count(MarketParticipant.id))) or 0
        total_devices = db.scalar(select(func.count(Device.id))) or 0
        active_devices = db.scalar(select(func.count(Device.id)).where(Device.active == True)) or 0

        return {
            "status": "healthy",
            "region_id": settings.region_id,
            "postgres": "connected",
            "timescaledb": "connected",
            "participant_count": int(participant_count),
            "active_devices": int(active_devices),
            "total_devices": int(total_devices),
            "timestamp": datetime.now(timezone.utc).isoformat(),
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
    return list(db.scalars(query).all())


@app.post("/v1/participants", response_model=MarketParticipantSchema, status_code=status.HTTP_201_CREATED)
def create_participant(
    payload: ParticipantCreateRequest,
    db: Session = Depends(get_db),
):
    """Create a MarketParticipant with a Wallet, default Installation, and default consumption METER."""
    p_id = payload.id or uuid.uuid4()
    if db.get(MarketParticipant, p_id):
        raise HTTPException(status_code=409, detail="Participant already exists")

    participant = MarketParticipant(
        id=p_id,
        name=payload.name,
        email=payload.email,
        region_id=payload.region_id,
        buy_enabled=True,
        sell_enabled=True,
    )
    wallet = Wallet(
        participant_id=p_id,
        balance_eur=payload.initial_balance_eur,
        sold_net_eur=Decimal("0.000000"),
        paid_net_eur=Decimal("0.000000"),
    )
    inst = Installation(
        id=uuid.uuid4(),
        participant_id=p_id,
        name=f"{payload.name} Installation",
    )
    meter = Device(
        id=uuid.uuid4(),
        installation_id=inst.id,
        device_type=DeviceType.METER,
        name="Main Consumption Meter",
        device_model="LumiMeter S1",
        serial_number=f"#{str(p_id)[:8].upper()}",
        active=True,
    )
    inst.devices.append(meter)
    participant.wallet = wallet
    participant.installations.append(inst)

    db.add(participant)
    db.commit()
    db.refresh(participant)
    return participant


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


@app.patch("/v1/participants/{participant_id}", response_model=MarketParticipantSchema)
def update_participant(
    participant_id: uuid.UUID,
    payload: ParticipantUpdateRequest,
    db: Session = Depends(get_db),
):
    """Update participant profile or buy/sell flags with optimistic concurrency control."""
    participant = db.get(MarketParticipant, participant_id)
    if not participant:
        raise HTTPException(status_code=404, detail="Participant not found")

    if payload.version is not None and participant.version != payload.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Version conflict: expected {participant.version}, got {payload.version}. Please reload.",
        )

    if payload.name is not None:
        participant.name = payload.name
    if payload.email is not None:
        participant.email = payload.email
    if payload.buy_enabled is not None:
        participant.buy_enabled = payload.buy_enabled
    if payload.sell_enabled is not None:
        participant.sell_enabled = payload.sell_enabled

    participant.version += 1
    db.commit()
    db.refresh(participant)
    return participant


@app.delete("/v1/participants/{participant_id}", status_code=status.HTTP_200_OK)
def delete_or_anonymize_participant(
    participant_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    """GDPR deletion: delete if no financial records exist, otherwise anonymize while preserving accounting history."""
    participant = db.get(MarketParticipant, participant_id)
    if not participant:
        raise HTTPException(status_code=404, detail="Participant not found")

    has_orders = db.scalar(select(func.count(Order.id)).where(Order.participant_id == participant_id)) or 0
    has_ledger = db.scalar(select(func.count(WalletLedger.id)).where(WalletLedger.participant_id == participant_id)) or 0

    if has_orders > 0 or has_ledger > 0:
        participant.name = "Anonymized Participant"
        participant.email = None
        participant.buy_enabled = False
        participant.sell_enabled = False
        participant.version += 1
        for inst in participant.installations:
            for dev in inst.devices:
                dev.active = False
                dev.version += 1
        db.commit()
        return {"status": "anonymized", "participant_id": str(participant_id)}

    db.delete(participant)
    db.commit()
    return {"status": "deleted", "participant_id": str(participant_id)}


@app.get("/v1/participants/{participant_id}/wallet", response_model=WalletSchema)
def get_participant_wallet(
    participant_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    """Get participant wallet balance, net totals, and monthly reset metadata."""
    resets = reset_due_wallets(db, participant_id=participant_id)
    if resets:
        db.commit()

    wallet = db.get(Wallet, participant_id)
    if not wallet:
        raise HTTPException(status_code=404, detail="Wallet not found for participant")

    schema = WalletSchema.model_validate(wallet)
    schema.next_reset_at = next_month_start_utc(wallet.billing_period_start)
    schema.projected_settlement_type = classify_settlement(wallet.balance_eur)
    return schema


@app.get("/v1/participants/{participant_id}/wallet/resets", response_model=List[WalletMonthlyResetSchema])
def get_participant_wallet_resets(
    participant_id: uuid.UUID,
    limit: int = Query(24, ge=1, le=120),
    db: Session = Depends(get_db),
):
    """Get historical monthly wallet resets (refund/invoice snapshots)."""
    stmt = (
        select(WalletMonthlyReset)
        .where(WalletMonthlyReset.participant_id == participant_id)
        .order_by(WalletMonthlyReset.billing_period_start.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt).all())


@app.get("/v1/participants/{participant_id}/wallet/ledger", response_model=List[WalletLedgerSchema])
def get_participant_wallet_ledger(
    participant_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Get participant's immutable wallet ledger entries."""
    stmt = (
        select(WalletLedger)
        .where(WalletLedger.participant_id == participant_id)
        .order_by(WalletLedger.created_at.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt).all())


@app.get("/v1/participants/{participant_id}/devices", response_model=List[DeviceSchema])
def list_participant_devices(
    participant_id: uuid.UUID,
    db: Session = Depends(get_db),
    readings_db: Session = Depends(get_readings_db),
):
    """List all devices owned by a participant, enriched with latest battery SoC."""
    participant = db.get(MarketParticipant, participant_id)
    if not participant:
        raise HTTPException(status_code=404, detail="Participant not found")

    devices: List[Device] = []
    for inst in participant.installations:
        devices.extend(inst.devices)

    result: List[DeviceSchema] = []
    for d in devices:
        schema = DeviceSchema.model_validate(d)
        if d.device_type == DeviceType.BATTERY:
            latest_soc = readings_db.scalar(
                select(Reading.stored_energy_kwh)
                .where(Reading.device_id == d.id, Reading.stored_energy_kwh.is_not(None))
                .order_by(Reading.interval_start.desc())
                .limit(1)
            )
            schema.stored_energy_kwh = latest_soc
        result.append(schema)
    return result


@app.post("/v1/participants/{participant_id}/devices", response_model=DeviceSchema, status_code=status.HTTP_201_CREATED)
def register_participant_device(
    participant_id: uuid.UUID,
    payload: DeviceCreateRequest,
    db: Session = Depends(get_db),
):
    """Register a new GENERATOR or BATTERY device under the participant's installation."""
    participant = db.get(MarketParticipant, participant_id)
    if not participant:
        raise HTTPException(status_code=404, detail="Participant not found")

    if payload.device_type == DeviceType.METER:
        raise HTTPException(status_code=400, detail="Consumption METER devices cannot be registered manually")

    if payload.device_type == DeviceType.GENERATOR and payload.energy_source is None:
        raise HTTPException(status_code=400, detail="energy_source is required for GENERATOR devices")

    if payload.device_type == DeviceType.BATTERY and payload.capacity_max_kwh is None:
        raise HTTPException(status_code=400, detail="capacity_max_kwh is required for BATTERY devices")

    if participant.installations:
        inst = participant.installations[0]
    else:
        inst = Installation(
            id=uuid.uuid4(),
            participant_id=participant.id,
            name=f"{participant.name} Installation",
        )
        db.add(inst)
        db.flush()

    dev = Device(
        id=uuid.uuid4(),
        installation_id=inst.id,
        device_type=payload.device_type,
        energy_source=payload.energy_source if payload.device_type == DeviceType.GENERATOR else None,
        name=payload.name,
        device_model=payload.device_model,
        serial_number=payload.serial_number,
        active=payload.active,
        selling_price_eur_kwh=payload.selling_price_eur_kwh,
        production_max_kw=payload.production_max_kw if payload.device_type == DeviceType.GENERATOR else None,
        capacity_max_kwh=payload.capacity_max_kwh if payload.device_type == DeviceType.BATTERY else None,
    )
    db.add(dev)
    db.flush()
    db.refresh(inst)
    _recalculate_installation_totals(inst)
    inst.version += 1

    db.commit()
    db.refresh(dev)
    return DeviceSchema.model_validate(dev)


@app.patch("/v1/participants/{participant_id}/devices/{device_id}", response_model=DeviceSchema)
def update_participant_device(
    participant_id: uuid.UUID,
    device_id: uuid.UUID,
    payload: DeviceUpdateRequest,
    db: Session = Depends(get_db),
):
    """Update device name, active status, or selling price with optimistic concurrency control."""
    dev = db.get(Device, device_id)
    if not dev or dev.installation.participant_id != participant_id:
        raise HTTPException(status_code=404, detail="Device not found for participant")

    if dev.version != payload.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Version conflict: expected {dev.version}, got {payload.version}. Please reload.",
        )

    if payload.name is not None:
        dev.name = payload.name
    if payload.active is not None:
        dev.active = payload.active
    if payload.selling_price_eur_kwh is not None:
        dev.selling_price_eur_kwh = payload.selling_price_eur_kwh
    if payload.device_model is not None:
        dev.device_model = payload.device_model
    if payload.serial_number is not None:
        dev.serial_number = payload.serial_number
    if payload.production_max_kw is not None and dev.device_type == DeviceType.GENERATOR:
        dev.production_max_kw = payload.production_max_kw
    if payload.capacity_max_kwh is not None and dev.device_type == DeviceType.BATTERY:
        dev.capacity_max_kwh = payload.capacity_max_kwh

    dev.version += 1
    _recalculate_installation_totals(dev.installation)
    dev.installation.version += 1

    db.commit()
    db.refresh(dev)
    return DeviceSchema.model_validate(dev)


@app.delete("/v1/participants/{participant_id}/devices/{device_id}", status_code=status.HTTP_200_OK)
def delete_participant_device(
    participant_id: uuid.UUID,
    device_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    """Delete a GENERATOR or BATTERY device (METER devices cannot be removed)."""
    dev = db.get(Device, device_id)
    if not dev or dev.installation.participant_id != participant_id:
        raise HTTPException(status_code=404, detail="Device not found for participant")

    if dev.device_type == DeviceType.METER:
        raise HTTPException(status_code=400, detail="Primary consumption METER cannot be deleted")

    inst = dev.installation
    db.delete(dev)
    db.flush()
    db.refresh(inst)
    _recalculate_installation_totals(inst)
    inst.version += 1
    db.commit()
    return {"status": "deleted", "device_id": str(device_id)}


@app.get("/v1/participants/{participant_id}/dashboard", response_model=ParticipantDashboardSchema)
def get_participant_dashboard(
    participant_id: uuid.UUID,
    db: Session = Depends(get_db),
    readings_db: Session = Depends(get_readings_db),
):
    """Get live participant telemetry, curves, battery state, and today's earnings."""
    resets = reset_due_wallets(db, participant_id=participant_id)
    if resets:
        db.commit()

    participant = db.get(MarketParticipant, participant_id)
    if not participant:
        raise HTTPException(status_code=404, detail="Participant not found")
    return compute_participant_dashboard(participant, db, readings_db)


@app.get("/v1/participants/{participant_id}/summary", response_model=ParticipantSummarySchema)
def get_participant_summary(
    participant_id: uuid.UUID,
    period: str = Query("7d", pattern="^(24h|7d|30d|all)$"),
    db: Session = Depends(get_db),
    readings_db: Session = Depends(get_readings_db),
):
    """Get participant activity and anonymized regional market summary."""
    participant = db.get(MarketParticipant, participant_id)
    if not participant:
        raise HTTPException(status_code=404, detail="Participant not found")
    return compute_participant_summary(participant, period, db, readings_db)


@app.get("/v1/participants/{participant_id}/trades", response_model=List[AnonymizedTradeSchema])
def list_participant_anonymized_trades(
    participant_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """List participant's own trades without revealing the counterpart's identity."""
    if not db.get(MarketParticipant, participant_id):
        raise HTTPException(status_code=404, detail="Participant not found")
    return get_anonymized_participant_trades(participant_id, db, limit=limit)


@app.get("/v1/orders", response_model=List[OrderSchema])
def list_orders(
    region_id: Optional[str] = Query(None, description="Filter by region ID"),
    participant_id: Optional[uuid.UUID] = Query(None, description="Filter by participant ID"),
    interval_start: Optional[datetime] = Query(None, description="Filter by interval start"),
    status: Optional[OrderStatus] = Query(None, description="Filter by order status"),
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    """List orders with optional filtering."""
    query = select(Order).order_by(Order.created_at.desc()).limit(limit)
    if region_id:
        query = query.where(Order.region_id == region_id)
    if participant_id:
        query = query.where(Order.participant_id == participant_id)
    if interval_start:
        query = query.where(Order.interval_start == interval_start)
    if status:
        query = query.where(Order.status == status)

    return list(db.scalars(query).all())


@app.get("/v1/trades", response_model=List[TradeSchema])
def list_trades(
    region_id: Optional[str] = Query(None, description="Filter by region ID"),
    interval_start: Optional[datetime] = Query(None, description="Filter by interval start"),
    participant_id: Optional[uuid.UUID] = Query(None, description="Filter by buyer or seller participant ID"),
    include_participants: bool = Query(False, description="Include buyer/seller names (admin use)"),
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    """List executed trades with optional filtering."""
    if not include_participants:
        query = select(Trade).order_by(Trade.executed_at.desc()).limit(limit)
        if region_id:
            query = query.where(Trade.region_id == region_id)
        if participant_id:
            query = query.join(Order, (Trade.buy_order_id == Order.id) | (Trade.sell_order_id == Order.id)).where(
                Order.participant_id == participant_id
            )
        if interval_start:
            query = query.join(Order, Trade.buy_order_id == Order.id).where(Order.interval_start == interval_start)
        return list(db.scalars(query).all())

    buy_ord = aliased(Order)
    sell_ord = aliased(Order)
    buyer_p = aliased(MarketParticipant)
    seller_p = aliased(MarketParticipant)

    stmt = (
        select(Trade, buyer_p.id, buyer_p.name, seller_p.id, seller_p.name)
        .join(buy_ord, Trade.buy_order_id == buy_ord.id)
        .join(buyer_p, buy_ord.participant_id == buyer_p.id)
        .join(sell_ord, Trade.sell_order_id == sell_ord.id)
        .join(seller_p, sell_ord.participant_id == seller_p.id)
        .order_by(Trade.executed_at.desc())
        .limit(limit)
    )
    if region_id:
        stmt = stmt.where(Trade.region_id == region_id)
    if participant_id:
        stmt = stmt.where((buyer_p.id == participant_id) | (seller_p.id == participant_id))
    if interval_start:
        stmt = stmt.where(buy_ord.interval_start == interval_start)

    rows = db.execute(stmt).all()
    return [
        TradeSchema(
            id=t.id,
            buy_order_id=t.buy_order_id,
            sell_order_id=t.sell_order_id,
            region_id=t.region_id,
            kwh=t.kwh,
            price_eur_kwh=t.price_eur_kwh,
            amount_eur=t.amount_eur,
            executed_at=t.executed_at,
            buyer_id=b_id,
            buyer_name=b_name,
            seller_id=s_id,
            seller_name=s_name,
        )
        for t, b_id, b_name, s_id, s_name in rows
    ]


@app.get("/v1/intervals", response_model=List[IntervalRunSchema])
def list_intervals(
    region_id: Optional[str] = Query(None, description="Filter by region ID"),
    status: Optional[IntervalStatus] = Query(None, description="Filter by interval run status"),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """List interval runs and their processing status."""
    query = select(IntervalRun).order_by(IntervalRun.interval_start.desc()).limit(limit)
    if region_id:
        query = query.where(IntervalRun.region_id == region_id)
    if status:
        query = query.where(IntervalRun.status == status)
    return list(db.scalars(query).all())


@app.get("/v1/regions/{region_id}/summary", response_model=RegionalSummarySchema)
def get_regional_summary(
    region_id: str,
    db: Session = Depends(get_db),
    readings_db: Session = Depends(get_readings_db),
):
    """Get aggregated regional statistics for the trading engine."""
    return compute_region_summary(region_id, db, readings_db)
