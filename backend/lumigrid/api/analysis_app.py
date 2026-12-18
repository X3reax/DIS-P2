"""Read-only Analysis Layer FastAPI service (OLAP cross-region & historical analytics)."""

import logging
import uuid
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, Generator, List, Optional, Tuple

from fastapi.responses import JSONResponse
from fastapi import Depends, FastAPI, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from lumigrid.api.queries import compute_participant_summary, compute_region_summary, period_cutoff, get_simulated_now
from lumigrid.config import get_settings, round_energy, round_money
from lumigrid.database import build_engine
from lumigrid.models import (
    Device,
    DeviceType,
    Installation,
    IntervalRun,
    MarketParticipant,
    Trade,
)
from lumigrid.schemas import (
    AnalysisOverviewSchema,
    EnergySourceMixItem,
    IntervalHealthItem,
    ParticipantSummarySchema,
    PriceAlertItem,
    RegionMetricsSchema,
    RegionPriceSeries,
)

logger = logging.getLogger("analysis_api")

app = FastAPI(
    title="LumiGrid Analysis Layer API",
    description="Read-only OLAP analytics service querying regional replicas without locking live trading.",
    version="0.2.0",
)


class AnalysisSessionProvider:
    """Provides read-only SQLAlchemy sessions for every configured region."""

    def __init__(self) -> None:
        self._db_factories: Dict[str, sessionmaker] = {}
        self._ts_factories: Dict[str, sessionmaker] = {}
        self._initialized = False

    def _ensure_init(self) -> None:
        if self._initialized:
            return

        settings = get_settings()
        market_urls = settings.parsed_analysis_region_db_urls
        readings_urls = settings.parsed_analysis_region_ts_urls

        if not market_urls or not readings_urls:
            raise RuntimeError(
                "Analysis replica URLs are missing. "
                "Both ANALYSIS_REGION_DB_URLS and ANALYSIS_REGION_TS_URLS are required."
            )

        if set(market_urls) != set(readings_urls):
            raise RuntimeError(
                "Analysis replica configuration mismatch. "
                f"Market regions: {sorted(market_urls)}; "
                f"Readings regions: {sorted(readings_urls)}."
            )

        for region, url in market_urls.items():
            engine = build_engine(url, readonly=True)
            self._db_factories[region] = sessionmaker(
                autocommit=False,
                autoflush=False,
                bind=engine,
            )

        for region, url in readings_urls.items():
            engine = build_engine(url, readonly=True)
            self._ts_factories[region] = sessionmaker(
                autocommit=False,
                autoflush=False,
                bind=engine,
            )

        self._initialized = True

    def configured_regions(self) -> List[str]:
        self._ensure_init()
        return sorted(self._db_factories.keys())

    @contextmanager
    def get_region_sessions(
        self,
        region_id: str,
    ) -> Generator[Tuple[Session, Session], None, None]:
        self._ensure_init()

        if region_id not in self._db_factories:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Analysis market replica is not configured for {region_id}.",
            )

        if region_id not in self._ts_factories:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Analysis TimescaleDB replica is not configured for {region_id}.",
            )

        db = self._db_factories[region_id]()
        ts = self._ts_factories[region_id]()

        try:
            yield db, ts
        finally:
            db.close()
            ts.close()


_default_provider = AnalysisSessionProvider()


def get_analysis_provider() -> AnalysisSessionProvider:
    return _default_provider



@app.get("/health")
def health_check(provider: AnalysisSessionProvider = Depends(get_analysis_provider)):
    """Report Analysis Layer health and reachable regional replicas."""

    try:
        regions = provider.configured_regions()
    except Exception:
        logger.exception("Analysis replica configuration is invalid")
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "mode": "read_only_analysis",
                "regions": {},
                "detail": "Analysis replica configuration is invalid.",
            },
        )

    status_map = {}

    for reg in regions:
        try:
            with provider.get_region_sessions(reg) as (db, ts):
                db.execute(select(1)).scalar()
                ts.execute(select(1)).scalar()

            status_map[reg] = "connected"

        except Exception:
            logger.exception(
                "Analysis health check failed for region %s",
                reg,
            )
            status_map[reg] = "unavailable"

    all_connected = bool(status_map) and all(
        value == "connected" for value in status_map.values()
    )

    return JSONResponse(
        status_code=200 if all_connected else 503,
        content={
            "status": "healthy" if all_connected else "degraded",
            "mode": "read_only_analysis",
            "regions": status_map,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )



@app.get(
    "/v1/analysis/participant/{region_id}/{participant_id}/summary",
    response_model=ParticipantSummarySchema,
)
def get_participant_historical_summary(
    region_id: str,
    participant_id: uuid.UUID,
    period: str = Query("7d", pattern="^(24h|7d|30d|all)$"),
    provider: AnalysisSessionProvider = Depends(get_analysis_provider),
):
    """Serve Market Participant historical reports from the read-only Analysis layer."""
    try:
        with provider.get_region_sessions(region_id) as (db, ts):
            participant = db.get(MarketParticipant, participant_id)
            if not participant or participant.region_id != region_id:
                raise HTTPException(status_code=404, detail="Participant not found in region")
            return compute_participant_summary(participant, period, db, ts)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        logger.exception("Analysis summary query failed for region %s", region_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Analysis data for region {region_id} is temporarily unavailable; its replica could not be reached.",
        ) from exc


@app.get("/v1/analysis/overview", response_model=AnalysisOverviewSchema)
def get_cross_region_analysis(
    period: str = Query("7d", pattern="^(24h|7d|30d|all)$"),
    provider: AnalysisSessionProvider = Depends(get_analysis_provider),
):
    """Run cross-region analytical queries for Administrators (prices, energy mix, REMIT alerts)."""
    # simulated_now = get_simulated_now(readings_db)
    cutoff, period_label = period_cutoff(period, None)
    regions = provider.configured_regions()

    region_metrics: List[RegionMetricsSchema] = []
    price_comparison: List[RegionPriceSeries] = []
    source_agg: Dict[str, Tuple[int, Decimal]] = defaultdict(lambda: (0, Decimal("0.0000")))
    price_alerts: List[PriceAlertItem] = []
    recent_intervals: List[IntervalHealthItem] = []

    for reg in regions:
        try:
            with provider.get_region_sessions(reg) as (db, ts):
                summary = compute_region_summary(reg, db, ts)
                region_metrics.append(
                    RegionMetricsSchema(
                        region_id=reg,
                        online=True,
                        latest_processed_interval=summary.latest_processed_interval,
                        total_production_kwh=summary.total_production_kwh,
                        total_consumption_kwh=summary.total_consumption_kwh,
                        total_energy_traded_kwh=summary.total_energy_traded_kwh,
                        trade_count=summary.trade_count,
                        total_monetary_volume_eur=summary.total_monetary_volume_eur,
                        average_execution_price_eur_kwh=summary.average_execution_price_eur_kwh,
                        unmatched_energy_kwh=summary.unmatched_energy_kwh,
                        active_devices=summary.active_devices,
                        total_devices=summary.total_devices,
                        participant_count=summary.participant_count,
                        latest_production_kw=summary.latest_production_kw,
                        latest_consumption_kw=summary.latest_consumption_kw,
                        surplus_deficit_kw=summary.surplus_deficit_kw,
                        sparkline_production_kw=summary.sparkline_production_kw,
                        sparkline_consumption_kw=summary.sparkline_consumption_kw,
                    )
                )

                # Price series
                t_stmt = select(Trade).where(Trade.region_id == reg).order_by(Trade.executed_at.asc())
                if cutoff is not None:
                    t_stmt = t_stmt.where(Trade.executed_at >= cutoff)
                trades = list(db.scalars(t_stmt).all())

                use_hourly = period == "24h"
                buckets: Dict[str, List[Trade]] = defaultdict(list)
                for t in trades:
                    key = t.executed_at.strftime("%H:%M") if use_hourly else t.executed_at.strftime("%b %d")
                    buckets[key].append(t)

                pts = []
                for label, b_trades in buckets.items():
                    b_kwh = sum((Decimal(x.kwh) for x in b_trades), Decimal("0.0000"))
                    b_eur = sum((Decimal(x.amount_eur) for x in b_trades), Decimal("0.000000"))
                    avg_p = round_money(b_eur / b_kwh) if b_kwh > 0 else Decimal("0.000000")
                    pts.append({"label": label, "avg_price_eur_kwh": float(round(avg_p, 4))})
                price_comparison.append(RegionPriceSeries(region_id=reg, points=pts))

                # Energy source mix + REMIT price anomaly checks
                reg_avg = summary.average_execution_price_eur_kwh or Decimal("0.220000")
                dev_rows = db.execute(
                    select(Device, MarketParticipant)
                    .join(Installation, Device.installation_id == Installation.id)
                    .join(MarketParticipant, Installation.participant_id == MarketParticipant.id)
                    .where(MarketParticipant.region_id == reg)
                ).all()

                for dev, part in dev_rows:
                    if dev.device_type == DeviceType.GENERATOR:
                        src_name = dev.energy_source.value if dev.energy_source else "OTHER_GENERATOR"
                        cnt, cap = source_agg[src_name]
                        source_agg[src_name] = (cnt + 1, cap + (dev.production_max_kw or Decimal("0.0000")))
                    elif dev.device_type == DeviceType.BATTERY:
                        cnt, cap = source_agg["BATTERY_STORAGE"]
                        source_agg["BATTERY_STORAGE"] = (cnt + 1, cap + (dev.capacity_max_kwh or Decimal("0.0000")))

                    if (
                        dev.active
                        and dev.selling_price_eur_kwh is not None
                        and (
                            dev.selling_price_eur_kwh > Decimal("0.500000")
                            or dev.selling_price_eur_kwh > reg_avg * Decimal("1.5")
                        )
                    ):
                        price_alerts.append(
                            PriceAlertItem(
                                region_id=reg,
                                participant_id=part.id,
                                participant_name=part.name,
                                alert_type="HIGH_ASK_PRICE",
                                detail=f"Device '{dev.name}' priced at €{dev.selling_price_eur_kwh:.4f}/kWh vs regional avg €{reg_avg:.4f}/kWh",
                                price_eur_kwh=dev.selling_price_eur_kwh,
                                regional_avg_eur_kwh=reg_avg,
                            )
                        )

                # Suspended participant alerts
                suspended = db.scalars(
                    select(MarketParticipant).where(
                        MarketParticipant.region_id == reg,
                        (MarketParticipant.sell_enabled == False) | (MarketParticipant.buy_enabled == False),
                    )
                ).all()
                for part in suspended:
                    flags = []
                    if not part.sell_enabled:
                        flags.append("sell_enabled=False")
                    if not part.buy_enabled:
                        flags.append("buy_enabled=False")
                    price_alerts.append(
                        PriceAlertItem(
                            region_id=reg,
                            participant_id=part.id,
                            participant_name=part.name,
                            alert_type="TRADING_RESTRICTED",
                            detail=f"Participant restricted ({', '.join(flags)})",
                        )
                    )

                # Recent interval runs
                runs = db.scalars(
                    select(IntervalRun)
                    .where(IntervalRun.region_id == reg)
                    .order_by(IntervalRun.interval_start.desc())
                    .limit(5)
                ).all()
                for r in runs:
                    recent_intervals.append(
                        IntervalHealthItem(
                            region_id=r.region_id,
                            interval_start=r.interval_start,
                            status=r.status,
                            completed_at=r.completed_at,
                            last_error=r.last_error,
                        )
                    )
        except Exception as exc:
            logger.warning("Analysis query failed for region %s: %s", reg, exc)
            region_metrics.append(RegionMetricsSchema(region_id=reg, online=False))

    energy_source_mix = [
        EnergySourceMixItem(
            source=src,
            device_count=cnt,
            total_capacity_kw=round_energy(cap),
        )
        for src, (cnt, cap) in sorted(source_agg.items())
    ]

    return AnalysisOverviewSchema(
        period=period,
        regions=region_metrics,
        price_comparison=price_comparison,
        energy_source_mix=energy_source_mix,
        price_alerts=price_alerts,
        recent_intervals=recent_intervals,
    )
