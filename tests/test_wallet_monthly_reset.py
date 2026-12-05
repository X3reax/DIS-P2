"""Tests for signed monthly-reset wallets (REFUND on positive, INVOICE on negative on 1st of month)."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import lumigrid.database as db_mod
from lumigrid.api.regional_app import app
from lumigrid.database import get_db, get_readings_db
from lumigrid.models import (
    Base,
    Device,
    DeviceType,
    EnergySource,
    Installation,
    MarketParticipant,
    Reading,
    ReadingsBase,
    SettlementType,
    Wallet,
    WalletMonthlyReset,
)
from lumigrid.trading.interval_manager import IntervalManager
from lumigrid.trading.wallet_reset import classify_settlement, reset_due_wallets


@pytest.fixture
def wallet_db():
    m_eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    r_eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=m_eng)
    ReadingsBase.metadata.create_all(bind=r_eng)
    MSession = sessionmaker(autocommit=False, autoflush=False, bind=m_eng)
    RSession = sessionmaker(autocommit=False, autoflush=False, bind=r_eng)
    yield MSession, RSession


def test_classify_settlement():
    assert classify_settlement(Decimal("10.50")) == SettlementType.REFUND
    assert classify_settlement(Decimal("-4.20")) == SettlementType.INVOICE
    assert classify_settlement(Decimal("0.000000")) == SettlementType.ZERO


def test_monthly_reset_refund_invoice_zero_and_idempotency(wallet_db):
    MSession, _ = wallet_db
    nov_start = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    dec_first = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)

    p_pos = uuid.uuid4()
    p_neg = uuid.uuid4()
    p_zero = uuid.uuid4()

    with MSession() as s:
        s.add_all([
            MarketParticipant(id=p_pos, name="Seller", region_id="SOUTH_WEST_FINLAND"),
            Wallet(
                participant_id=p_pos,
                balance_eur=Decimal("12.500000"),
                sold_net_eur=Decimal("15.000000"),
                paid_net_eur=Decimal("2.500000"),
                billing_period_start=nov_start,
            ),
            MarketParticipant(id=p_neg, name="Buyer", region_id="SOUTH_WEST_FINLAND"),
            Wallet(
                participant_id=p_neg,
                balance_eur=Decimal("-7.250000"),
                sold_net_eur=Decimal("0.000000"),
                paid_net_eur=Decimal("7.250000"),
                billing_period_start=nov_start,
            ),
            MarketParticipant(id=p_zero, name="Balanced", region_id="SOUTH_WEST_FINLAND"),
            Wallet(
                participant_id=p_zero,
                balance_eur=Decimal("0.000000"),
                sold_net_eur=Decimal("3.000000"),
                paid_net_eur=Decimal("3.000000"),
                billing_period_start=nov_start,
            ),
        ])
        s.commit()

    # Before 1st of month: nothing resets
    with MSession() as s:
        resets_early = reset_due_wallets(s, region_id="SOUTH_WEST_FINLAND", as_of=datetime(2026, 11, 30, 23, 59, tzinfo=timezone.utc))
        assert resets_early == []

    # On Dec 1st: all 3 reset
    with MSession() as s:
        resets = reset_due_wallets(s, region_id="SOUTH_WEST_FINLAND", as_of=dec_first)
        s.commit()
        assert len(resets) == 3

        w_pos = s.get(Wallet, p_pos)
        assert w_pos.balance_eur == Decimal("0.000000")
        assert w_pos.sold_net_eur == Decimal("0.000000")
        assert w_pos.paid_net_eur == Decimal("0.000000")
        assert w_pos.last_settlement_balance_eur == Decimal("12.500000")
        assert w_pos.last_settlement_type == SettlementType.REFUND

        w_neg = s.get(Wallet, p_neg)
        assert w_neg.balance_eur == Decimal("0.000000")
        assert w_neg.last_settlement_balance_eur == Decimal("-7.250000")
        assert w_neg.last_settlement_type == SettlementType.INVOICE

        w_zero = s.get(Wallet, p_zero)
        assert w_zero.balance_eur == Decimal("0.000000")
        assert w_zero.last_settlement_type == SettlementType.ZERO

    # Idempotency: calling again on Dec 2 does not duplicate or reset again
    with MSession() as s:
        resets_again = reset_due_wallets(s, region_id="SOUTH_WEST_FINLAND", as_of=datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc))
        assert resets_again == []
        assert s.query(WalletMonthlyReset).count() == 3


def test_interval_manager_resets_wallet_on_month_boundary(wallet_db):
    MSession, RSession = wallet_db
    nov_start = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    dec_interval = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)

    seller_id = uuid.uuid4()
    buyer_id = uuid.uuid4()
    m_s = uuid.uuid4()
    g_s = uuid.uuid4()
    m_b = uuid.uuid4()

    with MSession() as s:
        p_s = MarketParticipant(id=seller_id, name="Seller", region_id="SOUTH_WEST_FINLAND")
        p_s.wallet = Wallet(participant_id=seller_id, balance_eur=Decimal("10.000000"), sold_net_eur=Decimal("10.000000"), billing_period_start=nov_start)
        inst_s = Installation(id=uuid.uuid4(), participant_id=seller_id, name="S Inst")
        inst_s.devices.extend([
            Device(id=m_s, installation_id=inst_s.id, device_type=DeviceType.METER, name="M S", active=True),
            Device(id=g_s, installation_id=inst_s.id, device_type=DeviceType.GENERATOR, energy_source=EnergySource.SOLAR_PANEL, name="G S", active=True, selling_price_eur_kwh=Decimal("0.200000"), production_max_kw=Decimal("20.0")),
        ])
        p_s.installations.append(inst_s)

        p_b = MarketParticipant(id=buyer_id, name="Buyer", region_id="SOUTH_WEST_FINLAND")
        p_b.wallet = Wallet(participant_id=buyer_id, balance_eur=Decimal("-10.000000"), paid_net_eur=Decimal("10.000000"), billing_period_start=nov_start)
        inst_b = Installation(id=uuid.uuid4(), participant_id=buyer_id, name="B Inst")
        inst_b.devices.append(Device(id=m_b, installation_id=inst_b.id, device_type=DeviceType.METER, name="M B", active=True))
        p_b.installations.append(inst_b)

        s.add_all([p_s, p_b])
        s.commit()

    with RSession() as rs:
        rs.add_all([
            Reading(device_id=m_s, interval_start=dec_interval, consumed_kwh=Decimal("1.0000")),
            Reading(device_id=g_s, interval_start=dec_interval, produced_kwh=Decimal("3.0000")),
            Reading(device_id=m_b, interval_start=dec_interval, consumed_kwh=Decimal("2.0000")),
        ])
        rs.commit()

    orig_ml, orig_rl = db_mod.SessionLocal, db_mod.ReadingsSessionLocal
    try:
        db_mod.SessionLocal = MSession
        db_mod.ReadingsSessionLocal = RSession
        res = IntervalManager(region_id="SOUTH_WEST_FINLAND").process_interval(dec_interval)
        assert res["status"] == "completed"
        assert res["trades_count"] == 1
    finally:
        db_mod.SessionLocal, db_mod.ReadingsSessionLocal = orig_ml, orig_rl

    # November balances (€10 / -€10) were archived & reset to €0 before Dec 1 trade (€0.40) settled!
    with MSession() as s:
        ws = s.get(Wallet, seller_id)
        wb = s.get(Wallet, buyer_id)
        assert ws.last_settlement_balance_eur == Decimal("10.000000")
        assert ws.last_settlement_type == SettlementType.REFUND
        assert ws.balance_eur == Decimal("0.400000")

        assert wb.last_settlement_balance_eur == Decimal("-10.000000")
        assert wb.last_settlement_type == SettlementType.INVOICE
        assert wb.balance_eur == Decimal("-0.400000")


def test_regional_api_wallet_and_resets_endpoints(wallet_db, monkeypatch):
    MSession, RSession = wallet_db
    p_id = uuid.uuid4()
    nov_start = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(
        "lumigrid.trading.wallet_reset.utc_now",
        lambda: datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc),
    )

    with MSession() as s:
        p = MarketParticipant(id=p_id, name="API Buyer", region_id="SOUTH_WEST_FINLAND")
        p.wallet = Wallet(
            participant_id=p_id,
            balance_eur=Decimal("-3.500000"),
            paid_net_eur=Decimal("3.500000"),
            billing_period_start=nov_start,
        )
        s.add(p)
        s.commit()

    def _m():
        db = MSession()
        try:
            yield db
        finally:
            db.close()

    def _r():
        db = RSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _m
    app.dependency_overrides[get_readings_db] = _r
    try:
        with TestClient(app) as client:
            w = client.get(f"/v1/participants/{p_id}/wallet")
            assert w.status_code == 200
            data = w.json()
            assert Decimal(data["balance_eur"]) == Decimal("-3.500000")
            assert data["projected_settlement_type"] == "INVOICE"

            resets = client.get(f"/v1/participants/{p_id}/wallet/resets")
            assert resets.status_code == 200
            assert resets.json() == []
    finally:
        app.dependency_overrides.clear()
