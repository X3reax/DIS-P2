"""Support signed monthly-reset wallets (refund if positive, invoice if negative on 1st of month).

Revision ID: 003_monthly_wallet_reset
Revises: 002_finalize_market_schema
Create Date: 2026-11-22 11:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '003_monthly_wallet_reset'
down_revision: Union[str, None] = '002_finalize_market_schema'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    settlement_type_enum = postgresql.ENUM(
        'REFUND', 'INVOICE', 'ZERO', name='settlement_type_enum', create_type=False
    )
    settlement_type_enum.create(op.get_bind(), checkfirst=True)

    op.drop_constraint('chk_wallet_balance_non_negative', 'wallet', type_='check')

    op.add_column(
        'wallet',
        sa.Column(
            'billing_period_start',
            sa.DateTime(timezone=True),
            server_default=sa.text("(date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC')"),
            nullable=False,
        ),
    )
    op.add_column('wallet', sa.Column('last_reset_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('wallet', sa.Column('last_settlement_balance_eur', sa.Numeric(precision=14, scale=6), nullable=True))
    op.add_column('wallet', sa.Column('last_settlement_type', settlement_type_enum, nullable=True))

    op.create_table(
        'wallet_monthly_resets',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('participant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('market_participant.id', ondelete='CASCADE'), nullable=False),
        sa.Column('billing_period_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('billing_period_end', sa.DateTime(timezone=True), nullable=False),
        sa.Column('closing_balance_eur', sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column('closing_sold_net_eur', sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column('closing_paid_net_eur', sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column('settlement_type', settlement_type_enum, nullable=False),
        sa.Column('reset_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('participant_id', 'billing_period_start', name='uq_wallet_reset_participant_period'),
    )
    op.create_index('idx_wallet_resets_participant', 'wallet_monthly_resets', ['participant_id'])


def downgrade() -> None:
    op.drop_index('idx_wallet_resets_participant', table_name='wallet_monthly_resets')
    op.drop_table('wallet_monthly_resets')

    op.drop_column('wallet', 'last_settlement_type')
    op.drop_column('wallet', 'last_settlement_balance_eur')
    op.drop_column('wallet', 'last_reset_at')
    op.drop_column('wallet', 'billing_period_start')

    op.create_check_constraint('chk_wallet_balance_non_negative', 'wallet', 'balance_eur >= 0')
    op.execute('DROP TYPE IF EXISTS settlement_type_enum CASCADE')
