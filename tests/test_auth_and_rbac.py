"""Unit & API tests for Global Entry Layer authentication, JWT, RBAC, and audit logging."""

import uuid
import pytest
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from lumigrid.auth import create_access_token, decode_access_token, hash_password, verify_password
from lumigrid.database import get_global_db
from lumigrid.models import (
    ActionPerformed,
    Administrator,
    AdministratorAction,
    GlobalBase,
    User,
    UserRole,
)
from lumigrid.api.global_app import BackendRouter, app, get_backend_router


@pytest.fixture
def global_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    GlobalBase.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with Session() as s:
        # Actions
        act_sell = AdministratorAction(
            id=uuid.uuid4(),
            action="TOGGLE_SELL_ENABLED",
            reason="Toggle sell",
            minimum_required_level=2,
        )
        act_create = AdministratorAction(
            id=uuid.uuid4(),
            action="CREATE_ADMIN",
            reason="Create administrator",
            minimum_required_level=4,
        )
        act_level = AdministratorAction(
            id=uuid.uuid4(),
            action="UPDATE_ADMIN_LEVEL",
            reason="Update level",
            minimum_required_level=4,
        )
        act_del = AdministratorAction(
            id=uuid.uuid4(),
            action="DELETE_USER",
            reason="Delete user",
            minimum_required_level=4,
        )
        act_mgr = AdministratorAction(
            id=uuid.uuid4(),
            action="MANAGE_ADMIN_ACTION",
            reason="Manage actions",
            minimum_required_level=5,
        )
        s.add_all([act_sell, act_create, act_level, act_del, act_mgr])

        # Users
        l5_id = uuid.uuid4()
        l5 = User(
            id=l5_id,
            legal_full_name="Sam L5",
            email="sam@lumigrid.fi",
            password_hash=hash_password("admin123"),
            role=UserRole.ADMINISTRATOR,
        )
        l5.administrator = Administrator(id=l5_id, admin_level=5)

        l1_id = uuid.uuid4()
        l1 = User(
            id=l1_id,
            legal_full_name="Analyst L1",
            email="analyst@lumigrid.fi",
            password_hash=hash_password("analyst123"),
            role=UserRole.ADMINISTRATOR,
        )
        l1.administrator = Administrator(id=l1_id, admin_level=1)

        p_id = uuid.uuid4()
        part = User(
            id=p_id,
            legal_full_name="Alex Rivera",
            email="alex@lumigrid.fi",
            password_hash=hash_password("password123"),
            role=UserRole.MARKET_PARTICIPANT,
            region_id="SOUTH_WEST_FINLAND",
        )
        s.add_all([l5, l1, part])
        s.commit()

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    class MockRouter(BackendRouter):
        async def request_region(self, region_id, method, path, json_body=None, params=None):
            if path.startswith("/v1/participants/") and method == "PATCH":
                return {
                    "id": path.split("/")[-1],
                    "buy_enabled": True,
                    "sell_enabled": json_body.get("sell_enabled", True),
                    "version": 2,
                }
            return {"status": "ok"}

    app.dependency_overrides[get_global_db] = _override_db
    app.dependency_overrides[get_backend_router] = lambda: MockRouter(region_urls={"SOUTH_WEST_FINLAND": "http://mock"})

    with TestClient(app) as client:
        yield client, Session, {"l5": l5_id, "l1": l1_id, "part": p_id}

    app.dependency_overrides.clear()


def test_password_hashing_and_jwt_roundtrip():
    h = hash_password("secret-pass")
    assert verify_password("secret-pass", h)
    assert not verify_password("wrong-pass", h)

    uid = uuid.uuid4()
    tok = create_access_token(
        user_id=uid,
        email="u@test.fi",
        legal_full_name="Test User",
        role=UserRole.MARKET_PARTICIPANT,
        region_id="SOUTH_WEST_FINLAND",
    )
    payload = decode_access_token(tok)
    assert payload.user_id == uid
    assert payload.role == UserRole.MARKET_PARTICIPANT

    # Tampered token rejected
    tampered = tok[:-2] + ("AA" if tok[-2:] != "AA" else "BB")
    with pytest.raises(Exception):
        decode_access_token(tampered)


def test_login_and_profile_optimistic_locking(global_client):
    client, _, _ = global_client
    bad = client.post("/api/v1/auth/login", json={"email": "alex@lumigrid.fi", "password": "wrong"})
    assert bad.status_code == 401

    res = client.post("/api/v1/auth/login", json={"email": "alex@lumigrid.fi", "password": "password123"})
    assert res.status_code == 200
    token = res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["version"] == 1

    # Update with correct version
    upd = client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"legal_full_name": "Alex R.", "version": 1},
    )
    assert upd.status_code == 200
    assert upd.json()["version"] == 2

    # Stale version triggers 409 Conflict
    stale = client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"legal_full_name": "Stale", "version": 1},
    )
    assert stale.status_code == 409


def test_rbac_enforcement_and_audit_logging(global_client):
    client, Session, ids = global_client

    # Participant cannot access admin endpoints
    p_tok = client.post("/api/v1/auth/login", json={"email": "alex@lumigrid.fi", "password": "password123"}).json()["access_token"]
    assert client.get("/api/v1/admin/audit-logs", headers={"Authorization": f"Bearer {p_tok}"}).status_code == 403

    # Level 1 Analyst cannot toggle sell_enabled (requires L2)
    l1_tok = client.post("/api/v1/auth/login", json={"email": "analyst@lumigrid.fi", "password": "analyst123"}).json()["access_token"]
    r_l1 = client.patch(
        f"/api/v1/admin/participants/{ids['part']}/permissions",
        headers={"Authorization": f"Bearer {l1_tok}"},
        json={"sell_enabled": False, "reason": "Unauthorized attempt", "version": 1},
    )
    assert r_l1.status_code == 403

    # Level 5 Sam can toggle sell_enabled & writes immutable ActionPerformed
    l5_tok = client.post("/api/v1/auth/login", json={"email": "sam@lumigrid.fi", "password": "admin123"}).json()["access_token"]
    r_l5 = client.patch(
        f"/api/v1/admin/participants/{ids['part']}/permissions",
        headers={"Authorization": f"Bearer {l5_tok}"},
        json={"sell_enabled": False, "reason": "Grid emergency test", "version": 1},
    )
    assert r_l5.status_code == 200

    logs = client.get("/api/v1/admin/audit-logs", headers={"Authorization": f"Bearer {l5_tok}"}).json()
    assert len(logs) == 1
    assert logs[0]["action_name"] == "TOGGLE_SELL_ENABLED"
    assert logs[0]["reason"] == "Grid emergency test"

    # Admin cannot access participant-only routes
    assert client.get("/api/v1/participant/dashboard", headers={"Authorization": f"Bearer {l5_tok}"}).status_code == 403


def test_admin_create_administrator_rbac_and_audit(global_client):
    client, _, _ = global_client
    l1_tok = client.post("/api/v1/auth/login", json={"email": "analyst@lumigrid.fi", "password": "analyst123"}).json()["access_token"]
    l5_tok = client.post("/api/v1/auth/login", json={"email": "sam@lumigrid.fi", "password": "admin123"}).json()["access_token"]

    # Level 1 cannot create administrators (requires CREATE_ADMIN level 4)
    denied = client.post(
        "/api/v1/admin/administrators",
        headers={"Authorization": f"Bearer {l1_tok}"},
        json={
            "legal_full_name": "Unauthorized Admin",
            "email": "denied.admin@lumigrid.fi",
            "password": "password123",
            "admin_level": 1,
        },
    )
    assert denied.status_code == 403

    # Level 5 can create administrators and writes a CREATE_ADMIN audit entry
    created = client.post(
        "/api/v1/admin/administrators",
        headers={"Authorization": f"Bearer {l5_tok}"},
        json={
            "legal_full_name": "New Operator",
            "email": "new.operator@lumigrid.fi",
            "password": "password123",
            "admin_level": 2,
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["role"] == "ADMINISTRATOR"
    assert body["admin_level"] == 2

    logs = client.get("/api/v1/admin/audit-logs", headers={"Authorization": f"Bearer {l5_tok}"}).json()
    assert any(log["action_name"] == "CREATE_ADMIN" for log in logs)
