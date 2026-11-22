"""Finalize regional market database schema with device metadata, participant email, and constraints.

Revision ID: 002_finalize_market_schema
Revises: 001_initial_schema
Create Date: 2026-11-22 10:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '002_finalize_market_schema'
down_revision: Union[str, None] = '001_initial_schema'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    energy_source_enum = sa.Enum(
        'SOLAR_PANEL', 'WIND_TURBINE', 'HYDRO_DAM', 'NUCLEAR_PLANT',
        name='energy_source_enum'
    )
    energy_source_enum.create(op.get_bind(), checkfirst=True)

    # market_participant additions
    op.add_column('market_participant', sa.Column('email', sa.String(length=255), nullable=True))
    op.add_column(
        'market_participant',
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('idx_participant_email', 'market_participant', ['email'])

    # installation additions & constraints
    op.add_column(
        'installation',
        sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    )
    op.create_check_constraint(
        'chk_installation_capacity_non_negative',
        'installation',
        'capacity_max_kwh IS NULL OR capacity_max_kwh >= 0',
    )
    op.create_check_constraint(
        'chk_installation_production_non_negative',
        'installation',
        'production_max_kw IS NULL OR production_max_kw >= 0',
    )

    # device additions & constraints
    op.add_column('device', sa.Column('energy_source', energy_source_enum, nullable=True))
    op.add_column('device', sa.Column('device_model', sa.String(length=255), nullable=True))
    op.add_column('device', sa.Column('serial_number', sa.String(length=128), nullable=True))
    op.create_check_constraint(
        'chk_device_price_non_negative',
        'device',
        'selling_price_eur_kwh IS NULL OR selling_price_eur_kwh >= 0',
    )
    op.create_check_constraint(
        'chk_device_production_non_negative',
        'device',
        'production_max_kw IS NULL OR production_max_kw >= 0',
    )
    op.create_check_constraint(
        'chk_device_capacity_non_negative',
        'device',
        'capacity_max_kwh IS NULL OR capacity_max_kwh >= 0',
    )

    # orders constraint
    op.create_check_constraint(
        'chk_order_price_non_negative',
        'orders',
        'price_eur_kwh IS NULL OR price_eur_kwh >= 0',
    )


def downgrade() -> None:
    op.drop_constraint('chk_order_price_non_negative', 'orders', type_='check')

    op.drop_constraint('chk_device_capacity_non_negative', 'device', type_='check')
    op.drop_constraint('chk_device_production_non_negative', 'device', type_='check')
    op.drop_constraint('chk_device_price_non_negative', 'device', type_='check')
    op.drop_column('device', 'serial_number')
    op.drop_column('device', 'device_model')
    op.drop_column('device', 'energy_source')

    op.drop_constraint('chk_installation_production_non_negative', 'installation', type_='check')
    op.drop_constraint('chk_installation_capacity_non_negative', 'installation', type_='check')
    op.drop_column('installation', 'version')

    op.drop_index('idx_participant_email', table_name='market_participant')
    op.drop_column('market_participant', 'created_at')
    op.drop_column('market_participant', 'email')

    op.execute('DROP TYPE IF EXISTS energy_source_enum CASCADE')
