"""Interval lifecycle management, completeness checking, and recovery."""

import logging
import uuid
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumigrid.database import get_db_session, get_readings_db_session
from lumigrid.models import (
    Device,
    DeviceType,
    Installation,
    IntervalRun,
    IntervalStatus,
    MarketParticipant,
    Reading,
    utc_now,
)
from lumigrid.trading.position_calculator import (
    DeviceInfo,
    DeviceReadingData,
    ParticipantPosition,
    calculate_participant_position,
)
from lumigrid.trading.order_generator import generate_proposed_order, persist_generated_orders
from lumigrid.trading.matching_engine import MatchableOrder, match_orders
from lumigrid.trading.settlement import settle_proposals, expire_unmatched_interval_orders

logger = logging.getLogger(__name__)

STALE_PROCESSING_TIMEOUT_SECONDS = 60


class IntervalManager:
    """Manages interval readiness, atomic claiming, recovery, and execution."""

    def __init__(self, region_id: str, timeout_seconds: int = 10):
        self.region_id = region_id
        self.timeout_seconds = timeout_seconds

    def find_unprocessed_intervals(self) -> List[datetime]:
        """Find distinct intervals present in TimescaleDB that are not yet COMPLETED."""
        # Query distinct intervals from TimescaleDB
        with get_readings_db_session() as r_session:
            stmt = select(Reading.interval_start).distinct().order_by(Reading.interval_start.asc())
            all_intervals = list(r_session.scalars(stmt).all())

        if not all_intervals:
            return []

        # Filter out completed intervals in PostgreSQL
        with get_db_session() as m_session:
            stmt = select(IntervalRun.interval_start).where(
                IntervalRun.region_id == self.region_id,
                IntervalRun.status == IntervalStatus.COMPLETED,
            )
            completed = set(m_session.scalars(stmt).all())

        unprocessed = [dt for dt in all_intervals if dt not in completed]
        return unprocessed

    def claim_interval(self, session: Session, interval_start: datetime) -> bool:
        """Atomically claim an interval for processing with stale recovery."""
        stmt = (
            select(IntervalRun)
            .where(
                IntervalRun.region_id == self.region_id,
                IntervalRun.interval_start == interval_start,
            )
            .with_for_update()
        )
        run = session.scalar(stmt)
        now = utc_now()

        if run is None:
            new_run = IntervalRun(
                region_id=self.region_id,
                interval_start=interval_start,
                status=IntervalStatus.PROCESSING,
                started_at=now,
            )
            session.add(new_run)
            session.flush()
            logger.info("Claimed new interval %s for region %s", interval_start.isoformat(), self.region_id)
            return True

        if run.status == IntervalStatus.COMPLETED:
            logger.info("Interval %s already COMPLETED for region %s", interval_start.isoformat(), self.region_id)
            return False

        if run.status == IntervalStatus.PROCESSING:
            # Check for stale lease
            if run.started_at and (now - run.started_at).total_seconds() > STALE_PROCESSING_TIMEOUT_SECONDS:
                logger.warning(
                    "Recovered stale PROCESSING interval %s (started at %s)",
                    interval_start.isoformat(),
                    run.started_at,
                )
                run.started_at = now
                run.last_error = "Recovered from stale PROCESSING"
                session.flush()
                return True
            else:
                logger.debug("Interval %s currently being processed by another worker", interval_start.isoformat())
                return False

        # Status is OPEN or FAILED
        run.status = IntervalStatus.PROCESSING
        run.started_at = now
        session.flush()
        logger.info("Re-claimed interval %s (previous status: %s)", interval_start.isoformat(), run.status.value)
        return True

    def mark_interval_completed(self, session: Session, interval_start: datetime) -> None:
        """Mark interval run as successfully completed."""
        run = session.get(IntervalRun, (self.region_id, interval_start))
        if run:
            run.status = IntervalStatus.COMPLETED
            run.completed_at = utc_now()
            session.flush()
            logger.info("Marked interval %s as COMPLETED for region %s", interval_start.isoformat(), self.region_id)

    def mark_interval_failed(self, session: Session, interval_start: datetime, error: str) -> None:
        """Mark interval run as failed with recorded error message."""
        run = session.get(IntervalRun, (self.region_id, interval_start))
        if run:
            run.status = IntervalStatus.FAILED
            run.last_error = error
            session.flush()
            logger.error("Marked interval %s as FAILED: %s", interval_start.isoformat(), error)

    def load_participant_device_tree(self, session: Session) -> List[Tuple[MarketParticipant, List[DeviceInfo]]]:
        """Fetch all participants and active device info for this region."""
        stmt = (
            select(MarketParticipant)
            .where(MarketParticipant.region_id == self.region_id)
        )
        participants = list(session.scalars(stmt).all())

        results = []
        for p in participants:
            device_infos: List[DeviceInfo] = []
            for inst in p.installations:
                for dev in inst.devices:
                    if dev.active:
                        device_infos.append(
                            DeviceInfo(
                                id=dev.id,
                                device_type=dev.device_type,
                                name=dev.name,
                                active=dev.active,
                                selling_price_eur_kwh=dev.selling_price_eur_kwh,
                                production_max_kw=dev.production_max_kw,
                                capacity_max_kwh=dev.capacity_max_kwh,
                            )
                        )
            results.append((p, device_infos))
        return results

    def load_interval_readings(self, interval_start: datetime) -> Dict[uuid.UUID, DeviceReadingData]:
        """Load all readings from TimescaleDB for a specific interval."""
        with get_readings_db_session() as session:
            stmt = select(Reading).where(Reading.interval_start == interval_start)
            readings = list(session.scalars(stmt).all())
            return {
                r.device_id: DeviceReadingData(
                    device_id=r.device_id,
                    interval_start=r.interval_start,
                    produced_kwh=r.produced_kwh,
                    consumed_kwh=r.consumed_kwh,
                    discharged_kwh=r.discharged_kwh,
                    stored_energy_kwh=r.stored_energy_kwh,
                )
                for r in readings
            }

    def process_interval(self, interval_start: datetime) -> Dict[str, any]:
        """Full idempotent interval execution pipeline."""
        with get_db_session() as session:
            claimed = self.claim_interval(session, interval_start)
            session.commit()

        if not claimed:
            return {"status": "skipped", "interval": interval_start}

        try:
            # 1. Load participants and devices
            with get_db_session() as session:
                participants_data = self.load_participant_device_tree(session)

            # 2. Load readings from TimescaleDB
            readings_map = self.load_interval_readings(interval_start)

            # 3. Check completeness per participant
            included_positions: List[ParticipantPosition] = []
            excluded_participants: List[str] = []

            for participant, devices in participants_data:
                # Check if all active devices have readings
                missing_devices = [d.id for d in devices if d.id not in readings_map]
                if missing_devices:
                    logger.warning(
                        "Participant %s excluded from interval %s: missing readings for devices %s",
                        participant.name,
                        interval_start.isoformat(),
                        missing_devices,
                    )
                    excluded_participants.append(str(participant.id))
                    continue

                # Calculate position
                pos = calculate_participant_position(
                    participant_id=participant.id,
                    region_id=self.region_id,
                    interval_start=interval_start,
                    buy_enabled=participant.buy_enabled,
                    sell_enabled=participant.sell_enabled,
                    devices=devices,
                    readings_by_device=readings_map,
                )
                if pos.is_valid:
                    included_positions.append(pos)
                else:
                    logger.warning("Participant %s position invalid: %s", participant.name, pos.validation_error)

            # 4. Generate orders
            proposed_orders = []
            for pos in included_positions:
                order = generate_proposed_order(pos)
                if order:
                    proposed_orders.append(order)

            with get_db_session() as session:
                # 5. Persist orders in PostgreSQL
                persisted_orders = persist_generated_orders(session, proposed_orders)
                session.flush()

                # 6. Prepare matchable orders
                buy_orders = []
                sell_orders = []
                buyer_balances = {}

                for o in persisted_orders:
                    matchable = MatchableOrder(
                        id=o.id,
                        participant_id=o.participant_id,
                        region_id=o.region_id,
                        interval_start=o.interval_start,
                        side=o.side,
                        remaining_kwh=o.remaining_kwh,
                        price_eur_kwh=o.price_eur_kwh,
                        created_at=o.created_at,
                        status=o.status,
                    )
                    if matchable.side.value == "BUY":
                        buy_orders.append(matchable)
                        # Fetch buyer wallet balance
                        p_wallet = session.get(MarketParticipant, matchable.participant_id).wallet
                        if p_wallet:
                            buyer_balances[matchable.participant_id] = p_wallet.balance_eur
                    else:
                        sell_orders.append(matchable)

                # 7. Run matching
                matches = match_orders(
                    buy_orders=buy_orders,
                    sell_orders=sell_orders,
                    buyer_balances=buyer_balances,
                )

                # 8. Settle trades atomically
                settled_trades = settle_proposals(session, matches)

                # 9. Expire unmatched orders
                expire_unmatched_interval_orders(session, self.region_id, interval_start)

                # 10. Mark interval as completed
                self.mark_interval_completed(session, interval_start)
                session.commit()

            logger.info(
                "Completed interval %s: %d orders generated, %d matches settled, %d trades created",
                interval_start.isoformat(),
                len(persisted_orders),
                len(matches),
                len(settled_trades),
            )

            return {
                "status": "completed",
                "interval": interval_start,
                "orders_count": len(persisted_orders),
                "trades_count": len(settled_trades),
            }

        except Exception as e:
            logger.exception("Error processing interval %s: %s", interval_start.isoformat(), e)
            with get_db_session() as session:
                self.mark_interval_failed(session, interval_start, str(e))
                session.commit()
            raise
