"""End-to-end tests for Global API -> Regional API -> Analysis Layer -> Frontend SPA."""

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import lumigrid.database as db_mod
from lumigrid.api import analysis_app, global_app, regional_app
from lumigrid.api.analysis_app import AnalysisSessionProvider, get_analysis_provider
from lumigrid.api.global_app import BackendRouter, get_backend_router
from lumigrid.config import get_settings
from lumigrid.database import get_db, get_global_db, get_readings_db
from lumigrid.models import Base, GlobalBase, ReadingsBase
from scripts.seed_database import seed_database
from scripts.seed_global_db import seed_global_database

REGIONS = ["SOUTH_WEST_FINLAND", "NORTH_FINLAND", "SOUTH_EAST_FINLAND"]


def _make_regional_asgi_app(m_factory, r_factory, region_id: str) -> FastAPI:
    reg_app = FastAPI(title=f"LumiGrid Regional ({region_id})")
    reg_app.include_router(regional_app.app.router)

    def _get_m():
        s = m_factory()
        try:
            yield s
        finally:
            s.close()

    def _get_r():
        s = r_factory()
        try:
            yield s
        finally:
            s.close()

    reg_app.dependency_overrides[get_db] = _get_m
    reg_app.dependency_overrides[get_readings_db] = _get_r
    return reg_app


@pytest.fixture(scope="module")
def mockup_client():
    get_settings.cache_clear()

    g_eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    GlobalBase.metadata.create_all(bind=g_eng)
    g_factory = sessionmaker(autocommit=False, autoflush=False, bind=g_eng)

    m_factories = {}
    r_factories = {}
    for reg in REGIONS:
        m_eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        r_eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=m_eng)
        ReadingsBase.metadata.create_all(bind=r_eng)
        m_factories[reg] = sessionmaker(autocommit=False, autoflush=False, bind=m_eng)
        r_factories[reg] = sessionmaker(autocommit=False, autoflush=False, bind=r_eng)

    orig_ge, orig_gl = db_mod.global_engine, db_mod.GlobalSessionLocal
    orig_me, orig_ml = db_mod.market_engine, db_mod.SessionLocal
    orig_re, orig_rl = db_mod.readings_engine, db_mod.ReadingsSessionLocal
    try:
        db_mod.global_engine = g_eng
        db_mod.GlobalSessionLocal = g_factory
        seed_global_database(reset=True)

        for reg in REGIONS:
            db_mod.SessionLocal = m_factories[reg]
            db_mod.ReadingsSessionLocal = r_factories[reg]
            db_mod.market_engine = m_factories[reg].kw["bind"]
            db_mod.readings_engine = r_factories[reg].kw["bind"]
            seed_database(reset=True, region_id=reg, with_history=True, history_hours=4)
    finally:
        db_mod.global_engine, db_mod.GlobalSessionLocal = orig_ge, orig_gl
        db_mod.market_engine, db_mod.SessionLocal = orig_me, orig_ml
        db_mod.readings_engine, db_mod.ReadingsSessionLocal = orig_re, orig_rl

    provider = AnalysisSessionProvider()
    provider._db_factories = m_factories
    provider._ts_factories = r_factories
    provider._initialized = True
    analysis_app.app.dependency_overrides[get_analysis_provider] = lambda: provider

    region_transports = {
        reg: httpx.ASGITransport(app=_make_regional_asgi_app(m_factories[reg], r_factories[reg], reg))
        for reg in REGIONS
    }
    router = BackendRouter(
        region_urls={reg: f"http://{reg.lower()}.local" for reg in REGIONS},
        analysis_url="http://analysis.local",
        region_transports=region_transports,
        analysis_transport=httpx.ASGITransport(app=analysis_app.app),
    )

    def _override_global_db():
        s = g_factory()
        try:
            yield s
        finally:
            s.close()

    global_app.app.dependency_overrides[get_global_db] = _override_global_db
    global_app.app.dependency_overrides[get_backend_router] = lambda: router

    with TestClient(global_app.app) as client:
        yield client

    global_app.app.dependency_overrides.clear()
    analysis_app.app.dependency_overrides.clear()


def test_frontend_static_assets_served(mockup_client):
    idx = mockup_client.get("/")
    assert idx.status_code == 200
    assert "LumiGrid" in idx.text

    css = mockup_client.get("/css/styles.css")
    assert css.status_code == 200

    js = mockup_client.get("/js/app.js")
    assert js.status_code == 200


def test_end_to_end_participant_flow_and_analysis(mockup_client):
    login = mockup_client.post(
        "/api/v1/auth/login",
        json={"email": "alex.rivera@lumigrid.fi", "password": "password123"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    dash = mockup_client.get("/api/v1/participant/dashboard", headers=headers)
    assert dash.status_code == 200
    assert len(dash.json()["today_series"]) > 0

    summ = mockup_client.get("/api/v1/participant/summary?period=7d", headers=headers)
    assert summ.status_code == 200
    assert summ.json()["regional_market"]["region_id"] == "SOUTH_WEST_FINLAND"
    assert summ.json()["regional_market"]["trade_count"] > 0

    # Register & remove a device via Global API
    dev_res = mockup_client.post(
        "/api/v1/participant/devices",
        headers=headers,
        json={
            "device_type": "GENERATOR",
            "name": "Test Shed Solar",
            "energy_source": "SOLAR_PANEL",
            "production_max_kw": "5.0",
            "selling_price_eur_kwh": "0.23",
        },
    )
    assert dev_res.status_code == 201
    dev_id = dev_res.json()["id"]
    assert mockup_client.delete(f"/api/v1/participant/devices/{dev_id}", headers=headers).status_code == 200


def test_end_to_end_admin_overview_analysis_and_graceful_degradation(mockup_client):
    login = mockup_client.post(
        "/api/v1/auth/login",
        json={"email": "sam.taylor@lumigrid.fi", "password": "admin123"},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    ov = mockup_client.get("/api/v1/admin/overview", headers=headers)
    assert ov.status_code == 200
    data = ov.json()
    assert data["systems_online"] == 3
    assert data["total_systems"] == 3

    an = mockup_client.get("/api/v1/admin/analysis?period=7d", headers=headers)
    assert an.status_code == 200
    an_data = an.json()
    assert len(an_data["regions"]) == 3
    assert len(an_data["energy_source_mix"]) > 0
    assert any(a["alert_type"] == "TRADING_RESTRICTED" for a in an_data["price_alerts"])

    # Search
    srch = mockup_client.get("/api/v1/admin/search?q=Alex", headers=headers)
    assert srch.status_code == 200
    assert len(srch.json()["users"]) >= 1
