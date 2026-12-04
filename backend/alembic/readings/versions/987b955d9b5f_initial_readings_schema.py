
"""Initial Readings schema

Revision ID: 987b955d9b5f
Revises:
Create Date: 2026-11-24 18:01:33.436637
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "987b955d9b5f"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the Readings table and convert it into a TimescaleDB hypertable."""

    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")

    op.create_table(
        "readings",
        sa.Column("device_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("interval_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("produced_kwh", sa.Numeric(12, 4), nullable=False, server_default="0.0000"),
        sa.Column("consumed_kwh", sa.Numeric(12, 4), nullable=False, server_default="0.0000"),
        sa.Column("discharged_kwh", sa.Numeric(12, 4), nullable=False, server_default="0.0000"),
        sa.Column("stored_energy_kwh", sa.Numeric(12, 4), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),

        sa.PrimaryKeyConstraint("device_id", "interval_start", name="pk_readings"),

        sa.CheckConstraint("produced_kwh >= 0", name="chk_reading_produced_kwh_non_negative"),
        sa.CheckConstraint("consumed_kwh >= 0", name="chk_reading_consumed_kwh_non_negative"),
        sa.CheckConstraint("discharged_kwh >= 0", name="chk_reading_discharged_kwh_non_negative"),
        sa.CheckConstraint("stored_energy_kwh IS NULL OR stored_energy_kwh >= 0", name="chk_reading_stored_energy_non_negative"),
    )

    op.create_index("idx_readings_interval_device", "readings", ["interval_start", "device_id"])

    op.execute(
        """
        SELECT create_hypertable(
            'readings',
            'interval_start',
            chunk_time_interval => INTERVAL '1 day',
            if_not_exists => TRUE,
            create_default_indexes => FALSE
        )
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            PERFORM add_dimension('readings', by_hash('device_id', 4), if_not_exists => TRUE);
        EXCEPTION WHEN undefined_function THEN
            PERFORM add_dimension('readings', 'device_id', number_partitions => 4, if_not_exists => TRUE);
        END
        $$;
        """
    )


def downgrade() -> None:
    """Drop the Readings hypertable."""

    op.drop_table("readings")
