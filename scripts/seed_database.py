"""Deterministic seed script for LumiGrid regional market participants, devices, and optional history."""

import argparse
import logging
import math
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import List

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT_DIR, "backend"))
sys.path.insert(0, ROOT_DIR)

from lumigrid.config import get_settings, round_energy
from lumigrid.database import get_db_session, get_readings_db_session, init_market_db, init_readings_db
from lumigrid.models import (
    Device,
    DeviceType,
    EnergySource,
    Installation,
    IntervalRun,
    IntervalStatus,
    MarketParticipant,
    Order,
    Reading,
    Trade,
    Wallet,
    WalletLedger,
    WalletMonthlyReset,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("seed_database")

# Deterministic UUID generation namespace
SEED_NAMESPACE = uuid.UUID("a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d")


def deterministic_uuid(name: str) -> uuid.UUID:
    return uuid.uuid5(SEED_NAMESPACE, name)


# Core SOUTH_WEST_FINLAND participants (IDs preserved for existing test suite)
PARTICIPANT_A_ID = deterministic_uuid("participant_a")
PARTICIPANT_B_ID = deterministic_uuid("participant_b")
PARTICIPANT_C_ID = deterministic_uuid("participant_c")
PARTICIPANT_D_ID = deterministic_uuid("participant_d")
PARTICIPANT_E_ID = deterministic_uuid("participant_e")
PARTICIPANT_F_ID = deterministic_uuid("participant_f")
PARTICIPANT_G_ID = deterministic_uuid("participant_g")

# NORTH_FINLAND participants
PARTICIPANT_H_ID = deterministic_uuid("participant_h_north")
PARTICIPANT_N1_ID = deterministic_uuid("participant_north_consumer")
PARTICIPANT_N2_ID = deterministic_uuid("participant_north_hydro")

# SOUTH_EAST_FINLAND participants
PARTICIPANT_SE1_ID = deterministic_uuid("participant_se_solar")
PARTICIPANT_SE2_ID = deterministic_uuid("participant_se_consumer")
PARTICIPANT_SE3_ID = deterministic_uuid("participant_se_battery")

# Fixed Device IDs for easy reference in tests & simulator
METER_A_ID = deterministic_uuid("meter_a")
GEN_A_ID = deterministic_uuid("gen_a")

METER_B_ID = deterministic_uuid("meter_b")
GEN_B_ID = deterministic_uuid("gen_b")

METER_C_ID = deterministic_uuid("meter_c")

METER_D_ID = deterministic_uuid("meter_d")
GEN_D1_ID = deterministic_uuid("gen_d1")
GEN_D2_ID = deterministic_uuid("gen_d2")

METER_E_ID = deterministic_uuid("meter_e")
BAT_E_ID = deterministic_uuid("bat_e")

METER_F_ID = deterministic_uuid("meter_f")
GEN_F_ID = deterministic_uuid("gen_f")

METER_G_ID = deterministic_uuid("meter_g")

METER_H_ID = deterministic_uuid("meter_h")
GEN_H_ID = deterministic_uuid("gen_h")


def _build_south_west_participants(region_id: str) -> List[MarketParticipant]:
    """Construct the deterministic reference participants A-G (+ H for isolation tests)."""
    participants: List[MarketParticipant] = []

    # 1. Participant A (Surplus seller: 6 kWh produced, 2 kWh consumed, €0.24/kWh)
    p_a = MarketParticipant(
        id=PARTICIPANT_A_ID,
        name="Alex Rivera (Solar Prosumer)",
        email="alex.rivera@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_A_ID,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        ),
    )
    inst_a = Installation(
        id=deterministic_uuid("inst_a"),
        participant_id=PARTICIPANT_A_ID,
        name="Installation A",
        production_max_kw=Decimal("50.0"),
    )
    inst_a.devices.append(
        Device(
            id=METER_A_ID,
            installation_id=inst_a.id,
            device_type=DeviceType.METER,
            name="Main Consumption Meter A",
            device_model="LumiMeter S1",
            serial_number="#1001-SW",
            active=True,
        )
    )
    inst_a.devices.append(
        Device(
            id=GEN_A_ID,
            installation_id=inst_a.id,
            device_type=DeviceType.GENERATOR,
            energy_source=EnergySource.SOLAR_PANEL,
            name="Rooftop Solar A",
            device_model="SunPeak 450",
            serial_number="#8943-XY",
            active=True,
            selling_price_eur_kwh=Decimal("0.240000"),
            production_max_kw=Decimal("50.0"),
        )
    )
    p_a.installations.append(inst_a)
    participants.append(p_a)

    # 2. Participant B (Surplus seller: 3 kWh produced, 1 kWh consumed, €0.20/kWh)
    p_b = MarketParticipant(
        id=PARTICIPANT_B_ID,
        name="Mikko Korhonen (Wind Prosumer)",
        email="mikko.korhonen@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_B_ID,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        ),
    )
    inst_b = Installation(
        id=deterministic_uuid("inst_b"),
        participant_id=PARTICIPANT_B_ID,
        name="Installation B",
        production_max_kw=Decimal("50.0"),
    )
    inst_b.devices.append(
        Device(
            id=METER_B_ID,
            installation_id=inst_b.id,
            device_type=DeviceType.METER,
            name="Main Consumption Meter B",
            device_model="LumiMeter S1",
            serial_number="#1002-SW",
            active=True,
        )
    )
    inst_b.devices.append(
        Device(
            id=GEN_B_ID,
            installation_id=inst_b.id,
            device_type=DeviceType.GENERATOR,
            energy_source=EnergySource.WIND_TURBINE,
            name="Small Wind Turbine B",
            device_model="NordicWind 50",
            serial_number="#7721-WT",
            active=True,
            selling_price_eur_kwh=Decimal("0.200000"),
            production_max_kw=Decimal("50.0"),
        )
    )
    p_b.installations.append(inst_b)
    participants.append(p_b)

    # 3. Participant C (Consumer: 0 kWh produced, 5 kWh consumed, €0.00 monthly wallet)
    p_c = MarketParticipant(
        id=PARTICIPANT_C_ID,
        name="Laura Virtanen (Consumer)",
        email="laura.virtanen@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_C_ID,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        ),
    )
    inst_c = Installation(
        id=deterministic_uuid("inst_c"),
        participant_id=PARTICIPANT_C_ID,
        name="Installation C",
    )
    inst_c.devices.append(
        Device(
            id=METER_C_ID,
            installation_id=inst_c.id,
            device_type=DeviceType.METER,
            name="Main Consumption Meter C",
            device_model="LumiMeter S1",
            serial_number="#1003-SW",
            active=True,
        )
    )
    p_c.installations.append(inst_c)
    participants.append(p_c)

    # 4. Participant D (Multiple generators with different prices)
    p_d = MarketParticipant(
        id=PARTICIPANT_D_ID,
        name="Kallio Energy Co-op (Multi-Gen)",
        email="coop.kallio@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_D_ID,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        ),
    )
    inst_d = Installation(
        id=deterministic_uuid("inst_d"),
        participant_id=PARTICIPANT_D_ID,
        name="Installation D",
        production_max_kw=Decimal("60.0"),
    )
    inst_d.devices.append(
        Device(
            id=METER_D_ID,
            installation_id=inst_d.id,
            device_type=DeviceType.METER,
            name="Main Consumption Meter D",
            device_model="LumiMeter Pro",
            serial_number="#1004-SW",
            active=True,
        )
    )
    inst_d.devices.append(
        Device(
            id=GEN_D1_ID,
            installation_id=inst_d.id,
            device_type=DeviceType.GENERATOR,
            energy_source=EnergySource.SOLAR_PANEL,
            name="Solar Array D",
            device_model="SunPeak 600",
            serial_number="#4401-SP",
            active=True,
            selling_price_eur_kwh=Decimal("0.220000"),
            production_max_kw=Decimal("30.0"),
        )
    )
    inst_d.devices.append(
        Device(
            id=GEN_D2_ID,
            installation_id=inst_d.id,
            device_type=DeviceType.GENERATOR,
            energy_source=EnergySource.HYDRO_DAM,
            name="Biomass Gen D",
            device_model="HydroFlow 30",
            serial_number="#4402-HF",
            active=True,
            selling_price_eur_kwh=Decimal("0.260000"),
            production_max_kw=Decimal("30.0"),
        )
    )
    p_d.installations.append(inst_d)
    participants.append(p_d)

    # 5. Participant E (Battery Storage)
    p_e = MarketParticipant(
        id=PARTICIPANT_E_ID,
        name="Elena Nieminen (Battery)",
        email="elena.nieminen@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_E_ID,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        ),
    )
    inst_e = Installation(
        id=deterministic_uuid("inst_e"),
        participant_id=PARTICIPANT_E_ID,
        name="Installation E",
        capacity_max_kwh=Decimal("20.0"),
    )
    inst_e.devices.append(
        Device(
            id=METER_E_ID,
            installation_id=inst_e.id,
            device_type=DeviceType.METER,
            name="Main Consumption Meter E",
            device_model="LumiMeter S1",
            serial_number="#1005-SW",
            active=True,
        )
    )
    inst_e.devices.append(
        Device(
            id=BAT_E_ID,
            installation_id=inst_e.id,
            device_type=DeviceType.BATTERY,
            name="Home Battery Storage E",
            device_model="PowerVault 20",
            serial_number="#8843-XY",
            active=True,
            selling_price_eur_kwh=Decimal("0.210000"),
            capacity_max_kwh=Decimal("20.0"),
        )
    )
    p_e.installations.append(inst_e)
    participants.append(p_e)

    # 6. Participant F (Selling Disabled)
    p_f = MarketParticipant(
        id=PARTICIPANT_F_ID,
        name="Suspended Seller F",
        email="suspended.seller@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=False,
        wallet=Wallet(
            participant_id=PARTICIPANT_F_ID,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        ),
    )
    inst_f = Installation(
        id=deterministic_uuid("inst_f"),
        participant_id=PARTICIPANT_F_ID,
        name="Installation F",
        production_max_kw=Decimal("20.0"),
    )
    inst_f.devices.append(
        Device(
            id=METER_F_ID,
            installation_id=inst_f.id,
            device_type=DeviceType.METER,
            name="Main Consumption Meter F",
            device_model="LumiMeter S1",
            serial_number="#1006-SW",
            active=True,
        )
    )
    inst_f.devices.append(
        Device(
            id=GEN_F_ID,
            installation_id=inst_f.id,
            device_type=DeviceType.GENERATOR,
            energy_source=EnergySource.SOLAR_PANEL,
            name="Micro Gen F",
            device_model="SunPeak 200",
            serial_number="#6001-SP",
            active=True,
            selling_price_eur_kwh=Decimal("0.150000"),
            production_max_kw=Decimal("20.0"),
        )
    )
    p_f.installations.append(inst_f)
    participants.append(p_f)

    # 7. Participant G (Insufficient Funds)
    p_g = MarketParticipant(
        id=PARTICIPANT_G_ID,
        name="Timo Salonen (Low Funds)",
        email="timo.salonen@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_G_ID,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        ),
    )
    inst_g = Installation(
        id=deterministic_uuid("inst_g"),
        participant_id=PARTICIPANT_G_ID,
        name="Installation G",
    )
    inst_g.devices.append(
        Device(
            id=METER_G_ID,
            installation_id=inst_g.id,
            device_type=DeviceType.METER,
            name="Main Consumption Meter G",
            device_model="LumiMeter S1",
            serial_number="#1007-SW",
            active=True,
        )
    )
    p_g.installations.append(inst_g)
    participants.append(p_g)

    # 8. Participant H in NORTH_FINLAND (kept in default build_seed_data for existing isolation tests)
    p_h = MarketParticipant(
        id=PARTICIPANT_H_ID,
        name="Olli Makinen (Arctic Wind)",
        email="olli.makinen@lumigrid.fi",
        region_id="NORTH_FINLAND",
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_H_ID,
            balance_eur=Decimal("0.000000"),
            sold_net_eur=Decimal("0.000000"),
            paid_net_eur=Decimal("0.000000"),
        ),
    )
    inst_h = Installation(
        id=deterministic_uuid("inst_h"),
        participant_id=PARTICIPANT_H_ID,
        name="Installation H",
        production_max_kw=Decimal("40.0"),
    )
    inst_h.devices.append(
        Device(
            id=METER_H_ID,
            installation_id=inst_h.id,
            device_type=DeviceType.METER,
            name="Main Consumption Meter H",
            device_model="LumiMeter Arctic",
            serial_number="#2001-NF",
            active=True,
        )
    )
    inst_h.devices.append(
        Device(
            id=GEN_H_ID,
            installation_id=inst_h.id,
            device_type=DeviceType.GENERATOR,
            energy_source=EnergySource.WIND_TURBINE,
            name="Arctic Wind Turbine H",
            device_model="PolarWind 40",
            serial_number="#2002-NF",
            active=True,
            selling_price_eur_kwh=Decimal("0.180000"),
            production_max_kw=Decimal("40.0"),
        )
    )
    p_h.installations.append(inst_h)
    participants.append(p_h)

    return participants


def _build_north_finland_participants() -> List[MarketParticipant]:
    """Build dedicated participants for NORTH_FINLAND regional stack."""
    region_id = "NORTH_FINLAND"
    participants: List[MarketParticipant] = []

    p_h = MarketParticipant(
        id=PARTICIPANT_H_ID,
        name="Olli Makinen (Arctic Wind)",
        email="olli.makinen@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(participant_id=PARTICIPANT_H_ID, balance_eur=Decimal("20.000000")),
    )
    inst_h = Installation(
        id=deterministic_uuid("inst_h"),
        participant_id=PARTICIPANT_H_ID,
        name="Installation H",
        production_max_kw=Decimal("40.0"),
    )
    inst_h.devices.extend([
        Device(
            id=METER_H_ID,
            installation_id=inst_h.id,
            device_type=DeviceType.METER,
            name="Main Consumption Meter H",
            device_model="LumiMeter Arctic",
            serial_number="#2001-NF",
            active=True,
        ),
        Device(
            id=GEN_H_ID,
            installation_id=inst_h.id,
            device_type=DeviceType.GENERATOR,
            energy_source=EnergySource.WIND_TURBINE,
            name="Arctic Wind Turbine H",
            device_model="PolarWind 40",
            serial_number="#2002-NF",
            active=True,
            selling_price_eur_kwh=Decimal("0.180000"),
            production_max_kw=Decimal("40.0"),
        ),
    ])
    p_h.installations.append(inst_h)
    participants.append(p_h)

    p_n1 = MarketParticipant(
        id=PARTICIPANT_N1_ID,
        name="Sanna Laine (Oulu Consumer)",
        email="sanna.laine@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(participant_id=PARTICIPANT_N1_ID, balance_eur=Decimal("0.000000")),
    )
    inst_n1 = Installation(
        id=deterministic_uuid("inst_n1"),
        participant_id=PARTICIPANT_N1_ID,
        name="Oulu Residence",
    )
    inst_n1.devices.append(
        Device(
            id=deterministic_uuid("meter_n1"),
            installation_id=inst_n1.id,
            device_type=DeviceType.METER,
            name="Oulu Smart Meter",
            device_model="LumiMeter S1",
            serial_number="#2003-NF",
            active=True,
        )
    )
    p_n1.installations.append(inst_n1)
    participants.append(p_n1)

    p_n2 = MarketParticipant(
        id=PARTICIPANT_N2_ID,
        name="Lapland Hydro Co.",
        email="hydro.lapland@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(participant_id=PARTICIPANT_N2_ID, balance_eur=Decimal("0.000000")),
    )
    inst_n2 = Installation(
        id=deterministic_uuid("inst_n2"),
        participant_id=PARTICIPANT_N2_ID,
        name="Kemijoki Micro-Hydro",
        production_max_kw=Decimal("80.0"),
    )
    inst_n2.devices.extend([
        Device(
            id=deterministic_uuid("meter_n2"),
            installation_id=inst_n2.id,
            device_type=DeviceType.METER,
            name="Hydro Station Meter",
            device_model="LumiMeter Pro",
            serial_number="#2004-NF",
            active=True,
        ),
        Device(
            id=deterministic_uuid("gen_n2"),
            installation_id=inst_n2.id,
            device_type=DeviceType.GENERATOR,
            energy_source=EnergySource.HYDRO_DAM,
            name="Kemijoki Hydro Unit",
            device_model="NordHydro 80",
            serial_number="#2005-NF",
            active=True,
            selling_price_eur_kwh=Decimal("0.190000"),
            production_max_kw=Decimal("80.0"),
        ),
    ])
    p_n2.installations.append(inst_n2)
    participants.append(p_n2)

    return participants


def _build_south_east_participants() -> List[MarketParticipant]:
    """Build dedicated participants for SOUTH_EAST_FINLAND regional stack."""
    region_id = "SOUTH_EAST_FINLAND"
    participants: List[MarketParticipant] = []

    p_se1 = MarketParticipant(
        id=PARTICIPANT_SE1_ID,
        name="Jukka Heikkinen (Lappeenranta Solar)",
        email="jukka.heikkinen@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(participant_id=PARTICIPANT_SE1_ID, balance_eur=Decimal("0.000000")),
    )
    inst_se1 = Installation(
        id=deterministic_uuid("inst_se1"),
        participant_id=PARTICIPANT_SE1_ID,
        name="Saimaa Solar Roof",
        production_max_kw=Decimal("45.0"),
    )
    inst_se1.devices.extend([
        Device(
            id=deterministic_uuid("meter_se1"),
            installation_id=inst_se1.id,
            device_type=DeviceType.METER,
            name="Saimaa Meter",
            device_model="LumiMeter S1",
            serial_number="#3001-SE",
            active=True,
        ),
        Device(
            id=deterministic_uuid("gen_se1"),
            installation_id=inst_se1.id,
            device_type=DeviceType.GENERATOR,
            energy_source=EnergySource.SOLAR_PANEL,
            name="Saimaa Solar Array",
            device_model="SunPeak 450",
            serial_number="#3002-SE",
            active=True,
            selling_price_eur_kwh=Decimal("0.210000"),
            production_max_kw=Decimal("45.0"),
        ),
    ])
    p_se1.installations.append(inst_se1)
    participants.append(p_se1)

    p_se2 = MarketParticipant(
        id=PARTICIPANT_SE2_ID,
        name="Kaisa Koskinen (Kotka Consumer)",
        email="kaisa.koskinen@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(participant_id=PARTICIPANT_SE2_ID, balance_eur=Decimal("0.000000")),
    )
    inst_se2 = Installation(
        id=deterministic_uuid("inst_se2"),
        participant_id=PARTICIPANT_SE2_ID,
        name="Kotka Apartment",
    )
    inst_se2.devices.append(
        Device(
            id=deterministic_uuid("meter_se2"),
            installation_id=inst_se2.id,
            device_type=DeviceType.METER,
            name="Kotka Smart Meter",
            device_model="LumiMeter S1",
            serial_number="#3003-SE",
            active=True,
        )
    )
    p_se2.installations.append(inst_se2)
    participants.append(p_se2)

    p_se3 = MarketParticipant(
        id=PARTICIPANT_SE3_ID,
        name="Saimaa Storage Hub",
        email="storage.saimaa@lumigrid.fi",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(participant_id=PARTICIPANT_SE3_ID, balance_eur=Decimal("0.000000")),
    )
    inst_se3 = Installation(
        id=deterministic_uuid("inst_se3"),
        participant_id=PARTICIPANT_SE3_ID,
        name="Saimaa Battery Facility",
        capacity_max_kwh=Decimal("40.0"),
    )
    inst_se3.devices.extend([
        Device(
            id=deterministic_uuid("meter_se3"),
            installation_id=inst_se3.id,
            device_type=DeviceType.METER,
            name="Storage Facility Meter",
            device_model="LumiMeter Pro",
            serial_number="#3004-SE",
            active=True,
        ),
        Device(
            id=deterministic_uuid("bat_se3"),
            installation_id=inst_se3.id,
            device_type=DeviceType.BATTERY,
            name="Grid Battery Bank SE",
            device_model="PowerVault 40",
            serial_number="#3005-SE",
            active=True,
            selling_price_eur_kwh=Decimal("0.220000"),
            capacity_max_kwh=Decimal("40.0"),
        ),
    ])
    p_se3.installations.append(inst_se3)
    participants.append(p_se3)

    return participants


def build_seed_data(region_id: str) -> List[MarketParticipant]:
    """Construct deterministic participant tree for the given region."""
    if region_id == "NORTH_FINLAND":
        return _build_north_finland_participants()
    if region_id == "SOUTH_EAST_FINLAND":
        return _build_south_east_participants()
    return _build_south_west_participants(region_id)


def seed_history(region_id: str, hours: int = 24) -> int:
    """Populate realistic historical readings and process intervals if none exist yet."""
    from lumigrid.trading.interval_manager import IntervalManager

    with get_db_session() as session:
        existing_completed = (
            session.query(IntervalRun)
            .filter(
                IntervalRun.region_id == region_id,
                IntervalRun.status == IntervalStatus.COMPLETED,
            )
            .count()
        )
        if existing_completed > 0:
            logger.info("Region %s already has %d completed intervals; skipping history seed.", region_id, existing_completed)
            return 0

        participants = session.query(MarketParticipant).filter(MarketParticipant.region_id == region_id).all()
        devices: List[Device] = []
        for p in participants:
            for inst in p.installations:
                for d in inst.devices:
                    if d.active:
                        devices.append(d)

    if not devices:
        return 0

    now = datetime.now(timezone.utc)
    aligned_now = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
    total_intervals = max(4, hours * 4)
    start_dt = aligned_now - timedelta(minutes=15 * total_intervals)

    intervals: List[datetime] = [start_dt + timedelta(minutes=15 * i) for i in range(total_intervals)]

    with get_readings_db_session() as r_session:
        for idx, interval_dt in enumerate(intervals):
            hour = interval_dt.hour + interval_dt.minute / 60.0
            # Smooth solar bell curve peaking around 13:00 UTC
            solar_factor = max(0.08, math.sin(max(0.0, (hour - 5.0) / 16.0) * math.pi)) if 5 <= hour <= 21 else 0.05
            cons_factor = 0.65 + 0.45 * math.sin((hour / 24.0) * 2 * math.pi - 1.2) ** 2

            for dev in devices:
                prod = Decimal("0.0000")
                cons = Decimal("0.0000")
                disch = Decimal("0.0000")
                stored = None

                if dev.device_type == DeviceType.METER:
                    base_c = 1.6 if "c" in dev.name.lower() or "consumer" in dev.name.lower() or "kotka" in dev.name.lower() or "oulu" in dev.name.lower() else 0.9
                    cons = round_energy(Decimal(str(base_c * cons_factor)))
                elif dev.device_type == DeviceType.GENERATOR:
                    max_15 = float(dev.production_max_kw or Decimal("20.0")) * 0.25
                    raw_p = min(max_15 * 0.9, 5.5 * solar_factor + 0.4)
                    if dev.energy_source == EnergySource.WIND_TURBINE:
                        raw_p = min(max_15 * 0.9, 2.2 + 1.1 * math.sin(idx * 0.35))
                    elif dev.energy_source == EnergySource.HYDRO_DAM:
                        raw_p = min(max_15 * 0.9, 4.0 + 0.6 * math.cos(idx * 0.2))
                    prod = round_energy(Decimal(str(max(0.2, raw_p))))
                elif dev.device_type == DeviceType.BATTERY:
                    cap = float(dev.capacity_max_kwh or Decimal("20.0"))
                    disch = round_energy(Decimal(str(min(cap * 0.1, 1.2 + 0.5 * math.sin(idx * 0.4)))))
                    soc = cap * (0.65 + 0.2 * math.cos(idx * 0.25))
                    stored = round_energy(Decimal(str(max(1.0, min(cap, soc)))))

                r_session.add(
                    Reading(
                        device_id=dev.id,
                        interval_start=interval_dt,
                        produced_kwh=prod,
                        consumed_kwh=cons,
                        discharged_kwh=disch,
                        stored_energy_kwh=stored,
                    )
                )
        r_session.commit()

    manager = IntervalManager(region_id=region_id)
    processed = 0
    for interval_dt in intervals:
        res = manager.process_interval(interval_dt)
        if res.get("status") == "completed":
            processed += 1

    logger.info("Seeded %d historical intervals for region %s.", processed, region_id)
    return processed


def seed_database(
    reset: bool = False,
    region_id: str | None = None,
    with_history: bool = False,
    history_hours: int = 24,
) -> None:
    settings = get_settings()
    target_region = region_id or settings.region_id
    logger.info("Initializing databases for region %s...", target_region)

    init_market_db()
    init_readings_db()

    with get_db_session() as session:
        if reset:
            logger.info("Resetting market database tables...")
            session.query(WalletMonthlyReset).delete()
            session.query(WalletLedger).delete()
            session.query(Trade).delete()
            session.query(Order).delete()
            session.query(IntervalRun).delete()
            session.query(Device).delete()
            session.query(Installation).delete()
            session.query(Wallet).delete()
            session.query(MarketParticipant).delete()
            session.commit()
            logger.info("All market tables reset.")

        participants = build_seed_data(target_region)
        for p in participants:
            existing = session.query(MarketParticipant).filter_by(id=p.id).first()
            if not existing:
                session.add(p)
                logger.info("Added participant: %s (%s)", p.name, p.id)
            else:
                logger.info("Participant already exists: %s (%s)", p.name, p.id)

        session.commit()
        logger.info("Deterministic seed data successfully applied.")

    if with_history:
        seed_history(target_region, hours=history_hours)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed LumiGrid database with deterministic sample data.")
    parser.add_argument("--reset", action="store_true", help="Wipe all data before seeding")
    parser.add_argument("--region", type=str, default=None, help="Target region ID (defaults to REGION_ID from env)")
    parser.add_argument("--with-history", action="store_true", help="Seed 24h of historical intervals and trades")
    parser.add_argument("--hours", type=int, default=24, help="Hours of history to seed when --with-history is set")
    args = parser.parse_args()

    seed_database(
        reset=args.reset,
        region_id=args.region,
        with_history=args.with_history,
        history_hours=args.hours,
    )
