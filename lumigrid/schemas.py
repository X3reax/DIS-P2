"""Pydantic schemas for LumiGrid events, entities, and API responses."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, List
from pydantic import BaseModel, ConfigDict, Field

from lumigrid.models import DeviceType, OrderSide, OrderStatus, IntervalStatus


class ReadingEvent(BaseModel):
    """Kafka event schema for device meter readings."""
    event_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    device_id: uuid.UUID
    interval_start: datetime
    produced_kwh: Decimal = Field(default=Decimal("0.0000"), ge=0)
    consumed_kwh: Decimal = Field(default=Decimal("0.0000"), ge=0)
    discharged_kwh: Decimal = Field(default=Decimal("0.0000"), ge=0)
    stored_energy_kwh: Optional[Decimal] = Field(default=None, ge=0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DeviceSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    installation_id: uuid.UUID
    device_type: DeviceType
    name: str
    active: bool
    selling_price_eur_kwh: Optional[Decimal] = None
    production_max_kw: Optional[Decimal] = None
    capacity_max_kwh: Optional[Decimal] = None
    version: int


class InstallationSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    participant_id: uuid.UUID
    name: str
    capacity_max_kwh: Optional[Decimal] = None
    production_max_kw: Optional[Decimal] = None
    devices: List[DeviceSchema] = []


class WalletSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    participant_id: uuid.UUID
    balance_eur: Decimal
    sold_net_eur: Decimal
    paid_net_eur: Decimal


class MarketParticipantSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    region_id: str
    buy_enabled: bool
    sell_enabled: bool
    version: int
    wallet: Optional[WalletSchema] = None
    installations: List[InstallationSchema] = []


class OrderSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    participant_id: uuid.UUID
    region_id: str
    interval_start: datetime
    side: OrderSide
    initial_kwh: Decimal
    remaining_kwh: Decimal
    price_eur_kwh: Optional[Decimal] = None
    status: OrderStatus
    created_at: datetime


class WalletLedgerSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trade_id: uuid.UUID
    participant_id: uuid.UUID
    amount_eur: Decimal
    created_at: datetime


class TradeSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    buy_order_id: uuid.UUID
    sell_order_id: uuid.UUID
    region_id: str
    kwh: Decimal
    price_eur_kwh: Decimal
    amount_eur: Decimal
    executed_at: datetime


class IntervalRunSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    region_id: str
    interval_start: datetime
    status: IntervalStatus
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    last_error: Optional[str] = None


class RegionalSummarySchema(BaseModel):
    region_id: str
    latest_processed_interval: Optional[datetime] = None
    total_production_kwh: Decimal
    total_consumption_kwh: Decimal
    total_energy_traded_kwh: Decimal
    trade_count: int
    total_monetary_volume_eur: Decimal
    average_execution_price_eur_kwh: Optional[Decimal] = None
    unmatched_energy_kwh: Decimal
