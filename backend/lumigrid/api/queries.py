"""Shared read/analytics query helpers for Regional API and Read-Only Analysis Layer."""

import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumigrid.config import round_energy, round_money
from lumigrid.models import (
    Device,
    DeviceType,
    Installation,
    IntervalRun,
    IntervalStatus,
    MarketParticipant,
    Order,
    OrderSide,
    OrderStatus,
    Reading,
    Trade,
    Wallet,
    WalletLedger,
)
from lumigrid.schemas import (
    ActivitySummarySchema,
    AnonymizedTradeSchema,
    BatteryStorageStatus,
    ConsumptionSourceBreakdown,
    DashboardEarningsToday,
    DashboardSeriesPoint,
    ParticipantDashboardSchema,
    ParticipantSummarySchema,
    PriceTrendPoint,
    RegionalMarketSummarySchema,
    RegionalSummarySchema,
)
from lumigrid.trading.wallet_reset import classify_settlement, month_start_utc, next_month_start_utc

from zoneinfo import ZoneInfo
HELSINKI_TZ = ZoneInfo("Europe/Helsinki")

CO2_KG_PER_KWH = Decimal("0.08")

def period_cutoff(
    period: str,
    simulated_now: datetime = None,
) -> Tuple[Optional[datetime], str]:

    p = (period or "24h").lower()

    if (simulated_now == None):
        simulated_now = datetime.now(timezone.utc)

    if p == "7d":
        return simulated_now - timedelta(days=7), "Last 7 days"

    if p == "30d":
        return simulated_now - timedelta(days=30), "Last 30 days"

    if p == "all":
        return None, "All time"

    return simulated_now - timedelta(hours=24), "Last 24 hours"


def get_simulated_now(readings_db: Session) -> datetime:
    latest = readings_db.scalar(
        select(func.max(Reading.interval_start))
    )

    if latest is None:
        return datetime.now(timezone.utc)

    if latest.tzinfo is None:
        latest = latest.replace(tzinfo=timezone.utc)

    return latest


def compute_region_summary(
    region_id: str,
    db: Session,
    readings_db: Session,
) -> RegionalSummarySchema:
    """Compute live and historical summary metrics for a single region."""
    latest_interval = db.scalar(
        select(IntervalRun.interval_start)
        .where(
            IntervalRun.region_id == region_id,
            IntervalRun.status == IntervalStatus.COMPLETED,
        )
        .order_by(IntervalRun.interval_start.desc())
        .limit(1)
    )

    trades_stmt = (
        select(
            func.coalesce(func.sum(Trade.kwh), Decimal("0.0000")),
            func.count(Trade.id),
            func.coalesce(func.sum(Trade.amount_eur), Decimal("0.000000")),
        )
        .where(Trade.region_id == region_id)
    )
    total_traded_kwh, trade_count, total_volume_eur = db.execute(trades_stmt).one()
    total_traded_kwh = Decimal(total_traded_kwh)
    total_volume_eur = Decimal(total_volume_eur)

    avg_price: Optional[Decimal] = None
    if total_traded_kwh > Decimal("0.0000"):
        avg_price = round_money(total_volume_eur / total_traded_kwh)

    unmatched_energy = db.scalar(
        select(func.coalesce(func.sum(Order.remaining_kwh), Decimal("0.0000")))
        .where(
            Order.region_id == region_id,
            Order.status.in_([OrderStatus.EXPIRED, OrderStatus.PARTIAL]),
        )
    ) or Decimal("0.0000")

    participant_count = db.scalar(
        select(func.count(MarketParticipant.id)).where(MarketParticipant.region_id == region_id)
    ) or 0

    dev_rows = db.execute(
        select(Device.id, Device.active)
        .join(Installation, Device.installation_id == Installation.id)
        .join(MarketParticipant, Installation.participant_id == MarketParticipant.id)
        .where(MarketParticipant.region_id == region_id)
    ).all()
    reg_device_ids = [r[0] for r in dev_rows]
    total_devices = len(dev_rows)
    active_devices = sum(1 for _, act in dev_rows if act)

    total_prod = Decimal("0.0000")
    total_cons = Decimal("0.0000")
    latest_prod_kw = Decimal("0.0000")
    latest_cons_kw = Decimal("0.0000")
    spark_prod: List[float] = []
    spark_cons: List[float] = []

    if reg_device_ids:
        r_stmt = (
            select(
                func.coalesce(func.sum(Reading.produced_kwh + Reading.discharged_kwh), Decimal("0.0000")),
                func.coalesce(func.sum(Reading.consumed_kwh), Decimal("0.0000")),
            )
            .where(Reading.device_id.in_(reg_device_ids))
        )
        total_prod, total_cons = readings_db.execute(r_stmt).one()

        # Recent 12 intervals for sparklines and latest kW
        interval_rows = readings_db.execute(
            select(
                Reading.interval_start,
                func.coalesce(func.sum(Reading.produced_kwh + Reading.discharged_kwh), Decimal("0.0000")),
                func.coalesce(func.sum(Reading.consumed_kwh), Decimal("0.0000")),
            )
            .where(Reading.device_id.in_(reg_device_ids))
            .group_by(Reading.interval_start)
            .order_by(Reading.interval_start.desc())
            .limit(12)
        ).all()

        if interval_rows:
            ordered = list(reversed(interval_rows))
            spark_prod = [float(round_energy(Decimal(p) * Decimal("4"))) for _, p, _ in ordered]
            spark_cons = [float(round_energy(Decimal(c) * Decimal("4"))) for _, _, c in ordered]
            latest_prod_kw = round_energy(Decimal(ordered[-1][1]) * Decimal("4"))
            latest_cons_kw = round_energy(Decimal(ordered[-1][2]) * Decimal("4"))

    return RegionalSummarySchema(
        region_id=region_id,
        latest_processed_interval=latest_interval,
        total_production_kwh=round_energy(Decimal(total_prod)),
        total_consumption_kwh=round_energy(Decimal(total_cons)),
        total_energy_traded_kwh=round_energy(total_traded_kwh),
        trade_count=int(trade_count),
        total_monetary_volume_eur=round_money(total_volume_eur),
        average_execution_price_eur_kwh=avg_price,
        unmatched_energy_kwh=round_energy(Decimal(unmatched_energy)),
        active_devices=active_devices,
        total_devices=total_devices,
        participant_count=int(participant_count),
        latest_production_kw=latest_prod_kw,
        latest_consumption_kw=latest_cons_kw,
        surplus_deficit_kw=round_energy(latest_prod_kw - latest_cons_kw),
        sparkline_production_kw=spark_prod,
        sparkline_consumption_kw=spark_cons,
    )


def compute_participant_dashboard(
    participant: MarketParticipant,
    db: Session,
    readings_db: Session,
) -> ParticipantDashboardSchema:
    """Compute live dashboard telemetry, charts, battery status, and today's earnings."""
    devices: List[Device] = []
    for inst in participant.installations:
        devices.extend(inst.devices)

    device_ids = [d.id for d in devices]
    device_map = {d.id: d for d in devices}

    latest_prod_kw = Decimal("0.0000")
    latest_cons_kw = Decimal("0.0000")
    latest_surplus_kw = Decimal("0.0000")
    last_update: Optional[datetime] = None

    spark_prod: List[float] = []
    spark_cons: List[float] = []
    spark_surplus: List[float] = []
    today_series: List[DashboardSeriesPoint] = []

    gen_direct_kwh = Decimal("0.0000")
    bat_kwh = Decimal("0.0000")
    market_bought_kwh = Decimal("0.0000")
    uncovered_kwh = Decimal("0.0000")
    dashboard_ref_time = get_simulated_now(readings_db)
    cutoff_24h = dashboard_ref_time - timedelta(hours=24)

    has_battery = any(d.device_type == DeviceType.BATTERY for d in devices)
    battery_cap_kwh = sum(
        (
            (d.capacity_max_kwh or Decimal("0.0000"))
            for d in devices
            if d.device_type == DeviceType.BATTERY and d.active
        ),
        Decimal("0.0000"),
    )
    stored_kwh = Decimal("0.0000")
    dashboard_ref_time = get_simulated_now(readings_db)
    cutoff_24h = dashboard_ref_time - timedelta(hours=24)

    if device_ids:
        all_readings = list(
            readings_db.scalars(
                select(Reading)
                .where(Reading.device_id.in_(device_ids))
                .order_by(Reading.interval_start.desc())
                .limit(max(len(device_ids) * 96, 100))
            ).all()
        )

        by_interval: Dict[datetime, List[Reading]] = defaultdict(list)
        for r in all_readings:
            by_interval[r.interval_start].append(r)

        sorted_intervals = sorted(by_interval.keys())
        recent_intervals = sorted_intervals[-96:]

        for dt in recent_intervals:
            p_kwh = Decimal("0.0000")
            d_kwh = Decimal("0.0000")
            c_kwh = Decimal("0.0000")
            for r in by_interval[dt]:
                p_kwh += Decimal(r.produced_kwh)
                d_kwh += Decimal(r.discharged_kwh)
                c_kwh += Decimal(r.consumed_kwh)
            p_kw = float(round_energy((p_kwh + d_kwh) * Decimal("4")))
            c_kw = float(round_energy(c_kwh * Decimal("4")))
            today_series.append(
                DashboardSeriesPoint(
                    interval_start=dt,
                    label = dt.astimezone(HELSINKI_TZ).strftime("%H:%M"),
                    production_kw=p_kw,
                    consumption_kw=c_kw,
                )
            )

        if sorted_intervals:
            last_update = sorted_intervals[-1]
            last_readings = by_interval[last_update]
            l_prod = sum(((Decimal(r.produced_kwh) + Decimal(r.discharged_kwh)) for r in last_readings), Decimal("0.0000"))
            l_cons = sum((Decimal(r.consumed_kwh) for r in last_readings), Decimal("0.0000"))
            l_surplus = max(Decimal("0.0000"), l_prod - l_cons)
            latest_prod_kw = round_energy(l_prod * Decimal("4"))
            latest_cons_kw = round_energy(l_cons * Decimal("4"))
            latest_surplus_kw = round_energy(l_surplus * Decimal("4"))

            dashboard_ref_time = last_update or dashboard_ref_time
            cutoff_24h = dashboard_ref_time - timedelta(hours=24)

            for pt in today_series[-12:]:
                spark_prod.append(pt.production_kw)
                spark_cons.append(pt.consumption_kw)
                spark_surplus.append(max(0.0, round(pt.production_kw - pt.consumption_kw, 4)))

            # Latest battery stored energy
            for d in devices:
                if d.device_type == DeviceType.BATTERY:
                    for r in all_readings:
                        if r.device_id == d.id and r.stored_energy_kwh is not None:
                            stored_kwh += Decimal(r.stored_energy_kwh)
                            break

            # Source of consumption over latest 24h (or latest 96 intervals)
            for dt in sorted_intervals:
                if dt < cutoff_24h:
                    continue
                iv_prod = Decimal("0.0000")
                iv_bat = Decimal("0.0000")
                iv_cons = Decimal("0.0000")
                for r in by_interval[dt]:
                    dev = device_map.get(r.device_id)
                    if dev and dev.device_type == DeviceType.BATTERY:
                        iv_bat += Decimal(r.discharged_kwh)
                    else:
                        iv_prod += Decimal(r.produced_kwh)
                    iv_cons += Decimal(r.consumed_kwh)

                used_gen = min(iv_cons, iv_prod)
                rem_cons = max(Decimal("0.0000"), iv_cons - used_gen)
                used_bat = min(rem_cons, iv_bat)
                rem_market = max(Decimal("0.0000"), rem_cons - used_bat)

                gen_direct_kwh += used_gen
                bat_kwh += used_bat
                uncovered_kwh += rem_market

    market_bought_kwh = Decimal(db.scalar(
        select(func.coalesce(func.sum(Trade.kwh), Decimal("0.0000")))
        .join(Order, Trade.buy_order_id == Order.id)
        .where(Order.participant_id == participant.id,
            Order.interval_start >= cutoff_24h,
            Order.interval_start <= dashboard_ref_time)))
    unmatched_kwh = max(Decimal("0.0000"), uncovered_kwh - market_bought_kwh)

    total_src = gen_direct_kwh + bat_kwh + market_bought_kwh + unmatched_kwh
    if total_src > Decimal("0.0000"):
        gen_pct = int(round((gen_direct_kwh / total_src) * 100))
        bat_pct = int(round((bat_kwh / total_src) * 100))
        mkt_pct = int(round((market_bought_kwh / total_src) * 100))
        unmatched_pct = max(0, 100 - gen_pct - bat_pct - mkt_pct)
    else:
        gen_pct = bat_pct = mkt_pct = unmatched_pct = 0

    bat_pct_gauge = 0
    if has_battery and battery_cap_kwh > Decimal("0.0000"):
        bat_pct_gauge = min(100, int(round((stored_kwh / battery_cap_kwh) * 100)))

    # Trade execution times use wall-clock time, unlike accelerated reading intervals.
    wallet = participant.wallet
    wallet_balance = wallet.balance_eur if wallet else Decimal("0.000000")
    ref_time = datetime.now(timezone.utc)
    day_start = ref_time - timedelta(hours=24)

    ledger_rows = list(
        db.scalars(
            select(WalletLedger)
            .join(Trade, WalletLedger.trade_id == Trade.id)
            .where(WalletLedger.participant_id == participant.id,
                    Trade.executed_at >= day_start,
                    Trade.executed_at <= ref_time)
        ).all()
    )
    sold_today = sum((Decimal(l.amount_eur) for l in ledger_rows if l.amount_eur > 0), Decimal("0.000000"))
    paid_today = sum((-Decimal(l.amount_eur) for l in ledger_rows if l.amount_eur < 0), Decimal("0.000000"))
    net_today = round_money(sold_today - paid_today)
    start_of_day_balance = round_money(wallet_balance - net_today)

    period_start = wallet.billing_period_start if wallet and wallet.billing_period_start else month_start_utc(datetime.now(timezone.utc))
    next_reset = next_month_start_utc(period_start)
    projected_type = classify_settlement(wallet_balance)

    return ParticipantDashboardSchema(
        participant_id=participant.id,
        name=participant.name,
        region_id=participant.region_id,
        buy_enabled=participant.buy_enabled,
        sell_enabled=participant.sell_enabled,
        last_update=last_update,
        latest_production_kw=latest_prod_kw,
        latest_consumption_kw=latest_cons_kw,
        latest_surplus_sold_kw=latest_surplus_kw,
        sparkline_production=spark_prod,
        sparkline_consumption=spark_cons,
        sparkline_surplus=spark_surplus,
        today_series=today_series,
        consumption_sources=ConsumptionSourceBreakdown(
            generator_direct_kwh=round_energy(gen_direct_kwh),
            battery_kwh=round_energy(bat_kwh),
            market_bought_kwh=round_energy(market_bought_kwh),
            unmatched_kwh=round_energy(unmatched_kwh),
            generator_pct=gen_pct,
            battery_pct=bat_pct,
            market_pct=mkt_pct,
            unmatched_pct=unmatched_pct,
        ),
        battery_storage=BatteryStorageStatus(
            has_battery=has_battery,
            stored_kwh=round_energy(stored_kwh),
            capacity_max_kwh=round_energy(battery_cap_kwh),
            percentage=bat_pct_gauge,
        ),
        earnings_today=DashboardEarningsToday(
            sold_eur=round_money(sold_today),
            paid_eur=round_money(paid_today),
            net_eur=net_today,
            wallet_balance_eur=round_money(wallet_balance),
            balance_start_of_day_eur=start_of_day_balance,
            billing_period_start=period_start,
            next_reset_at=next_reset,
            projected_settlement_type=projected_type,
            last_settlement_balance_eur=wallet.last_settlement_balance_eur if wallet else None,
            last_settlement_type=wallet.last_settlement_type if wallet else None,
        ),
    )


def compute_participant_summary(
    participant: MarketParticipant,
    period: str,
    db: Session,
    readings_db: Session,
) -> ParticipantSummarySchema:
    """Compute personal activity + anonymized regional market summary for a period."""
    simulated_now = get_simulated_now(readings_db)
    cutoff, period_label = period_cutoff(period, simulated_now)

    devices: List[Device] = []
    for inst in participant.installations:
        devices.extend(inst.devices)
    device_ids = [d.id for d in devices]

    # Participant's active selling price (average of active supplying devices)
    active_prices = [
        Decimal(d.selling_price_eur_kwh)
        for d in devices
        if d.active and d.device_type in (DeviceType.GENERATOR, DeviceType.BATTERY) and d.selling_price_eur_kwh is not None
    ]
    my_price = round_money(sum(active_prices) / len(active_prices)) if active_prices else None

    # Readings produced & consumed
    produced_kwh = Decimal("0.0000")
    consumed_kwh = Decimal("0.0000")
    if device_ids:
        r_stmt = select(
            func.coalesce(func.sum(Reading.produced_kwh + Reading.discharged_kwh), Decimal("0.0000")),
            func.coalesce(func.sum(Reading.consumed_kwh), Decimal("0.0000")),
        ).where(Reading.device_id.in_(device_ids))
        if cutoff is not None:
            r_stmt = r_stmt.where(Reading.interval_start >= cutoff)
        produced_kwh, consumed_kwh = readings_db.execute(r_stmt).one()
        produced_kwh = round_energy(Decimal(produced_kwh))
        consumed_kwh = round_energy(Decimal(consumed_kwh))

    # Participant's sold & bought trades
    sell_stmt = (
        select(
            func.coalesce(func.sum(Trade.kwh), Decimal("0.0000")),
            func.coalesce(func.sum(Trade.amount_eur), Decimal("0.000000")),
        )
        .join(Order, Trade.sell_order_id == Order.id)
        .where(Order.participant_id == participant.id)
    )
    buy_stmt = (
        select(
            func.coalesce(func.sum(Trade.kwh), Decimal("0.0000")),
            func.coalesce(func.sum(Trade.amount_eur), Decimal("0.000000")),
        )
        .join(Order, Trade.buy_order_id == Order.id)
        .where(Order.participant_id == participant.id)
    )
    if cutoff is not None:
        sell_stmt = sell_stmt.where(Order.interval_start >= cutoff)
        buy_stmt = buy_stmt.where(Order.interval_start >= cutoff)

    sold_kwh, sold_eur = db.execute(sell_stmt).one()
    bought_kwh, bought_eur = db.execute(buy_stmt).one()
    sold_kwh = round_energy(Decimal(sold_kwh))
    sold_eur = round_money(Decimal(sold_eur))
    bought_kwh = round_energy(Decimal(bought_kwh))
    bought_eur = round_money(Decimal(bought_eur))

    co2_avoided = (produced_kwh * CO2_KG_PER_KWH).quantize(Decimal("0.01"))

    # Regional market stats (anonymized)
    reg_stmt = (
        select(Trade, Order.interval_start)
        .join(Order, Trade.buy_order_id == Order.id)
        .where(Trade.region_id == participant.region_id)
        .order_by(Order.interval_start.asc())
    )

    if cutoff is not None:
        reg_stmt = reg_stmt.where(Order.interval_start >= cutoff)

    reg_rows = db.execute(reg_stmt).all()
    reg_trades = [trade for trade, _ in reg_rows]

    reg_kwh = sum((Decimal(t.kwh) for t in reg_trades), Decimal("0.0000"))
    reg_eur = sum((Decimal(t.amount_eur) for t in reg_trades), Decimal("0.000000"))
    reg_avg = round_money(reg_eur / reg_kwh) if reg_kwh > 0 else None

    highest_price = None
    highest_date = None
    lowest_price = None
    lowest_date = None
    price_trend = []

    
    if reg_rows:
        buckets = defaultdict(list)

        p = (period or "").lower()
        is_24h = p == "24h"
        bucket_seconds = 3600 if is_24h else 86400

        for trade, interval_start in reg_rows:
            if interval_start.tzinfo is None:
                interval_start = interval_start.replace(tzinfo=timezone.utc)

            if cutoff is not None:
                elapsed = (interval_start - cutoff).total_seconds()

                if elapsed < 0:
                    continue

                bucket_index = int(elapsed // bucket_seconds)

                # Keep only the requested number of buckets.
                max_buckets = 24 if is_24h else (7 if p == "7d" else 30)

                if bucket_index >= max_buckets:
                    continue

                bucket_start = cutoff + timedelta(
                    seconds=bucket_index * bucket_seconds
                )
            else:
                bucket_start = interval_start.replace(
                    minute=0 if is_24h else 0,
                    second=0,
                    microsecond=0,
                )

            buckets[bucket_start].append(trade)

        bucket_avgs = []

        for bucket_start in sorted(buckets):
            trades = buckets[bucket_start]

            bucket_kwh = sum(
                (Decimal(t.kwh) for t in trades),
                Decimal("0.0000"),
            )
            bucket_eur = sum(
                (Decimal(t.amount_eur) for t in trades),
                Decimal("0.000000"),
            )

            if bucket_kwh <= 0:
                continue

            avg_price = round_money(bucket_eur / bucket_kwh)
            local_time = bucket_start.astimezone(HELSINKI_TZ)

            label = (
                local_time.strftime("%H:%M")
                if is_24h
                else local_time.strftime("%d %b")
            )

            bucket_avgs.append((label, avg_price))

            price_trend.append(
                PriceTrendPoint(
                    label=label,
                    avg_price_eur_kwh=float(round(avg_price, 4)),
                )
            )

        if bucket_avgs:
            highest_date, highest_price = max(
                bucket_avgs, key=lambda x: x[1]
            )
            lowest_date, lowest_price = min(
                bucket_avgs, key=lambda x: x[1]
            )



    return ParticipantSummarySchema(
        participant_id=participant.id,
        period=period,
        period_label=period_label,
        my_selling_price_eur_kwh=my_price,
        my_activity=ActivitySummarySchema(
            produced_kwh=produced_kwh,
            consumed_kwh=consumed_kwh,
            sold_kwh=sold_kwh,
            sold_eur=sold_eur,
            bought_kwh=bought_kwh,
            bought_eur=bought_eur,
            net_earnings_eur=round_money(sold_eur - bought_eur),
            co2_avoided_kg=co2_avoided,
        ),
        regional_market=RegionalMarketSummarySchema(
            region_id=participant.region_id,
            avg_price_eur_kwh=reg_avg,
            highest_price_eur_kwh=highest_price,
            highest_date=highest_date,
            lowest_price_eur_kwh=lowest_price,
            lowest_date=lowest_date,
            energy_traded_kwh=round_energy(reg_kwh),
            trade_count=len(reg_trades),
            price_trend=price_trend,
        ),
    )


def get_anonymized_participant_trades(
    participant_id: uuid.UUID,
    db: Session,
    limit: int = 50,
) -> List[AnonymizedTradeSchema]:
    """Return participant's own trades with counterpart identity strictly stripped."""
    rows = db.execute(
        select(Trade, Order.side, Order.interval_start)
        .join(Order, (Trade.buy_order_id == Order.id) | (Trade.sell_order_id == Order.id))
        .where(Order.participant_id == participant_id)
        .order_by(Trade.executed_at.desc())
        .limit(limit)
    ).all()

    return [
        AnonymizedTradeSchema(
            id=trade.id,
            side=side,
            kwh=trade.kwh,
            price_eur_kwh=trade.price_eur_kwh,
            amount_eur=trade.amount_eur,
            executed_at=trade.executed_at,
            interval_start=interval_start,
        )
        for trade, side, interval_start in rows
    ]
