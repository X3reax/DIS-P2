"""Administrator, audit log, and Analysis Layer schemas."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field

from lumigrid.models import EnergySource, IntervalStatus, UserRole


class RegionMetricsSchema(BaseModel):
    region_id: str
    online: bool
    latest_processed_interval: Optional[datetime] = None
    total_production_kwh: Decimal = Decimal("0.0000")
    total_consumption_kwh: Decimal = Decimal("0.0000")
    total_energy_traded_kwh: Decimal = Decimal("0.0000")
    trade_count: int = 0
    total_monetary_volume_eur: Decimal = Decimal("0.000000")
    average_execution_price_eur_kwh: Optional[Decimal] = None
    unmatched_energy_kwh: Decimal = Decimal("0.0000")
    active_devices: int = 0
    total_devices: int = 0
    participant_count: int = 0
    latest_production_kw: Decimal = Decimal("0.0000")
    latest_consumption_kw: Decimal = Decimal("0.0000")
    surplus_deficit_kw: Decimal = Decimal("0.0000")
    sparkline_production_kw: List[float] = []
    sparkline_consumption_kw: List[float] = []


class AdminOverviewSchema(BaseModel):
    systems_online: int
    total_systems: int
    total_consumption_kw: Decimal
    total_production_kw: Decimal
    sparkline_consumption_kw: List[float] = []
    sparkline_production_kw: List[float] = []
    regions: List[RegionMetricsSchema] = []


class AdminUserCreateRequest(BaseModel):
    legal_full_name: str = Field(..., min_length=1, max_length=255)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=4, max_length=255)
    role: UserRole
    region_id: Optional[str] = None
    admin_level: Optional[int] = Field(default=None, ge=1, le=5)
    initial_balance_eur: Decimal = Field(default=Decimal("0.000000"), ge=0)


class AdminUserViewSchema(BaseModel):
    id: uuid.UUID
    legal_full_name: str
    email: str
    role: UserRole
    region_id: Optional[str] = None
    admin_level: Optional[int] = None
    buy_enabled: Optional[bool] = None
    sell_enabled: Optional[bool] = None
    device_count: int = 0
    participant_version: Optional[int] = None
    user_version: int = 1
    created_at: Optional[datetime] = None


class PermissionUpdateRequest(BaseModel):
    buy_enabled: Optional[bool] = None
    sell_enabled: Optional[bool] = None
    reason: str = Field(..., min_length=3, max_length=500)
    version: int = Field(..., ge=1)


class AdminLevelUpdateRequest(BaseModel):
    admin_level: int = Field(..., ge=1, le=5)
    reason: str = Field(..., min_length=3, max_length=500)


class AdminActionSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    action: str
    reason: str
    minimum_required_level: int


class AdminActionCreateRequest(BaseModel):
    action: str = Field(..., min_length=2, max_length=128)
    reason: str = Field(..., min_length=3, max_length=500)
    minimum_required_level: int = Field(..., ge=1, le=5)


class AdminActionUpdateRequest(BaseModel):
    reason: Optional[str] = Field(default=None, min_length=3, max_length=500)
    minimum_required_level: Optional[int] = Field(default=None, ge=1, le=5)


class AuditLogSchema(BaseModel):
    admin_id: uuid.UUID
    admin_name: str
    admin_email: str
    admin_level: int
    action_id: uuid.UUID
    action_name: str
    ts: datetime
    target_user_id: Optional[uuid.UUID] = None
    target_region_id: Optional[str] = None
    reason: Optional[str] = None
    details: Optional[str] = None


class EnergySourceMixItem(BaseModel):
    source: str
    device_count: int
    total_capacity_kw: Decimal


class PriceAlertItem(BaseModel):
    region_id: str
    participant_id: uuid.UUID
    participant_name: str
    alert_type: str
    detail: str
    price_eur_kwh: Optional[Decimal] = None
    regional_avg_eur_kwh: Optional[Decimal] = None


class IntervalHealthItem(BaseModel):
    region_id: str
    interval_start: datetime
    status: IntervalStatus
    completed_at: Optional[datetime] = None
    last_error: Optional[str] = None


class RegionPriceSeries(BaseModel):
    region_id: str
    points: List[Dict[str, object]] = []


class AnalysisOverviewSchema(BaseModel):
    period: str
    regions: List[RegionMetricsSchema] = []
    price_comparison: List[RegionPriceSeries] = []
    energy_source_mix: List[EnergySourceMixItem] = []
    price_alerts: List[PriceAlertItem] = []
    recent_intervals: List[IntervalHealthItem] = []
