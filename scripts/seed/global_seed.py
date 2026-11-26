
"""Seed the Global Entry Layer database."""

import argparse
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from lumigrid.auth import hash_password
from lumigrid.database import (
    GlobalSessionLocal,
    SessionLocal,
    init_global_db,
)
from lumigrid.models import (
    ActionPerformed,
    Administrator,
    AdministratorAction,
    MarketParticipant,
    User,
    UserRole,
)
from scripts.seed.common import load_config, make_id
from scripts.seed.validators import validate_global_data

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

ADMIN_SPECS = [
    {
        "name": "Sam Taylor",
        "email": "sam.taylor@example.com",
        "level": 5,
    },
    {
        "name": "Grid Operator",
        "email": "grid.operator@example.com",
        "level": 2,
    },
    {
        "name": "Market Analyst",
        "email": "market.analyst@example.com",
        "level": 1,
    },
]

ACTION_CATALOG = [
    (
        "TOGGLE_SELL_ENABLED",
        "Suspend or restore a participant's selling permission during grid emergencies or REMIT review",
        2,
    ),
    (
        "TOGGLE_BUY_ENABLED",
        "Suspend or restore a participant's buying permission",
        2,
    ),
    (
        "CREATE_USER",
        "Register a new Market Participant or Administrator account",
        3,
    ),
    (
        "DELETE_USER",
        "Remove or GDPR-anonymize a user account",
        4,
    ),
    (
        "UPDATE_ADMIN_LEVEL",
        "Promote or demote an Administrator's privilege level",
        4,
    ),
    (
        "MANAGE_ADMIN_ACTION",
        "Create or modify Administrator action definitions and required privilege levels",
        5,
    ),
]

DEFAULT_SEED_PASSWORD = "password123"


def get_region_value(region_id) -> str:
    """Return a region enum as its string value."""
    return region_id.value if hasattr(region_id, "value") else str(region_id)


def create_participant_users(participants) -> list[User]:
    """Create Global accounts matching Regional Market Participants."""
    users = []

    for participant in participants:
        users.append(
            User(
                id=participant.id,
                legal_full_name=participant.name,
                email=participant.email,
                password_hash=hash_password(DEFAULT_SEED_PASSWORD),
                role=UserRole.MARKET_PARTICIPANT,
                region_id=get_region_value(participant.region_id),
                version=1,
            )
        )

    return users


def create_administrators() -> tuple[list[User], list[Administrator]]:
    """Create administrator accounts and their privilege records."""
    users = []
    administrators = []

    for number, spec in enumerate(ADMIN_SPECS, start=1):
        admin_id = make_id("ADMIN", number)

        user = User(
            id=admin_id,
            legal_full_name=spec["name"],
            email=spec["email"],
            password_hash=hash_password(DEFAULT_SEED_PASSWORD),
            role=UserRole.ADMINISTRATOR,
            region_id=None,
            version=1,
        )

        administrator = Administrator(
            id=admin_id,
            admin_level=spec["level"],
        )

        users.append(user)
        administrators.append(administrator)

    return users, administrators


def create_administrator_actions() -> list[AdministratorAction]:
    """Create the initial administrator action catalog."""
    actions = []

    for number, (action, reason, minimum_level) in enumerate(
        ACTION_CATALOG,
        start=1,
    ):
        actions.append(
            AdministratorAction(
                id=make_id("ADMIN_ACTION", number),
                action=action,
                reason=reason,
                minimum_required_level=minimum_level,
            )
        )

    return actions


def create_initial_audit_logs(
    administrators: list[Administrator],
    actions: list[AdministratorAction],
    participants: list[MarketParticipant],
) -> list[ActionPerformed]:
    """Create representative audit events using real seeded identities."""
    admin_by_name = {
        spec["name"]: administrator
        for spec, administrator in zip(ADMIN_SPECS, administrators)
    }
    action_by_name = {action.action: action for action in actions}

    now = datetime.now(timezone.utc)

    grid_operator_id = admin_by_name["Grid Operator"].id

    create_user_log = ActionPerformed(
        admin_id=admin_by_name["Sam Taylor"].id,
        action_id=action_by_name["CREATE_USER"].id,
        ts=now - timedelta(hours=12),
        target_user_id=grid_operator_id,
        reason="Provisioned regional grid operator account",
        details=json.dumps(
            {"role": "ADMINISTRATOR", "admin_level": 2},
            sort_keys=True,
        ),
    )

    regional_participants = sorted(
        (
            participant
            for participant in participants
            if get_region_value(participant.region_id) == "SOUTH_WEST_FINLAND"
        ),
        key=lambda participant: str(participant.id),
    )

    if not regional_participants:
        raise ValueError(
            "Cannot create the initial audit log: "
            "no participant in SOUTH_WEST_FINLAND."
        )

    target_participant = regional_participants[0]

    toggle_sell_log = ActionPerformed(
        admin_id=admin_by_name["Sam Taylor"].id,
        action_id=action_by_name["TOGGLE_SELL_ENABLED"].id,
        ts=now - timedelta(hours=6),
        target_user_id=target_participant.id,
        target_region_id="SOUTH_WEST_FINLAND",
        reason="Temporary grid feeder maintenance — sales paused",
        details=json.dumps({"sell_enabled": False}, sort_keys=True),
    )

    return [create_user_log, toggle_sell_log]


def ensure_global_database_empty(session) -> None:
    """Prevent accidental duplicate seeding or overwriting existing data."""
    tables = (
        User,
        Administrator,
        AdministratorAction,
        ActionPerformed,
    )

    existing = []

    for model in tables:
        count = len(session.scalars(select(model)).all())
        if count:
            existing.append(f"{model.__tablename__}: {count}")

    if existing:
        raise ValueError(
            "Global database is not empty. Seed aborted to protect existing data. "
            + "; ".join(existing)
        )


def run_seed(config_path=None, dry_run: bool = False, reset: bool = False) -> dict:
    """Seed Global users, administrators, actions, and audit events."""
    config = load_config(config_path)

    configured_admin_count = config.get("global", {}).get("administrators")
    if configured_admin_count != len(ADMIN_SPECS):
        raise ValueError(
            f"Configuration specifies {configured_admin_count} administrators, "
            f"but the seed defines {len(ADMIN_SPECS)}."
        )

    init_global_db()

    with SessionLocal() as regional_session:
        participants = list(
            regional_session.scalars(
                select(MarketParticipant).order_by(MarketParticipant.id)
            ).all()
        )

    if not participants:
        raise ValueError(
            "No Regional Market Participants found. Run the Regional seed first."
        )

    with GlobalSessionLocal() as global_session:
        try:
            if reset:
                logger.warning("Resetting existing Global database seed data.")
                reset_global_database(global_session)
            else:
                ensure_global_database_empty(global_session)

            participant_users = create_participant_users(participants)

            admin_users, administrators = create_administrators()
            actions = create_administrator_actions()
            audit_logs = create_initial_audit_logs(administrators, actions, participants)

            users = participant_users + admin_users

            validate_global_data(
                participants=participants,
                users=users,
                administrators=administrators,
                actions=actions,
                logs=audit_logs,
            )

            global_session.add_all(users)
            global_session.add_all(administrators)
            global_session.add_all(actions)
            global_session.add_all(audit_logs)

            # Flush checks database constraints without committing.
            global_session.flush()

            summary = {
                "participants": len(participant_users),
                "administrators": len(administrators),
                "users": len(users),
                "actions": len(actions),
                "audit_logs": len(audit_logs),
            }

            if dry_run:
                global_session.rollback()
                logger.info("Global dry-run completed. No data committed.")
            else:
                global_session.commit()
                logger.info("Global seed committed successfully.")

            logger.info("Global seed summary: %s", summary)
            return summary

        except Exception:
            global_session.rollback()
            logger.exception("Global seed failed. Transaction rolled back.")
            raise


def reset_global_database(session) -> None:
    """Delete existing Global seed data in foreign-key-safe order."""
    session.execute(delete(ActionPerformed))
    session.execute(delete(Administrator))
    session.execute(delete(AdministratorAction))
    session.execute(delete(User))
    session.flush()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed the Global Entry Layer database."
    )
    parser.add_argument("--config", help="Path to seed configuration JSON.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and flush data, then roll back without committing.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete existing Global data before seeding.",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    run_seed(config_path=args.config, dry_run=args.dry_run, reset=args.reset)


if __name__ == "__main__":
    main()
