"""add alpha_pct and benchmark_return_pct to trade_outcomes

Revision ID: c1d2e3f4a5b6
Revises: b5c6d7e8f9a1
Create Date: 2026-07-12 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c1d2e3f4a5b6"
down_revision: Union[str, Sequence[str], None] = "b5c6d7e8f9a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("trade_outcomes", sa.Column("alpha_pct", sa.Float(), nullable=True))
    op.add_column("trade_outcomes", sa.Column("benchmark_return_pct", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("trade_outcomes", "benchmark_return_pct")
    op.drop_column("trade_outcomes", "alpha_pct")
