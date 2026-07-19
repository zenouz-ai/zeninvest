"""add exit attribution fields to orders

Revision ID: b5c6d7e8f9a1
Revises: a4b5c6d7e8f9
Create Date: 2026-07-11 00:00:00.000000

Persists exit_trigger_type and deterministic_exit_reason_code on filled orders
for post-trade loss attribution (trade-loss investigation follow-up).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b5c6d7e8f9a1"
down_revision: Union[str, None] = "a4b5c6d7e8f9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("orders") as batch_op:
        batch_op.add_column(sa.Column("exit_trigger_type", sa.String(length=50), nullable=True))
        batch_op.add_column(
            sa.Column("deterministic_exit_reason_code", sa.String(length=80), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("orders") as batch_op:
        batch_op.drop_column("deterministic_exit_reason_code")
        batch_op.drop_column("exit_trigger_type")
