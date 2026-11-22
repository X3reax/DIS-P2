"""Demonstration runner for the LumiGrid distributed electricity trading engine."""

import argparse
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import List

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT_DIR, "backend"))
sys.path.insert(0, ROOT_DIR)

from lumigrid.config import get_settings
from lumigrid.database import get_db_session, get_readings_db_session, init_market_db, init_readings_db
from lumigrid.ingestion.consumer import insert_reading_to_timescale
from lumigrid.models import (
    Device,
    MarketParticipant,
    Order,
    OrderStatus,
    Reading,
    Trade,
    Wallet,
    WalletLedger,
)
from lumigrid.schemas import ReadingEvent
from lumigrid.trading.interval_manager import IntervalManager
from scripts.seed_database import (
    GEN_A_ID,
    GEN_B_ID,
    METER_A_ID,
    METER_B_ID,
    METER_C_ID,
    PARTICIPANT_A_ID,
    PARTICIPANT_B_ID,
    PARTICIPANT_C_ID,
    seed_database,
)


def print_banner(text: str) -> None:
    line = "=" * 70
    print(f"\n{line}\n  {text}\n{line}")


def run_demo(region_id: str = "SOUTH_WEST_FINLAND") -> bool:
    print_banner(f"LumiGrid Trading Engine Demonstration — Region: {region_id}")

    # 1. Reset and Seed Database
    print("\n[Step 1/5] Initializing and seeding deterministic participants...")
    seed_database(reset=True, region_id=region_id)

    with get_db_session() as session:
        wallets = {w.participant_id: w.balance_eur for w in session.query(Wallet).all()}
        p_a = session.get(MarketParticipant, PARTICIPANT_A_ID)
        p_b = session.get(MarketParticipant, PARTICIPANT_B_ID)
        p_c = session.get(MarketParticipant, PARTICIPANT_C_ID)

        print(f"  * {p_a.name} (ID: {p_a.id}): Initial Wallet = €{wallets[p_a.id]:.2f}")
        print(f"  * {p_b.name} (ID: {p_b.id}): Initial Wallet = €{wallets[p_b.id]:.2f}")
        print(f"  * {p_c.name} (ID: {p_c.id}): Initial Wallet = €{wallets[p_c.id]:.2f}")

    # 2. Simulate smart-meter readings for a 15-minute interval
    interval = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
    print_banner(f"Step 2/5: Simulating 15-minute smart meter readings for interval {interval.isoformat()}")

    simulated_readings = [
        # Participant A: 6 kWh produced, 2 kWh consumed -> Surplus +4 kWh
        ReadingEvent(device_id=METER_A_ID, interval_start=interval, consumed_kwh=Decimal("2.0000")),
        ReadingEvent(device_id=GEN_A_ID, interval_start=interval, produced_kwh=Decimal("6.0000")),
        # Participant B: 3 kWh produced, 1 kWh consumed -> Surplus +2 kWh
        ReadingEvent(device_id=METER_B_ID, interval_start=interval, consumed_kwh=Decimal("1.0000")),
        ReadingEvent(device_id=GEN_B_ID, interval_start=interval, produced_kwh=Decimal("3.0000")),
        # Participant C: 0 kWh produced, 5 kWh consumed -> Deficit -5 kWh
        ReadingEvent(device_id=METER_C_ID, interval_start=interval, consumed_kwh=Decimal("5.0000")),
    ]

    for event in simulated_readings:
        insert_reading_to_timescale(event)
        dev_desc = (
            f"Device {event.device_id}: "
            f"produced={event.produced_kwh} kWh, consumed={event.consumed_kwh} kWh"
        )
        print(f"  * [TimescaleDB Ingestion] {dev_desc}")

    # 3. Execute Interval Trading Cycle
    print_banner("Step 3/5: Trading Engine — Calculating positions, generating orders, and matching")
    manager = IntervalManager(region_id=region_id)
    result = manager.process_interval(interval)

    print(f"  * Interval status: {result['status']}")
    print(f"  * Generated orders: {result.get('orders_count', 0)}")
    print(f"  * Executed trades: {result.get('trades_count', 0)}")

    # 4. Inspect Orders and Trades
    print_banner("Step 4/5: Inspecting Generated Orders and Executed Trades")
    with get_db_session() as session:
        orders = session.query(Order).filter_by(interval_start=interval).all()
        print("\n  [Orders Created Automatically Without Human Intervention]:")
        for o in orders:
            p = session.get(MarketParticipant, o.participant_id)
            price_str = f"€{o.price_eur_kwh:.4f}/kWh" if o.price_eur_kwh else "Market (N/A)"
            print(
                f"    - Order {o.id}: {o.side.value:<4} by {p.name:<32} "
                f"Initial={o.initial_kwh:.2f} kWh, Remaining={o.remaining_kwh:.2f} kWh, "
                f"Price={price_str:<14} Status={o.status.value}"
            )

        trades = session.query(Trade).filter_by(region_id=region_id).order_by(Trade.executed_at.asc()).all()
        print(f"\n  [Executed Trades ({len(trades)})]:")
        for idx, t in enumerate(trades, 1):
            b_order = session.get(Order, t.buy_order_id)
            s_order = session.get(Order, t.sell_order_id)
            buyer = session.get(MarketParticipant, b_order.participant_id)
            seller = session.get(MarketParticipant, s_order.participant_id)
            print(
                f"    Trade #{idx} ({t.id}):\n"
                f"      Seller: {seller.name}\n"
                f"      Buyer:  {buyer.name}\n"
                f"      Volume: {t.kwh:.4f} kWh @ €{t.price_eur_kwh:.4f}/kWh\n"
                f"      Total:  €{t.amount_eur:.6f}"
            )

        # 5. Financial Settlement Verification & Invariants
        print_banner("Step 5/5: Financial Settlement & Invariant Verification")
        w_a_final = session.get(Wallet, PARTICIPANT_A_ID)
        w_b_final = session.get(Wallet, PARTICIPANT_B_ID)
        w_c_final = session.get(Wallet, PARTICIPANT_C_ID)

        print("  [Final Wallets]:")
        print(f"    * Participant A (Seller): €{w_a_final.balance_eur:.6f} (Net Sold: €{w_a_final.sold_net_eur:.6f})")
        print(f"    * Participant B (Seller): €{w_b_final.balance_eur:.6f} (Net Sold: €{w_b_final.sold_net_eur:.6f})")
        print(f"    * Participant C (Buyer):  €{w_c_final.balance_eur:.6f} (Net Paid: €{w_c_final.paid_net_eur:.6f})")

        total_system_funds = w_a_final.balance_eur + w_b_final.balance_eur + w_c_final.balance_eur
        print(f"\n  [Total Funds in System]: €{total_system_funds:.6f} (Conserved: {total_system_funds == Decimal('0.000000')})")

        ledgers = session.query(WalletLedger).all()
        ledger_sum = sum(l.amount_eur for l in ledgers)
        print(f"  [Auditable Financial Ledger Entries]: {len(ledgers)} entries, Net Sum = €{ledger_sum:.6f}")

        # Assertions
        assert w_a_final.balance_eur == Decimal("0.720000"), f"Expected A=0.72, got {w_a_final.balance_eur}"
        assert w_b_final.balance_eur == Decimal("0.400000"), f"Expected B=0.40, got {w_b_final.balance_eur}"
        assert w_c_final.balance_eur == Decimal("-1.120000"), f"Expected C=-1.12, got {w_c_final.balance_eur}"
        assert total_system_funds == Decimal("0.000000"), "Conservation of money violated!"
        assert ledger_sum == Decimal("0.000000"), "Ledger entries do not sum to zero!"
        assert len(trades) == 2, f"Expected 2 trades, got {len(trades)}"

    print_banner("SUCCESS: All LumiGrid reference scenario invariants fully verified!")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run LumiGrid end-to-end demonstration scenario.")
    parser.add_argument("--region", type=str, default="SOUTH_WEST_FINLAND", help="Region ID")
    args = parser.parse_args()

    success = run_demo(region_id=args.region)
    sys.exit(0 if success else 1)
