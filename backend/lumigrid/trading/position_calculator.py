"""Position calculator for LumiGrid participants during a 15-minute interval."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from lumigrid.config import round_energy
from lumigrid.models import DeviceType


@dataclass
class DeviceInfo:
    id: uuid.UUID
    device_type: DeviceType
    name: str
    active: bool
    selling_price_eur_kwh: Optional[Decimal] = None
    production_max_kw: Optional[Decimal] = None
    capacity_max_kwh: Optional[Decimal] = None


@dataclass
class DeviceReadingData:
    device_id: uuid.UUID
    interval_start: datetime
    produced_kwh: Decimal = Decimal("0.0000")
    consumed_kwh: Decimal = Decimal("0.0000")
    discharged_kwh: Decimal = Decimal("0.0000")
    stored_energy_kwh: Optional[Decimal] = None


@dataclass
class ContributingSource:
    device_id: uuid.UUID
    device_type: DeviceType
    energy_kwh: Decimal
    price_eur_kwh: Decimal


@dataclass
class ParticipantPosition:
    participant_id: uuid.UUID
    region_id: str
    interval_start: datetime
    buy_enabled: bool
    sell_enabled: bool
    total_production_kwh: Decimal = Decimal("0.0000")
    total_discharge_kwh: Decimal = Decimal("0.0000")
    total_consumption_kwh: Decimal = Decimal("0.0000")
    net_kwh: Decimal = Decimal("0.0000")
    contributing_sources: List[ContributingSource] = field(default_factory=list)
    is_valid: bool = True
    validation_error: Optional[str] = None


def calculate_participant_position(
    participant_id: uuid.UUID,
    region_id: str,
    interval_start: datetime,
    buy_enabled: bool,
    sell_enabled: bool,
    devices: List[DeviceInfo],
    readings_by_device: Dict[uuid.UUID, DeviceReadingData],
) -> ParticipantPosition:
    """Calculate net energy position and contributing devices for a single participant."""
    total_production = Decimal("0.0000")
    total_discharge = Decimal("0.0000")
    total_consumption = Decimal("0.0000")
    contributing_sources: List[ContributingSource] = []

    for device in devices:
        if not device.active:
            continue

        reading = readings_by_device.get(device.id)
        if not reading:
            continue

        # 1. Main consumption meter
        if device.device_type == DeviceType.METER:
            if reading.consumed_kwh < 0:
                return ParticipantPosition(
                    participant_id=participant_id,
                    region_id=region_id,
                    interval_start=interval_start,
                    buy_enabled=buy_enabled,
                    sell_enabled=sell_enabled,
                    is_valid=False,
                    validation_error=f"Negative consumption on meter {device.id}",
                )
            total_consumption += round_energy(reading.consumed_kwh)

        # 2. Generator
        elif device.device_type == DeviceType.GENERATOR:
            if reading.produced_kwh < 0:
                return ParticipantPosition(
                    participant_id=participant_id,
                    region_id=region_id,
                    interval_start=interval_start,
                    buy_enabled=buy_enabled,
                    sell_enabled=sell_enabled,
                    is_valid=False,
                    validation_error=f"Negative production on generator {device.id}",
                )

            # Max interval kWh = production_max_kw * 0.25 (15 min interval)
            if device.production_max_kw is not None and device.production_max_kw > 0:
                max_interval_kwh = round_energy(device.production_max_kw * Decimal("0.25"))
                if reading.produced_kwh > max_interval_kwh:
                    return ParticipantPosition(
                        participant_id=participant_id,
                        region_id=region_id,
                        interval_start=interval_start,
                        buy_enabled=buy_enabled,
                        sell_enabled=sell_enabled,
                        is_valid=False,
                        validation_error=(
                            f"Production {reading.produced_kwh} kWh exceeds 15-min limit "
                            f"{max_interval_kwh} kWh for generator {device.id}"
                        ),
                    )

            prod = round_energy(reading.produced_kwh)
            total_production += prod
            if prod > 0 and device.selling_price_eur_kwh is not None:
                contributing_sources.append(
                    ContributingSource(
                        device_id=device.id,
                        device_type=device.device_type,
                        energy_kwh=prod,
                        price_eur_kwh=device.selling_price_eur_kwh,
                    )
                )

        # 3. Battery storage
        elif device.device_type == DeviceType.BATTERY:
            if reading.consumed_kwh < 0:
                return ParticipantPosition(
                    participant_id=participant_id,
                    region_id=region_id,
                    interval_start=interval_start,
                    buy_enabled=buy_enabled,
                    sell_enabled=sell_enabled,
                    is_valid=False,
                    validation_error=f"Negative consumption on battery {device.id}",
                )
            total_consumption += round_energy(reading.consumed_kwh)

            if reading.discharged_kwh < 0:
                return ParticipantPosition(
                    participant_id=participant_id,
                    region_id=region_id,
                    interval_start=interval_start,
                    buy_enabled=buy_enabled,
                    sell_enabled=sell_enabled,
                    is_valid=False,
                    validation_error=f"Negative discharge on battery {device.id}",
                )

            # Check capacity limit
            if device.capacity_max_kwh is not None and device.capacity_max_kwh > 0:
                if reading.discharged_kwh > device.capacity_max_kwh:
                    return ParticipantPosition(
                        participant_id=participant_id,
                        region_id=region_id,
                        interval_start=interval_start,
                        buy_enabled=buy_enabled,
                        sell_enabled=sell_enabled,
                        is_valid=False,
                        validation_error=(
                            f"Discharge {reading.discharged_kwh} kWh exceeds battery capacity "
                            f"{device.capacity_max_kwh} kWh for {device.id}"
                        ),
                    )

            discharge = round_energy(reading.discharged_kwh)
            total_discharge += discharge
            if discharge > 0 and device.selling_price_eur_kwh is not None:
                contributing_sources.append(
                    ContributingSource(
                        device_id=device.id,
                        device_type=device.device_type,
                        energy_kwh=discharge,
                        price_eur_kwh=device.selling_price_eur_kwh,
                    )
                )

    net_kwh = round_energy(total_production + total_discharge - total_consumption)

    return ParticipantPosition(
        participant_id=participant_id,
        region_id=region_id,
        interval_start=interval_start,
        buy_enabled=buy_enabled,
        sell_enabled=sell_enabled,
        total_production_kwh=total_production,
        total_discharge_kwh=total_discharge,
        total_consumption_kwh=total_consumption,
        net_kwh=net_kwh,
        contributing_sources=contributing_sources,
        is_valid=True,
    )
