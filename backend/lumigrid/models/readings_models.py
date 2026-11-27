"""SQLAlchemy ORM models for the TimescaleDB Readings database."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, Index, Numeric, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from backend.lumigrid.models.market_models import utc_now


class ReadingsBase(DeclarativeBase):
    pass


class Reading(ReadingsBase):
    __tablename__ = "readings"

    device_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    interval_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True, index=True)
    produced_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)
    consumed_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)
    discharged_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)
    stored_energy_kwh: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint("produced_kwh >= 0", name="chk_reading_produced_kwh_non_negative"),
        CheckConstraint("consumed_kwh >= 0", name="chk_reading_consumed_kwh_non_negative"),
        CheckConstraint("discharged_kwh >= 0", name="chk_reading_discharged_kwh_non_negative"),
        CheckConstraint(
            "stored_energy_kwh IS NULL OR stored_energy_kwh >= 0",
            name="chk_reading_stored_energy_non_negative",
        ),
        Index("idx_readings_interval_device", "interval_start", "device_id"),
    )
