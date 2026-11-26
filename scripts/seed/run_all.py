
"""Run all LumiGrid database seeds in dependency order."""

import argparse
import logging

from scripts.seed.common import load_config
from scripts.seed.regional import run_seed as run_regional_seed
from scripts.seed.global_seed import run_seed as run_global_seed
from scripts.seed.readings import run_seed as run_readings_seed


logger = logging.getLogger(__name__)


def run_all(config_path=None, reset: bool = False) -> dict:
    """Run Regional, Global and Readings seeds in dependency order."""

    config = load_config(config_path)

    if config["global"]["administrators"] != 3:
        raise ValueError("The Global seed requires exactly 3 administrators.")

    regions = config["regional"]["regions"]
    if "SOUTH_WEST_FINLAND" not in regions:
        raise ValueError(
            "The Global seed requires SOUTH_WEST_FINLAND "
            "to create its initial audit events."
        )

    logger.info("Starting LumiGrid complete seed.")

    if reset:
        logger.warning(
            "RESET ENABLED: all existing Regional, Global and "
            "Readings seed data will be replaced."
        )

    summaries = {}

    try:
        logger.info("Step 1/3: Regional seed.")
        summaries["regional"] = run_regional_seed(
            config_path=config_path,
            reset=reset,
        )

        logger.info("Step 2/3: Global seed.")
        summaries["global"] = run_global_seed(
            config_path=config_path,
            reset=reset,
        )

        logger.info("Step 3/3: Readings seed.")
        summaries["readings"] = run_readings_seed(
            config_path=config_path,
            reset=reset,
        )

        logger.info("All LumiGrid seeds completed successfully.")
    
    except Exception:
        logger.exception("LumiGrid seed failed.")
        raise

    for database, summary in summaries.items():
        logger.info("%s: %s", database.capitalize(), summary)

    return summaries


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run all LumiGrid database seeds."
    )
    parser.add_argument(
        "--config",
        help="Path to a custom seed configuration JSON file.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Replace existing seed data in all three databases.",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    run_all(
        config_path=args.config,
        reset=args.reset,
    )


if __name__ == "__main__":
    main()
