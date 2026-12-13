"""add universe ranking tables

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-09-22 10:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d2e3f4a5b6c7"
down_revision: Union[str, Sequence[str], None] = "c1d2e3f4a5b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "universe_rankings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("ticker", sa.String(length=50), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("composite", sa.Float(), nullable=True),
        sa.Column("features_json", sa.Text(), nullable=False),
        sa.Column("excluded_reason", sa.String(length=50), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("as_of_date", "ticker", name="uq_universe_rankings_date_ticker"),
    )
    op.create_index("ix_universe_rankings_as_of_date", "universe_rankings", ["as_of_date"])
    op.create_index("ix_universe_rankings_ticker", "universe_rankings", ["ticker"])

    op.create_table(
        "industry_leaderboard",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("industry", sa.String(length=150), nullable=False),
        sa.Column("relative_strength", sa.Float(), nullable=False),
        sa.Column("breadth_pct", sa.Float(), nullable=False),
        sa.Column("members_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("as_of_date", "industry", name="uq_industry_leaderboard_date_industry"),
    )
    op.create_index("ix_industry_leaderboard_as_of_date", "industry_leaderboard", ["as_of_date"])

    op.create_table(
        "earnings_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ticker", sa.String(length=50), nullable=False),
        sa.Column("announcement_date", sa.Date(), nullable=False),
        sa.Column("observed_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ticker", "announcement_date", name="uq_earnings_events_ticker_date"),
    )
    op.create_index("ix_earnings_events_ticker", "earnings_events", ["ticker"])
    op.create_index("ix_earnings_events_announcement_date", "earnings_events", ["announcement_date"])

    op.create_table(
        "instrument_fundamentals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ticker", sa.String(length=50), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("roe", sa.Float(), nullable=True),
        sa.Column("op_margin", sa.Float(), nullable=True),
        sa.Column("debt_equity", sa.Float(), nullable=True),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ticker", "as_of_date", name="uq_instrument_fundamentals_ticker_date"),
    )
    op.create_index("ix_instrument_fundamentals_ticker", "instrument_fundamentals", ["ticker"])
    op.create_index("ix_instrument_fundamentals_as_of_date", "instrument_fundamentals", ["as_of_date"])


def downgrade() -> None:
    op.drop_table("instrument_fundamentals")
    op.drop_table("earnings_events")
    op.drop_table("industry_leaderboard")
    op.drop_table("universe_rankings")
