"""LumiGrid Trading Engine main entry point."""

import logging
import signal
import sys
import time

from lumigrid.config import get_settings
from lumigrid.database import get_db_session, init_market_db, init_readings_db
from lumigrid.trading.interval_manager import IntervalManager
from lumigrid.trading.wallet_reset import reset_due_wallets

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] [trading-engine]: %(message)s")
logger = logging.getLogger("trading_engine")

RUNNING = True


def signal_handler(sig, frame):
    global RUNNING
    logger.info("Shutdown signal received. Stopping trading engine...")
    RUNNING = False


signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


def run_trading_engine(single_pass: bool = False) -> None:
    """Run the continuous interval monitoring and matching engine loop."""
    settings = get_settings()
    logger.info("Starting LumiGrid Trading Engine for region: %s", settings.region_id)

    # Ensure tables exist
    init_market_db()
    init_readings_db()

    manager = IntervalManager(
        region_id=settings.region_id,
        timeout_seconds=settings.interval_timeout_seconds,
    )

    while RUNNING:
        try:
            with get_db_session() as session:
                resets = reset_due_wallets(session, region_id=settings.region_id)
                if resets:
                    session.commit()
                    logger.info("Executed monthly wallet reset for %d participant(s)", len(resets))

            intervals = manager.find_unprocessed_intervals()
            if intervals:
                logger.info("Discovered %d unprocessed interval(s) in TimescaleDB", len(intervals))
                for interval_dt in intervals:
                    if not RUNNING:
                        break
                    manager.process_interval(interval_dt)

            if single_pass:
                break

            time.sleep(settings.demo_interval_seconds if settings.simulation_mode.upper() == "DEMO" else 5)

        except Exception as e:
            logger.error("Error in trading engine main loop: %s", e)
            time.sleep(2)

    logger.info("Trading engine shut down successfully.")


if __name__ == "__main__":
    run_trading_engine()
