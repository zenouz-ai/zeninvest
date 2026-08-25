"""Tests for per-trade alpha calculator (US-11.1)."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.data.models import Base, TradeOutcome
from src.learning.evaluation.alpha_calculator import (
    backfill_trade_outcome_alpha,
    compute_trade_alpha,
    populate_outcome_alpha,
)
from src.learning.evaluation.gates import check_promotion_gates
from src.learning.evaluation.policies import PolicyId


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


def _outcome(*, pnl_pct: float = 5.0) -> TradeOutcome:
    buy = datetime(2026, 1, 1, tzinfo=timezone.utc)
    sell = datetime(2026, 1, 15, tzinfo=timezone.utc)
    return TradeOutcome(
        buy_order_id=1,
        sell_order_id=2,
        ticker="AAPL_US_EQ",
        buy_timestamp=buy,
        sell_timestamp=sell,
        holding_days=14.0,
        buy_value_gbp=100.0,
        sell_value_gbp=105.0,
        pnl_gbp=5.0,
        pnl_pct=pnl_pct,
    )


def test_compute_trade_alpha_positive_pnl_negative_alpha() -> None:
    outcome = _outcome(pnl_pct=3.0)
    with patch(
        "src.learning.evaluation.alpha_calculator.benchmark_return_pct",
        return_value=5.0,
    ):
        alpha, bench = compute_trade_alpha(outcome, benchmark_ticker="^GSPC")
    assert bench == 5.0
    assert alpha == -2.0


def test_populate_outcome_alpha_persists(db_session) -> None:
    outcome = _outcome(pnl_pct=10.0)
    db_session.add(outcome)
    db_session.commit()

    with patch(
        "src.learning.evaluation.alpha_calculator.benchmark_return_pct",
        return_value=4.0,
    ), patch("src.learning.evaluation.alpha_calculator.get_settings") as mock_settings:
        mock_settings.return_value.learning_compute_alpha_enabled = True
        mock_settings.return_value.benchmark_ticker = "^GSPC"
        updated = populate_outcome_alpha(outcome, session=db_session, commit=True)

    assert updated is True
    assert outcome.alpha_pct == 6.0
    assert outcome.benchmark_return_pct == 4.0


def test_backfill_respects_kill_switch(db_session) -> None:
    outcome = _outcome()
    db_session.add(outcome)
    db_session.commit()

    with patch("src.learning.evaluation.alpha_calculator.get_settings") as mock_settings:
        mock_settings.return_value.learning_compute_alpha_enabled = False
        summary = backfill_trade_outcome_alpha(db_session, dry_run=True)

    assert summary["updated"] == 0


def test_tier3_gate_fails_on_negative_mean_alpha() -> None:
    evaluation = {
        "run_id": "eval-test",
        "policies": {
            PolicyId.CHAMPION_AS_IS.value: {"realized_n": 800},
            PolicyId.CHALLENGER_COMBINED.value: {
                "net_counterfactual_gbp": 100.0,
                "mean_alpha_pct": -0.5,
            },
        },
        "rl_ope": {},
    }
    train_metrics = {
        "gbm": {
            "aggregate_metrics": {"n_folds": 3, "per_class_recall": {"big_loser": 0.4, "big_winner": 0.4}},
            "decile_lift": [{"decile": 10, "lift_pct": 5.0}],
        },
        "baselines": {"class_priors": {"big_loser": 0.2}},
        "stall": {"aggregate_metrics": {"auc": 0.6}},
    }
    report = check_promotion_gates(
        evaluation_metrics=evaluation,
        train_metrics=train_metrics,
        closed_trades=800,
        compute_alpha_enabled=True,
    )
    tier3 = next(t for t in report.tiers if t.tier_id == "influence_review")
    assert tier3.passed is False
    assert any("Mean alpha" in reason for reason in tier3.reasons)


def test_nearest_close_helper() -> None:
    from src.learning.evaluation.alpha_calculator import _nearest_close

    idx = pd.to_datetime(["2026-01-01", "2026-01-10", "2026-01-20"])
    closes = pd.Series([100.0, 110.0, 120.0], index=idx)
    val = _nearest_close(closes, datetime(2026, 1, 12, tzinfo=timezone.utc))
    assert val == 110.0
