"""Deterministic seed script for LumiGrid market participants and devices."""

import argparse
import logging
import os
import sys
import uuid
from decimal import Decimal
from typing import List

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from lumigrid.config import get_settings
from lumigrid.database import get_db_session, init_market_db, init_readings_db
from lumigrid.models import (
    MarketParticipant,
    Installation,
    Device,
    DeviceType,
    Wallet,
    Order,
    Trade,
    WalletLedger,
    IntervalRun,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("seed_database")

# Deterministic UUID generation namespace
SEED_NAMESPACE = uuid.UUID("a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d")


def deterministic_uuid(name: str) -> uuid.UUID:
    return uuid.uuid5(SEED_NAMESPACE, name)


PARTICIPANT_A_ID = deterministic_uuid("participant_a")
PARTICIPANT_B_ID = deterministic_uuid("participant_b")
PARTICIPANT_C_ID = deterministic_uuid("participant_c")
PARTICIPANT_D_ID = deterministic_uuid("participant_d")
PARTICIPANT_E_ID = deterministic_uuid("participant_e")
PARTICIPANT_F_ID = deterministic_uuid("participant_f")
PARTICIPANT_G_ID = deterministic_uuid("participant_g")
PARTICIPANT_H_ID = deterministic_uuid("participant_h_north")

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


def build_seed_data(region_id: str) -> List[MarketParticipant]:
    """Construct deterministic participant tree."""
    participants: List[MarketParticipant] = []

    # 1. Participant A (Surplus seller: 6 kWh produced, 2 kWh consumed, €0.24/kWh)
    p_a = MarketParticipant(
        id=PARTICIPANT_A_ID,
        name="Participant A (Solar Prosumer)",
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
            active=True,
        )
    )
    inst_a.devices.append(
        Device(
            id=GEN_A_ID,
            installation_id=inst_a.id,
            device_type=DeviceType.GENERATOR,
            name="Rooftop Solar A",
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
        name="Participant B (Wind Prosumer)",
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
            active=True,
        )
    )
    inst_b.devices.append(
        Device(
            id=GEN_B_ID,
            installation_id=inst_b.id,
            device_type=DeviceType.GENERATOR,
            name="Small Wind Turbine B",
            active=True,
            selling_price_eur_kwh=Decimal("0.200000"),
            production_max_kw=Decimal("50.0"),
        )
    )
    p_b.installations.append(inst_b)
    participants.append(p_b)

    # 3. Participant C (Consumer: 0 kWh produced, 5 kWh consumed, €5.00 wallet)
    p_c = MarketParticipant(
        id=PARTICIPANT_C_ID,
        name="Participant C (Consumer)",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_C_ID,
            balance_eur=Decimal("5.000000"),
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
            active=True,
        )
    )
    p_c.installations.append(inst_c)
    participants.append(p_c)

    # 4. Participant D (Multiple generators with different prices)
    p_d = MarketParticipant(
        id=PARTICIPANT_D_ID,
        name="Participant D (Multi-Gen)",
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
            active=True,
        )
    )
    inst_d.devices.append(
        Device(
            id=GEN_D1_ID,
            installation_id=inst_d.id,
            device_type=DeviceType.GENERATOR,
            name="Solar Array D",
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
            name="Biomass Gen D",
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
        name="Participant E (Battery)",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_E_ID,
            balance_eur=Decimal("10.000000"),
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
            active=True,
        )
    )
    inst_e.devices.append(
        Device(
            id=BAT_E_ID,
            installation_id=inst_e.id,
            device_type=DeviceType.BATTERY,
            name="Home Battery Storage E",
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
        name="Participant F (No Sell)",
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
            active=True,
        )
    )
    inst_f.devices.append(
        Device(
            id=GEN_F_ID,
            installation_id=inst_f.id,
            device_type=DeviceType.GENERATOR,
            name="Micro Gen F",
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
        name="Participant G (Low Funds)",
        region_id=region_id,
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_G_ID,
            balance_eur=Decimal("0.100000"),  # Only €0.10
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
            active=True,
        )
    )
    p_g.installations.append(inst_g)
    participants.append(p_g)

    # 8. Participant H in secondary region (NORTH_FINLAND) for isolation testing
    p_h = MarketParticipant(
        id=PARTICIPANT_H_ID,
        name="Participant H (North Finland)",
        region_id="NORTH_FINLAND",
        buy_enabled=True,
        sell_enabled=True,
        wallet=Wallet(
            participant_id=PARTICIPANT_H_ID,
            balance_eur=Decimal("20.000000"),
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
            active=True,
        )
    )
    inst_h.devices.append(
        Device(
            id=GEN_H_ID,
            installation_id=inst_h.id,
            device_type=DeviceType.GENERATOR,
            name="Arctic Wind Turbine H",
            active=True,
            selling_price_eur_kwh=Decimal("0.180000"),
            production_max_kw=Decimal("40.0"),
        )
    )
    p_h.installations.append(inst_h)
    participants.append(p_h)

    return participants


def seed_database(reset: bool = False, region_id: str | None = None) -> None:
    settings = get_settings()
    target_region = region_id or settings.region_id
    logger.info("Initializing databases for region %s...", target_region)

    init_market_db()
    init_readings_db()

    with get_db_session() as session:
        if reset:
            logger.info("Resetting market database tables...")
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed LumiGrid database with deterministic sample data.")
    parser.add_argument("--reset", action="store_true", help="Wipe all data before seeding")
    parser.add_argument("--region", type=str, default=None, help="Target region ID (defaults to REGION_ID from env)")
    args = parser.parse_args()

    seed_database(reset=args.reset, region_id=args.region)
