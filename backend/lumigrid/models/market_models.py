"""SQLAlchemy ORM models for the Regional Market PostgreSQL database."""

import enum
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SQLEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def current_month_start_utc() -> datetime:
    now = utc_now()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


class Base(DeclarativeBase):
    pass


class DeviceType(str, enum.Enum):
    METER = "METER"
    GENERATOR = "GENERATOR"
    BATTERY = "BATTERY"


class EnergySource(str, enum.Enum):
    SOLAR_PANEL = "SOLAR_PANEL"
    WIND_TURBINE = "WIND_TURBINE"
    HYDRO_DAM = "HYDRO_DAM"
    NUCLEAR_PLANT = "NUCLEAR_PLANT"
    OTHER = "OTHER"


class OrderSide(str, enum.Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(str, enum.Enum):
    OPEN = "OPEN"
    PARTIAL = "PARTIAL"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class IntervalStatus(str, enum.Enum):
    OPEN = "OPEN"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class SettlementType(str, enum.Enum):
    REFUND = "REFUND"
    INVOICE = "INVOICE"
    ZERO = "ZERO"


class MarketParticipant(Base):
    __tablename__ = "market_participant"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    region_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    buy_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sell_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    # Relationships
    installations: Mapped[List["Installation"]] = relationship(
        "Installation", back_populates="participant", cascade="all, delete-orphan"
    )
    wallet: Mapped[Optional["Wallet"]] = relationship(
        "Wallet", back_populates="participant", uselist=False, cascade="all, delete-orphan"
    )
    orders: Mapped[List["Order"]] = relationship("Order", back_populates="participant")
    ledger_entries: Mapped[List["WalletLedger"]] = relationship("WalletLedger", back_populates="participant")


class Installation(Base):
    __tablename__ = "installation"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("market_participant.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    capacity_max_kwh: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)
    production_max_kw: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "capacity_max_kwh IS NULL OR capacity_max_kwh >= 0",
            name="chk_installation_capacity_non_negative",
        ),
        CheckConstraint(
            "production_max_kw IS NULL OR production_max_kw >= 0",
            name="chk_installation_production_non_negative",
        ),
    )

    # Relationships
    participant: Mapped["MarketParticipant"] = relationship("MarketParticipant", back_populates="installations")
    devices: Mapped[List["Device"]] = relationship("Device", back_populates="installation", cascade="all, delete-orphan")


class Device(Base):
    __tablename__ = "device"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    installation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("installation.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    device_type: Mapped[DeviceType] = mapped_column(SQLEnum(DeviceType, name="device_type_enum"), nullable=False)
    energy_source: Mapped[Optional[EnergySource]] = mapped_column(
        SQLEnum(EnergySource, name="energy_source_enum"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    device_model: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    serial_number: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    selling_price_eur_kwh: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6), nullable=True)
    production_max_kw: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)
    capacity_max_kwh: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "selling_price_eur_kwh IS NULL OR selling_price_eur_kwh >= 0",
            name="chk_device_price_non_negative",
        ),
        CheckConstraint(
            "production_max_kw IS NULL OR production_max_kw >= 0",
            name="chk_device_production_non_negative",
        ),
        CheckConstraint(
            "capacity_max_kwh IS NULL OR capacity_max_kwh >= 0",
            name="chk_device_capacity_non_negative",
        ),
    )

    # Relationships
    installation: Mapped["Installation"] = relationship("Installation", back_populates="devices")


class Wallet(Base):
    __tablename__ = "wallet"

    participant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("market_participant.id", ondelete="CASCADE"),
        primary_key=True,
    )
    balance_eur: Mapped[Decimal] = mapped_column(
        Numeric(14, 6),
        default=Decimal("0.000000"),
        nullable=False,
    )
    sold_net_eur: Mapped[Decimal] = mapped_column(
        Numeric(14, 6),
        default=Decimal("0.000000"),
        nullable=False,
    )
    paid_net_eur: Mapped[Decimal] = mapped_column(
        Numeric(14, 6),
        default=Decimal("0.000000"),
        nullable=False,
    )
    billing_period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=current_month_start_utc,
        nullable=False,
    )
    last_reset_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_settlement_balance_eur: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(14, 6),
        nullable=True,
    )
    last_settlement_type: Mapped[Optional[SettlementType]] = mapped_column(
        SQLEnum(SettlementType, name="settlement_type_enum"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint("sold_net_eur >= 0", name="chk_wallet_sold_non_negative"),
        CheckConstraint("paid_net_eur >= 0", name="chk_wallet_paid_non_negative"),
    )

    participant: Mapped["MarketParticipant"] = relationship("MarketParticipant", back_populates="wallet")


class WalletMonthlyReset(Base):
    __tablename__ = "wallet_monthly_resets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("market_participant.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    billing_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    billing_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closing_balance_eur: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    closing_sold_net_eur: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    closing_paid_net_eur: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    settlement_type: Mapped[SettlementType] = mapped_column(
        SQLEnum(SettlementType, name="settlement_type_enum"),
        nullable=False,
    )
    reset_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("participant_id", "billing_period_start", name="uq_wallet_reset_participant_period"),
    )


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("market_participant.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    region_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    interval_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    side: Mapped[OrderSide] = mapped_column(SQLEnum(OrderSide, name="order_side_enum"), nullable=False)
    initial_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    remaining_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    price_eur_kwh: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6), nullable=True)
    status: Mapped[OrderStatus] = mapped_column(
        SQLEnum(OrderStatus, name="order_status_enum"),
        default=OrderStatus.OPEN,
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("participant_id", "side", "interval_start", name="uq_order_participant_side_interval"),
        CheckConstraint("initial_kwh >= 0", name="chk_order_initial_kwh_non_negative"),
        CheckConstraint("remaining_kwh >= 0", name="chk_order_remaining_kwh_non_negative"),
        CheckConstraint("price_eur_kwh IS NULL OR price_eur_kwh >= 0", name="chk_order_price_non_negative"),
        Index("idx_orders_region_interval_status", "region_id", "interval_start", "status"),
    )

    participant: Mapped["MarketParticipant"] = relationship("MarketParticipant", back_populates="orders")
    buy_trades: Mapped[List["Trade"]] = relationship("Trade", foreign_keys="Trade.buy_order_id", back_populates="buy_order")
    sell_trades: Mapped[List["Trade"]] = relationship("Trade", foreign_keys="Trade.sell_order_id", back_populates="sell_order")


class Trade(Base):
    __tablename__ = "trades"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    buy_order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    sell_order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    region_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    kwh: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    price_eur_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    amount_eur: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)

    __table_args__ = (
        CheckConstraint("kwh > 0", name="chk_trade_kwh_positive"),
        CheckConstraint("price_eur_kwh >= 0", name="chk_trade_price_non_negative"),
        CheckConstraint("amount_eur >= 0", name="chk_trade_amount_non_negative"),
    )

    buy_order: Mapped["Order"] = relationship("Order", foreign_keys=[buy_order_id], back_populates="buy_trades")
    sell_order: Mapped["Order"] = relationship("Order", foreign_keys=[sell_order_id], back_populates="sell_trades")
    ledger_entries: Mapped[List["WalletLedger"]] = relationship(
        "WalletLedger", back_populates="trade", cascade="all, delete-orphan"
    )


class WalletLedger(Base):
    __tablename__ = "wallet_ledger"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trade_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("trades.id", ondelete="CASCADE"), nullable=False, index=True
    )
    participant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("market_participant.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    amount_eur: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("trade_id", "participant_id", name="uq_wallet_ledger_trade_participant"),
    )

    trade: Mapped["Trade"] = relationship("Trade", back_populates="ledger_entries")
    participant: Mapped["MarketParticipant"] = relationship("MarketParticipant", back_populates="ledger_entries")


class IntervalRun(Base):
    __tablename__ = "interval_runs"

    region_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    interval_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    status: Mapped[IntervalStatus] = mapped_column(
        SQLEnum(IntervalStatus, name="interval_status_enum"),
        default=IntervalStatus.OPEN,
        nullable=False,
        index=True,
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
