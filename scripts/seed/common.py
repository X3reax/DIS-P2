
"""Shared utilities for the seed system."""

import json
import random
from pathlib import Path
import uuid


SEED_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = SEED_DIR / "config" / "default.json"


def load_config(path: str | Path | None = None) -> dict:
    """Load the seed configuration from JSON."""
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH

    with config_path.open("r", encoding="utf-8") as file:
        config = json.load(file)

    if not isinstance(config, dict):
        raise ValueError("Seed configuration must be a JSON object.")

    return config


def make_rng(seed: int | None = None) -> random.Random:
    """Create an independent random generator."""
    return random.Random(seed)


def make_id(category: str, number: int) -> uuid.UUID:
    """Generate a deterministic UUID from a readable identifier."""
    readable_id = f"{category.upper()}-{number:08d}"
    return uuid.uuid5(
        uuid.NAMESPACE_DNS,
        f"lumigrid:{readable_id}"
    )
