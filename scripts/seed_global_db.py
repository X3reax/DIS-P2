"""Seed the Global Entry Layer PostgreSQL database (users, admins, actions, initial audit log)."""

import argparse
import json
import logging
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT_DIR, "backend"))
sys.path.insert(0, ROOT_DIR)

from lumigrid.auth import hash_password
from lumigrid.database import get_global_db_session, init_global_db
from lumigrid.models import (
    ActionPerformed,
    Administrator,
    AdministratorAction,
    User,
    UserRole,
)
from scripts.seed_database import (
    PARTICIPANT_A_ID,
    PARTICIPANT_B_ID,
    PARTICIPANT_C_ID,
    PARTICIPANT_D_ID,
    PARTICIPANT_E_ID,
    PARTICIPANT_F_ID,
    PARTICIPANT_G_ID,
    PARTICIPANT_H_ID,
    PARTICIPANT_N1_ID,
    PARTICIPANT_N2_ID,
    PARTICIPANT_SE1_ID,
    PARTICIPANT_SE2_ID,
    PARTICIPANT_SE3_ID,
    deterministic_uuid,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("seed_global_db")

ADMIN_SAM_ID = deterministic_uuid("admin_sam_taylor")
ADMIN_OPERATOR_ID = deterministic_uuid("admin_grid_operator")
ADMIN_ANALYST_ID = deterministic_uuid("admin_market_analyst")

ACTION_CATALOG = [
    ("TOGGLE_SELL_ENABLED", "Suspend or restore a participant's selling permission during grid emergencies or REMIT review", 2),
    ("TOGGLE_BUY_ENABLED", "Suspend or restore a participant's buying permission", 2),
    ("CREATE_USER", "Register a new Market Participant or Administrator account", 3),
    ("DELETE_USER", "Remove or GDPR-anonymize a user account", 4),
    ("UPDATE_ADMIN_LEVEL", "Promote or demote an Administrator's privilege level", 4),
    ("MANAGE_ADMIN_ACTION", "Create or modify Administrator action definitions and required privilege levels", 5),
]


def seed_global_database(reset: bool = False) -> None:
    """Initialize and seed Global Entry Layer database."""
    init_global_db()

    with get_global_db_session() as session:
        if reset:
            session.query(ActionPerformed).delete()
            session.query(AdministratorAction).delete()
            session.query(Administrator).delete()
            session.query(User).delete()
            session.commit()

        # 1. Seed AdministratorAction catalog
        action_map = {}
        for action_name, reason, min_level in ACTION_CATALOG:
            existing_act = session.query(AdministratorAction).filter_by(action=action_name).first()
            if not existing_act:
                existing_act = AdministratorAction(
                    id=deterministic_uuid(f"action_{action_name}"),
                    action=action_name,
                    reason=reason,
                    minimum_required_level=min_level,
                )
                session.add(existing_act)
            action_map[action_name] = existing_act
        session.flush()

        # 2. Seed Administrators
        admins_spec = [
            (ADMIN_SAM_ID, "Sam Taylor", "sam.taylor@lumigrid.fi", "admin123", 5),
            (ADMIN_OPERATOR_ID, "Grid Operator", "operator@lumigrid.fi", "operator123", 2),
            (ADMIN_ANALYST_ID, "Market Analyst", "analyst@lumigrid.fi", "analyst123", 1),
        ]
        for uid, name, email, pwd, level in admins_spec:
            existing_u = session.query(User).filter_by(id=uid).first()
            if not existing_u:
                u = User(
                    id=uid,
                    legal_full_name=name,
                    email=email,
                    password_hash=hash_password(pwd),
                    role=UserRole.ADMINISTRATOR,
                    region_id=None,
                )
                u.administrator = Administrator(id=uid, admin_level=level)
                session.add(u)
                logger.info("Seeded Administrator: %s (Level %d)", email, level)

        # 3. Seed Market Participants (matching regional seed UUIDs)
        participants_spec = [
            (PARTICIPANT_A_ID, "Alex Rivera", "alex.rivera@lumigrid.fi", "SOUTH_WEST_FINLAND"),
            (PARTICIPANT_B_ID, "Mikko Korhonen", "mikko.korhonen@lumigrid.fi", "SOUTH_WEST_FINLAND"),
            (PARTICIPANT_C_ID, "Laura Virtanen", "laura.virtanen@lumigrid.fi", "SOUTH_WEST_FINLAND"),
            (PARTICIPANT_D_ID, "Kallio Energy Co-op", "coop.kallio@lumigrid.fi", "SOUTH_WEST_FINLAND"),
            (PARTICIPANT_E_ID, "Elena Nieminen", "elena.nieminen@lumigrid.fi", "SOUTH_WEST_FINLAND"),
            (PARTICIPANT_F_ID, "Suspended Seller F", "suspended.seller@lumigrid.fi", "SOUTH_WEST_FINLAND"),
            (PARTICIPANT_G_ID, "Timo Salonen", "timo.salonen@lumigrid.fi", "SOUTH_WEST_FINLAND"),
            (PARTICIPANT_H_ID, "Olli Makinen", "olli.makinen@lumigrid.fi", "NORTH_FINLAND"),
            (PARTICIPANT_N1_ID, "Sanna Laine", "sanna.laine@lumigrid.fi", "NORTH_FINLAND"),
            (PARTICIPANT_N2_ID, "Lapland Hydro Co.", "hydro.lapland@lumigrid.fi", "NORTH_FINLAND"),
            (PARTICIPANT_SE1_ID, "Jukka Heikkinen", "jukka.heikkinen@lumigrid.fi", "SOUTH_EAST_FINLAND"),
            (PARTICIPANT_SE2_ID, "Kaisa Koskinen", "kaisa.koskinen@lumigrid.fi", "SOUTH_EAST_FINLAND"),
            (PARTICIPANT_SE3_ID, "Saimaa Storage Hub", "storage.saimaa@lumigrid.fi", "SOUTH_EAST_FINLAND"),
        ]
        default_pwd_hash = hash_password("password123")
        for uid, name, email, reg in participants_spec:
            existing_u = session.query(User).filter_by(id=uid).first()
            if not existing_u:
                session.add(
                    User(
                        id=uid,
                        legal_full_name=name,
                        email=email,
                        password_hash=default_pwd_hash,
                        role=UserRole.MARKET_PARTICIPANT,
                        region_id=reg,
                    )
                )
                logger.info("Seeded Participant User: %s (%s)", email, reg)

        session.flush()

        # 4. Seed initial ActionPerformed audit log entries
        if session.query(ActionPerformed).count() == 0:
            now = datetime.now(timezone.utc)
            session.add(
                ActionPerformed(
                    admin_id=ADMIN_SAM_ID,
                    action_id=action_map["CREATE_USER"].id,
                    ts=now - timedelta(hours=12),
                    target_user_id=ADMIN_OPERATOR_ID,
                    reason="Provisioned regional grid operator account",
                    details=json.dumps({"role": "ADMINISTRATOR", "admin_level": 2}),
                )
            )
            session.add(
                ActionPerformed(
                    admin_id=ADMIN_SAM_ID,
                    action_id=action_map["TOGGLE_SELL_ENABLED"].id,
                    ts=now - timedelta(hours=3),
                    target_user_id=PARTICIPANT_F_ID,
                    target_region_id="SOUTH_WEST_FINLAND",
                    reason="Temporary grid feeder maintenance — sales paused",
                    details=json.dumps({"sell_enabled": False}),
                )
            )

        session.commit()
        logger.info("Global database seeded successfully.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed LumiGrid Global Entry Layer database.")
    parser.add_argument("--reset", action="store_true", help="Wipe global tables before seeding")
    args = parser.parse_args()
    seed_global_database(reset=args.reset)
