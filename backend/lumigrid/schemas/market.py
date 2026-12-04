"""Regional market, device, wallet, dashboard, and summary schemas."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field

from lumigrid.models import (
    DeviceType,
    EnergySource,
    IntervalStatus,
    OrderSide,
    OrderStatus,
    SettlementType,
)


class DeviceSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    installation_id: uuid.UUID
    device_type: DeviceType
    energy_source: Optional[EnergySource] = None
    name: str
    device_model: Optional[str] = None
    serial_number: Optional[str] = None
    active: bool
    selling_price_eur_kwh: Optional[Decimal] = None
    production_max_kw: Optional[Decimal] = None
    capacity_max_kwh: Optional[Decimal] = None
    stored_energy_kwh: Optional[Decimal] = None
    version: int


class DeviceCreateRequest(BaseModel):
    device_type: DeviceType
    name: str = Field(..., min_length=1, max_length=255)
    energy_source: Optional[EnergySource] = None
    device_model: Optional[str] = Field(default=None, max_length=255)
    serial_number: Optional[str] = Field(default=None, max_length=128)
    production_max_kw: Optional[Decimal] = Field(default=None, ge=0)
    capacity_max_kwh: Optional[Decimal] = Field(default=None, gt=0)
    selling_price_eur_kwh: Decimal = Field(..., ge=0)
    active: bool = True


class DeviceUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    active: Optional[bool] = None
    selling_price_eur_kwh: Optional[Decimal] = Field(default=None, ge=0)
    device_model: Optional[str] = Field(default=None, max_length=255)
    serial_number: Optional[str] = Field(default=None, max_length=128)
    production_max_kw: Optional[Decimal] = Field(default=None, ge=0)
    capacity_max_kwh: Optional[Decimal] = Field(default=None, gt=0)
    version: int = Field(..., ge=1)


class InstallationSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    participant_id: uuid.UUID
    name: str
    capacity_max_kwh: Optional[Decimal] = None
    production_max_kw: Optional[Decimal] = None
    version: int = 1
    devices: List[DeviceSchema] = []


class WalletSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    participant_id: uuid.UUID
    balance_eur: Decimal
    sold_net_eur: Decimal
    paid_net_eur: Decimal
    billing_period_start: Optional[datetime] = None
    next_reset_at: Optional[datetime] = None
    projected_settlement_type: Optional[SettlementType] = None
    last_reset_at: Optional[datetime] = None
    last_settlement_balance_eur: Optional[Decimal] = None
    last_settlement_type: Optional[SettlementType] = None


class WalletMonthlyResetSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    participant_id: uuid.UUID
    billing_period_start: datetime
    billing_period_end: datetime
    closing_balance_eur: Decimal
    closing_sold_net_eur: Decimal
    closing_paid_net_eur: Decimal
    settlement_type: SettlementType
    reset_at: datetime


class MarketParticipantSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: Optional[str] = None
    region_id: str
    buy_enabled: bool
    sell_enabled: bool
    version: int
    wallet: Optional[WalletSchema] = None
    installations: List[InstallationSchema] = []


class ParticipantCreateRequest(BaseModel):
    id: Optional[uuid.UUID] = None
    name: str = Field(..., min_length=1, max_length=255)
    email: Optional[str] = Field(default=None, max_length=255)
    region_id: str = Field(..., min_length=2, max_length=64)
    initial_balance_eur: Decimal = Field(default=Decimal("0.000000"), ge=0)


class ParticipantUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    email: Optional[str] = Field(default=None, max_length=255)
    buy_enabled: Optional[bool] = None
    sell_enabled: Optional[bool] = None
    version: Optional[int] = Field(default=None, ge=1)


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
    buyer_id: Optional[uuid.UUID] = None
    buyer_name: Optional[str] = None
    seller_id: Optional[uuid.UUID] = None
    seller_name: Optional[str] = None


class AnonymizedTradeSchema(BaseModel):
    """Trade view for Market Participants with counterpart identity stripped."""

    id: uuid.UUID
    side: OrderSide
    kwh: Decimal
    price_eur_kwh: Decimal
    amount_eur: Decimal
    executed_at: datetime
    interval_start: Optional[datetime] = None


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
    active_devices: int = 0
    total_devices: int = 0
    participant_count: int = 0
    latest_production_kw: Decimal = Decimal("0.0000")
    latest_consumption_kw: Decimal = Decimal("0.0000")
    surplus_deficit_kw: Decimal = Decimal("0.0000")
    sparkline_production_kw: List[float] = []
    sparkline_consumption_kw: List[float] = []


class DashboardSeriesPoint(BaseModel):
    interval_start: datetime
    label: str
    production_kw: float
    consumption_kw: float


class ConsumptionSourceBreakdown(BaseModel):
    generator_direct_kwh: Decimal
    battery_kwh: Decimal
    unmatched_kwh: Decimal = Decimal("0.0000")
    unmatched_pct: int = 0
    market_bought_kwh: Decimal
    generator_pct: int
    battery_pct: int
    market_pct: int


class BatteryStorageStatus(BaseModel):
    has_battery: bool
    stored_kwh: Decimal
    capacity_max_kwh: Decimal
    percentage: int


class DashboardEarningsToday(BaseModel):
    sold_eur: Decimal
    paid_eur: Decimal
    net_eur: Decimal
    wallet_balance_eur: Decimal
    balance_start_of_day_eur: Decimal
    billing_period_start: Optional[datetime] = None
    next_reset_at: Optional[datetime] = None
    projected_settlement_type: Optional[SettlementType] = None
    last_settlement_balance_eur: Optional[Decimal] = None
    last_settlement_type: Optional[SettlementType] = None


class ParticipantDashboardSchema(BaseModel):
    participant_id: uuid.UUID
    name: str
    region_id: str
    buy_enabled: bool
    sell_enabled: bool
    last_update: Optional[datetime] = None
    latest_production_kw: Decimal
    latest_consumption_kw: Decimal
    latest_surplus_sold_kw: Decimal
    sparkline_production: List[float] = []
    sparkline_consumption: List[float] = []
    sparkline_surplus: List[float] = []
    today_series: List[DashboardSeriesPoint] = []
    consumption_sources: ConsumptionSourceBreakdown
    battery_storage: BatteryStorageStatus
    earnings_today: DashboardEarningsToday


class ActivitySummarySchema(BaseModel):
    produced_kwh: Decimal
    consumed_kwh: Decimal
    sold_kwh: Decimal
    sold_eur: Decimal
    bought_kwh: Decimal
    bought_eur: Decimal
    net_earnings_eur: Decimal
    co2_avoided_kg: Decimal


class PriceTrendPoint(BaseModel):
    label: str
    avg_price_eur_kwh: float


class RegionalMarketSummarySchema(BaseModel):
    region_id: str
    avg_price_eur_kwh: Optional[Decimal] = None
    highest_price_eur_kwh: Optional[Decimal] = None
    highest_date: Optional[str] = None
    lowest_price_eur_kwh: Optional[Decimal] = None
    lowest_date: Optional[str] = None
    energy_traded_kwh: Decimal
    trade_count: int
    price_trend: List[PriceTrendPoint] = []


class ParticipantSummarySchema(BaseModel):
    participant_id: uuid.UUID
    period: str
    period_label: str
    my_selling_price_eur_kwh: Optional[Decimal] = None
    my_activity: ActivitySummarySchema
    regional_market: RegionalMarketSummarySchema
