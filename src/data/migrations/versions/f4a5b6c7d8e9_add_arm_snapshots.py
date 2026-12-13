"""add arm snapshots

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-09-27 18:20:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f4a5b6c7d8e9"
down_revision: Union[str, Sequence[str], None] = "e3f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "arm_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("arm", sa.String(length=20), nullable=False),
        sa.Column("equity_gbp", sa.Float(), nullable=False),
        sa.Column("cash_gbp", sa.Float(), nullable=True),
        sa.Column("positions_json", sa.Text(), nullable=False),
        sa.Column("modelled_cost_gbp", sa.Float(), nullable=False),
        sa.Column("start_capital_gbp", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("as_of_date", "arm", name="uq_arm_snapshots_date_arm"),
    )
    op.create_index("ix_arm_snapshots_as_of_date", "arm_snapshots", ["as_of_date"])


def downgrade() -> None:
    op.drop_index("ix_arm_snapshots_as_of_date", table_name="arm_snapshots")
    op.drop_table("arm_snapshots")
