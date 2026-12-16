
from datetime import datetime, timezone
from types import SimpleNamespace as NS

from unittest.mock import MagicMock
import pytest

from lumigrid.models import UserRole, AdministratorAction
from lumigrid.auth import verify_password
from scripts.seed import global_seed
from scripts.seed.common import load_config, make_id
from scripts.seed.validators import validate_global_data

config = load_config(None)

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

def make_valid_data():
    participant = NS(
        id="participant-1",
        name="Alex Example",
        email="alex.example@example.com",
        region_id="SOUTH_WEST_FINLAND",
    )

    participant_user = NS(
        id="participant-1",
        legal_full_name="Alex Example",
        email="alex.example@example.com",
        role=UserRole.MARKET_PARTICIPANT,
        region_id="SOUTH_WEST_FINLAND",
        password_hash="valid-hash",
    )

    admin_user = NS(
        id="admin-1",
        legal_full_name="Sam Taylor",
        email="sam.taylor@example.com",
        role=UserRole.ADMINISTRATOR,
        region_id=None,
        password_hash="valid-hash",
    )

    administrator = NS(id="admin-1", admin_level=5)

    actions = []
    for number, (action, reason, minimum_level) in enumerate(ACTION_CATALOG, start=1):
            actions.append(
                AdministratorAction(
                    id=f"action-{number - 1}",
                    action=action,
                    reason=reason,
                    minimum_required_level=minimum_level,
                )
            )

    log = NS(
        admin_id="admin-1",
        action_id="action-0",
        ts=datetime.now(timezone.utc),
        target_user_id="participant-1",
    )

    return {
        "participants": [participant],
        "users": [participant_user, admin_user],
        "administrators": [administrator],
        "actions": actions,
        "logs": [log],
    }


def validate(data):
    validate_global_data(**data)


def test_valid_global_data_passes():
    validate(make_valid_data())


def test_missing_participant_account_fails():
    data = make_valid_data()
    data["users"] = data["users"][1:]

    with pytest.raises(ValueError, match="count does not match"):
        validate(data)


def test_participant_name_mismatch_fails():
    data = make_valid_data()
    data["users"][0].legal_full_name = "Different Name"

    with pytest.raises(ValueError, match="Name mismatch"):
        validate(data)


def test_participant_region_mismatch_fails():
    data = make_valid_data()
    data["users"][0].region_id = "NORTH_FINLAND"

    with pytest.raises(ValueError, match="Region mismatch"):
        validate(data)


def test_duplicate_user_emails_fail():
    data = make_valid_data()
    data["users"][1].email = data["users"][0].email

    with pytest.raises(ValueError, match="Duplicate Global user emails"):
        validate(data)


def test_missing_administrator_record_fails():
    data = make_valid_data()
    data["administrators"] = []

    with pytest.raises(ValueError, match="count does not match"):
        validate(data)


def test_invalid_administrator_level_fails():
    data = make_valid_data()
    data["administrators"][0].admin_level = 6

    with pytest.raises(ValueError, match="Invalid admin level"):
        validate(data)


def test_invalid_action_level_fails():
    data = make_valid_data()
    data["actions"][0].minimum_required_level = 0

    with pytest.raises(ValueError, match="Invalid minimum level"):
        validate(data)


def test_unknown_audit_administrator_fails():
    data = make_valid_data()
    data["logs"][0].admin_id = "unknown-admin"

    with pytest.raises(ValueError, match="unknown administrator"):
        validate(data)


def test_unknown_audit_target_fails():
    data = make_valid_data()
    data["logs"][0].target_user_id = "unknown-user"

    with pytest.raises(ValueError, match="unknown target user"):
        validate(data)


def test_duplicate_audit_log_primary_key_fails():
    data = make_valid_data()
    data["logs"].append(data["logs"][0])

    with pytest.raises(ValueError, match="Duplicate audit log primary key"):
        validate(data)


def test_missing_password_hash_fails():
    data = make_valid_data()
    data["users"][0].password_hash = ""

    with pytest.raises(ValueError, match="Missing password hash"):
        validate(data)


def test_reset_global_database_deletes_tables_in_correct_order():
    session = MagicMock()

    global_seed.reset_global_database(session)

    deleted_tables = [
        call.args[0].table.name
        for call in session.execute.call_args_list
    ]

    assert deleted_tables == [
        "action_performed",
        "administrators",
        "administrator_actions",
        "users",
    ]
    session.flush.assert_called_once()


def test_reset_global_database_preserves_regional_data():
    session = MagicMock()

    global_seed.reset_global_database(session)

    deleted_tables = {
        call.args[0].table.name
        for call in session.execute.call_args_list
    }

    assert "market_participants" not in deleted_tables
    assert "installations" not in deleted_tables
    assert "devices" not in deleted_tables
    assert "wallets" not in deleted_tables


def prepare_run_seed(monkeypatch, global_session):
    participant = NS(
        id="participant-1",
        name="Alex Example",
        email="alex.example@example.com",
        region_id="SOUTH_WEST_FINLAND",
    )

    regional_session = MagicMock()
    regional_session.__enter__.return_value = regional_session
    regional_session.scalars.return_value.all.return_value = [participant]

    global_session.__enter__.return_value = global_session

    monkeypatch.setattr(
        global_seed,
        "SessionLocal",
        lambda: regional_session,
    )
    monkeypatch.setattr(
        global_seed,
        "GlobalSessionLocal",
        lambda: global_session,
    )
    monkeypatch.setattr(global_seed, "init_global_db", lambda: None)
    monkeypatch.setattr(
        global_seed,
        "load_config",
        lambda _: {"global": {"administrators": len(global_seed.ADMIN_SPECS)}},
    )

    return regional_session


def test_global_seed_without_reset_skips_existing_data(monkeypatch):
    global_session = MagicMock()
    global_session.scalar.return_value = "existing-user"

    prepare_run_seed(monkeypatch, global_session)

    assert global_seed.run_seed(dry_run=True, reset=False) == {
        "skipped": True
    }

    global_session.commit.assert_not_called()
    global_session.add_all.assert_not_called()


def test_global_seed_with_reset_dry_run_rolls_back(monkeypatch):
    global_session = MagicMock()

    prepare_run_seed(monkeypatch, global_session)

    monkeypatch.setattr(
        global_seed,
        "create_participant_users",
        lambda participants, config: [],
    )

    monkeypatch.setattr(
        global_seed,
        "create_administrators",
        lambda config: ([], []),
    )

    monkeypatch.setattr(
        global_seed,
        "create_administrator_actions",
        lambda: [],
    )

    monkeypatch.setattr(
        global_seed,
        "create_initial_audit_logs",
        lambda administrators, actions: [],
    )
    monkeypatch.setattr(
        global_seed,
        "validate_global_data",
        lambda **kwargs: None,
    )

    summary = global_seed.run_seed(dry_run=True, reset=True)

    assert summary == {
        "participants": 0,
        "administrators": 0,
        "users": 0,
        "actions": 0,
        "audit_logs": 0,
    }

    global_session.rollback.assert_called_once()
    global_session.commit.assert_not_called()

    # Four deletions plus the insertion flush.
    assert global_session.flush.call_count == 2


def test_all_global_accounts_use_demo_password():
    participant = make_valid_data()["participants"][0]

    participant_users = global_seed.create_participant_users([participant], config)
    admin_users, administrators = global_seed.create_administrators(config)

    all_users = participant_users + admin_users

    assert len(all_users) == 6

    for user in all_users:
        assert verify_password(
            "password123",
            user.password_hash,
        )

    assert len(administrators) == 5


def test_featured_admin_names_preserve_emails_and_levels():
    admin_users, administrators = global_seed.create_administrators(config)
    admins_by_id = {administrator.id: administrator for administrator in administrators}
    expected = {
        "admin1@lumigrid.fi": ("Michele Cocco", 1),
        "admin2@lumigrid.fi": ("Francesco Totti", 2),
        "admin3@lumigrid.fi": ("Michael Jackson", 3),
        "admin4@lumigrid.fi": ("Valentino Rossi", 4),
        "admin5@lumigrid.fi": ("Roberto Fellini", 5),
    }

    for user in admin_users:
        name, level = expected[user.email]
        assert user.legal_full_name == name
        assert admins_by_id[user.id].admin_level == level
