"""Enforce the horizontal-fragment predicate (region) in a regional database.

Revision ID: c3f1a9d27b10
Revises: 82d222430f9e
"""
import os
import re
from typing import Sequence, Union

from alembic import op

revision: str = "c3f1a9d27b10"
down_revision: Union[str, Sequence[str], None] = "82d222430f9e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINT = "ck_market_participant_region_fragment"


def upgrade() -> None:
    if os.getenv("ENFORCE_REGION_FRAGMENT", "0") != "1":
        return
    region = os.getenv("REGION_ID", "")
    if not re.fullmatch(r"[A-Z_]+", region):
        raise RuntimeError("ENFORCE_REGION_FRAGMENT=1 requires REGION_ID (e.g. NORTH_FINLAND).")
    op.execute(
        f"ALTER TABLE market_participant "
        f"ADD CONSTRAINT {CONSTRAINT} CHECK (region_id = '{region}')"
    )


def downgrade() -> None:
    op.execute(f"ALTER TABLE market_participant DROP CONSTRAINT IF EXISTS {CONSTRAINT}")