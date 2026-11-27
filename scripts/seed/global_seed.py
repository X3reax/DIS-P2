
"""Seed the Global Entry Layer database."""

import argparse
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker

from backend.lumigrid.auth import hash_password
from backend.lumigrid.database import (
    GlobalSessionLocal,
    SessionLocal,
    init_global_db,
)
from backend.lumigrid.models import (
    ActionPerformed,
    Administrator,
    AdministratorAction,
    MarketParticipant,
    User,
    UserRole,
)
from scripts.seed.common import load_config, make_id
from scripts.seed.generators import admin_email
from scripts.seed.validators import validate_global_data

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

ADMIN_SPECS = [
    {
        "name": "Market Analyst",
        "level": 1,
    },
    {
        "name": "Grid Operator",
        "level": 2,
    },
    {
        "name": "Compliance Officer",
        "level": 3,
    },
    {
        "name": "Sam Taylor",
        "level": 4,
    },
    {
        "name": "Jiri Musto",
        "level": 5,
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
        "DELETE_USER",
        "Remove or GDPR-anonymize a user account",
        3,
    ),
    (
        "CREATE_ADMIN",
        "Register a new Administrator account",
        4,
    ),
    (
        "UPDATE_ADMIN_LEVEL",
        "Promote or demote an Administrator's privilege level",
        5,
    ),
    (
        "MANAGE_ADMIN_ACTION",
        "Create or modify Administrator action definitions and required privilege levels",
        5,
    ),
]


def get_region_value(region_id) -> str:
    """Return a region enum as its string value."""
    return region_id.value if hasattr(region_id, "value") else str(region_id)


def load_regional_participants() -> list[MarketParticipant]:
    urls_value = os.getenv("REGIONAL_DATABASE_URLS")

    if not urls_value:
        with SessionLocal() as session:
            return list(
                session.scalars(
                    select(MarketParticipant)
                    .order_by(MarketParticipant.id)
                ).all()
            )

    regional_urls = {}

    for item in urls_value.split(","):
        if "=" not in item:
            raise ValueError("Invalid REGIONAL_DATABASE_URLS entry. Expected REGION=URL.")

        region, url = item.split("=", 1)

        if not region.strip() or not url.strip():
            raise ValueError("REGIONAL_DATABASE_URLS contains an empty region or URL.")

        regional_urls[region.strip()] = url.strip()

    participants = []

    for region, url in regional_urls.items():
        engine = create_engine(url, pool_pre_ping=True)

        regional_session_factory = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=engine,
        )

        try:
            with regional_session_factory() as session:
                region_participants = list(
                    session.scalars(
                        select(MarketParticipant)
                        .where(MarketParticipant.region_id == region)
                        .order_by(MarketParticipant.id)
                    ).all()
                )

                if not region_participants:
                    raise ValueError(
                        f"No Market Participants found in regional database {region}. "
                        "Run all regional seeds before the Global seed."
                    )

                participants.extend(region_participants)

                logger.info(
                    "Loaded %d participants from %s.",
                    len(region_participants),
                    region,
                )

        finally:
            engine.dispose()

    return participants


def create_participant_users(participants, config: dict) -> list[User]:
    """Create Global accounts matching Regional Market Participants."""
    users = []

    for participant in participants:
        users.append(
            User(
                id=participant.id,
                legal_full_name=participant.name,
                email=participant.email,
                password_hash=hash_password(config['password']),
                role=UserRole.MARKET_PARTICIPANT,
                region_id=get_region_value(participant.region_id),
                version=1,
            )
        )

    return users


def create_administrators(config: dict) -> tuple[list[User], list[Administrator]]:
    """Create administrator accounts and their privilege records."""
    users = []
    administrators = []

    for number, spec in enumerate(ADMIN_SPECS, start=1):
        admin_id = make_id("ADMIN", number)

        user = User(
            id=admin_id,
            legal_full_name=spec["name"],
            email=admin_email(number),
            password_hash=hash_password(config['password']),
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
) -> list[ActionPerformed]:
    """Create admin accounts and promote them from the bootstrap administrator."""

    admin_by_name = {
        spec["name"]: (spec, administrator)
        for spec, administrator in zip(ADMIN_SPECS, administrators)
    }

    action_by_name = {
        action.action: action
        for action in actions
    }

    # Jiri is the bootstrap administrator (level 5).
    bootstrap_admin = admin_by_name["Jiri Musto"][1]

    if bootstrap_admin.admin_level != 5:
        raise ValueError("The bootstrap administrator must have level 5.")

    first_event_time = datetime.now(timezone.utc) - timedelta(minutes=30)

    logs = []
    event_number = 0

    # Jiri creates the other administrator accounts.
    for spec in ADMIN_SPECS:
        if spec["name"] == "Jiri Musto":
            continue

        _, target_admin = admin_by_name[spec["name"]]

        event_number += 1
        logs.append(
            ActionPerformed(
                admin_id=bootstrap_admin.id,
                action_id=action_by_name["CREATE_ADMIN"].id,
                ts=first_event_time + timedelta(minutes=event_number),
                target_user_id=target_admin.id,
                reason=f"Created administrator account for {spec['name']}.",
                details=json.dumps(
                    {
                        "role": "ADMINISTRATOR",
                        "initial_admin_level": 1,
                    },
                    sort_keys=True,
                ),
            )
        )

        # Promote the administrator if their configured level is above 1.
        if spec["level"] > 1:
            event_number += 1
            logs.append(
                ActionPerformed(
                    admin_id=bootstrap_admin.id,
                    action_id=action_by_name["UPDATE_ADMIN_LEVEL"].id,
                    ts=first_event_time + timedelta(minutes=event_number),
                    target_user_id=target_admin.id,
                    reason=f"Promoted {spec['name']} to the configured privilege level.",
                    details=json.dumps(
                        {
                            "previous_level": 1,
                            "new_level": spec["level"],
                        },
                        sort_keys=True,
                    ),
                )
            )

        # Store the final privilege level.
        target_admin.admin_level = spec["level"]

    return logs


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

    configured_admin_count = config['global']['administrators']
    if configured_admin_count != len(ADMIN_SPECS):
        raise ValueError(
            f"Configuration specifies {configured_admin_count} administrators, "
            f"but the seed defines {len(ADMIN_SPECS)}."
        )

    init_global_db()
    participants = load_regional_participants()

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

            participant_users = create_participant_users(participants, config)

            admin_users, administrators = create_administrators(config)
            actions = create_administrator_actions()
            audit_logs = create_initial_audit_logs(administrators, actions)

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
