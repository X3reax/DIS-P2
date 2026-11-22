"""Kafka event schemas for LumiGrid."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional
from pydantic import BaseModel, Field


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
