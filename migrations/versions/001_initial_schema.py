"""Initial market database schema

Revision ID: 001_initial_schema
Revises: 
Create Date: 2026-11-21 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '001_initial_schema'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Market Participant
    op.create_table(
        'market_participant',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('region_id', sa.String(length=64), nullable=False),
        sa.Column('buy_enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('sell_enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    )
    op.create_index('idx_participant_region', 'market_participant', ['region_id'])

    # 2. Installation
    op.create_table(
        'installation',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('participant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('market_participant.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('capacity_max_kwh', sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column('production_max_kw', sa.Numeric(precision=12, scale=4), nullable=True),
    )
    op.create_index('idx_installation_participant', 'installation', ['participant_id'])

    # 3. Device
    device_type_enum = sa.Enum('METER', 'GENERATOR', 'BATTERY', name='device_type_enum')

    op.create_table(
        'device',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('installation_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('installation.id', ondelete='CASCADE'), nullable=False),
        sa.Column('device_type', device_type_enum, nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('selling_price_eur_kwh', sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column('production_max_kw', sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column('capacity_max_kwh', sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    )
    op.create_index('idx_device_installation', 'device', ['installation_id'])

    # 4. Wallet
    op.create_table(
        'wallet',
        sa.Column('participant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('market_participant.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('balance_eur', sa.Numeric(precision=14, scale=6), server_default=sa.text('0.000000'), nullable=False),
        sa.Column('sold_net_eur', sa.Numeric(precision=14, scale=6), server_default=sa.text('0.000000'), nullable=False),
        sa.Column('paid_net_eur', sa.Numeric(precision=14, scale=6), server_default=sa.text('0.000000'), nullable=False),
        sa.CheckConstraint('balance_eur >= 0', name='chk_wallet_balance_non_negative'),
        sa.CheckConstraint('sold_net_eur >= 0', name='chk_wallet_sold_non_negative'),
        sa.CheckConstraint('paid_net_eur >= 0', name='chk_wallet_paid_non_negative'),
    )

    # 5. Orders
    order_side_enum = sa.Enum('BUY', 'SELL', name='order_side_enum')
    order_status_enum = sa.Enum('OPEN', 'PARTIAL', 'FILLED', 'CANCELLED', 'EXPIRED', name='order_status_enum')

    op.create_table(
        'orders',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('participant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('market_participant.id', ondelete='CASCADE'), nullable=False),
        sa.Column('region_id', sa.String(length=64), nullable=False),
        sa.Column('interval_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('side', order_side_enum, nullable=False),
        sa.Column('initial_kwh', sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column('remaining_kwh', sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column('price_eur_kwh', sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column('status', order_status_enum, server_default=sa.text("'OPEN'"), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('participant_id', 'side', 'interval_start', name='uq_order_participant_side_interval'),
        sa.CheckConstraint('initial_kwh >= 0', name='chk_order_initial_kwh_non_negative'),
        sa.CheckConstraint('remaining_kwh >= 0', name='chk_order_remaining_kwh_non_negative'),
    )
    op.create_index('idx_orders_region_interval_status', 'orders', ['region_id', 'interval_start', 'status'])
    op.create_index('idx_orders_participant', 'orders', ['participant_id'])

    # 6. Trades
    op.create_table(
        'trades',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('buy_order_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('orders.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('sell_order_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('orders.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('region_id', sa.String(length=64), nullable=False),
        sa.Column('kwh', sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column('price_eur_kwh', sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column('amount_eur', sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column('executed_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('kwh > 0', name='chk_trade_kwh_positive'),
        sa.CheckConstraint('price_eur_kwh >= 0', name='chk_trade_price_non_negative'),
        sa.CheckConstraint('amount_eur >= 0', name='chk_trade_amount_non_negative'),
    )
    op.create_index('idx_trades_region_executed', 'trades', ['region_id', 'executed_at'])

    # 7. Wallet Ledger
    op.create_table(
        'wallet_ledger',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('trade_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('trades.id', ondelete='CASCADE'), nullable=False),
        sa.Column('participant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('market_participant.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('amount_eur', sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('trade_id', 'participant_id', name='uq_wallet_ledger_trade_participant'),
    )
    op.create_index('idx_ledger_participant', 'wallet_ledger', ['participant_id'])

    # 8. Interval Runs
    interval_status_enum = sa.Enum('OPEN', 'PROCESSING', 'COMPLETED', 'FAILED', name='interval_status_enum')

    op.create_table(
        'interval_runs',
        sa.Column('region_id', sa.String(length=64), primary_key=True),
        sa.Column('interval_start', sa.DateTime(timezone=True), primary_key=True),
        sa.Column('status', interval_status_enum, server_default=sa.text("'OPEN'"), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table('interval_runs')
    op.drop_table('wallet_ledger')
    op.drop_table('trades')
    op.drop_table('orders')
    op.drop_table('wallet')
    op.drop_table('device')
    op.drop_table('installation')
    op.drop_table('market_participant')

    op.execute('DROP TYPE IF EXISTS interval_status_enum CASCADE')
    op.execute('DROP TYPE IF EXISTS order_status_enum CASCADE')
    op.execute('DROP TYPE IF EXISTS order_side_enum CASCADE')
    op.execute('DROP TYPE IF EXISTS device_type_enum CASCADE')
