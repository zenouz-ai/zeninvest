"""Tests for loss attribution and guardrail telemetry reporting."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from dashboard.backend.app.database import Base as DashboardBase, Run
from src.agents.reporting.loss_attribution import (
    compute_exit_attribution,
    compute_guardrail_telemetry,
)
from src.data.models import Base, Order, StrategyDecision, TradeOutcome


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    DashboardBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


def _seed_loss_trade(
    session,
    *,
    ticker: str = "LOSS_US_EQ",
    pnl_gbp: float = -50.0,
    pnl_pct: float = -5.0,
    trigger: str = "hard_exit",
    reason: str | None = None,
    sell_days_ago: int = 5,
) -> TradeOutcome:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    buy_ts = now - timedelta(days=sell_days_ago + 10)
    sell_ts = now - timedelta(days=sell_days_ago)
    buy = Order(
        ticker=ticker,
        action="BUY",
        order_type="market",
        quantity=10,
        price=10.0,
        value_gbp=1000.0,
        status="filled",
        timestamp=buy_ts,
    )
    sell = Order(
        ticker=ticker,
        action="SELL",
        order_type="market",
        quantity=-10,
        price=9.5,
        value_gbp=1000.0 + pnl_gbp,
        status="filled",
        timestamp=sell_ts,
        exit_trigger_type=trigger,
        deterministic_exit_reason_code=reason,
    )
    session.add_all([buy, sell])
    session.flush()
    outcome = TradeOutcome(
        buy_order_id=buy.id,
        sell_order_id=sell.id,
        ticker=ticker,
        buy_timestamp=buy_ts,
        sell_timestamp=sell_ts,
        holding_days=10.0,
        buy_value_gbp=1000.0,
        sell_value_gbp=1000.0 + pnl_gbp,
        pnl_gbp=pnl_gbp,
        pnl_pct=pnl_pct,
    )
    session.add(outcome)
    session.commit()
    return outcome


def test_compute_exit_attribution_groups_by_trigger(db_session) -> None:
    _seed_loss_trade(db_session, ticker="A_US_EQ", trigger="hard_exit", reason=None, pnl_gbp=-20)
    _seed_loss_trade(db_session, ticker="B_US_EQ", trigger="gain_realization", reason=None, pnl_gbp=30, pnl_pct=3)

    report = compute_exit_attribution(db_session, window_days=30)

    assert report.total_trades == 2
    assert report.total_losses == 1
    assert len(report.rows) >= 1
    hard_row = next(r for r in report.rows if r.exit_trigger_type == "hard_exit")
    assert hard_row.loss_count == 1
    assert hard_row.trade_count == 1


def test_compute_guardrail_telemetry_from_runs_and_orders(db_session) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db_session.add(
        Run(
            cycle_id="cycle-1",
            run_type="scheduled",
            started_at=now - timedelta(days=1),
            status="completed",
            summary_json={
                "kpi_buy_throttle": {"active": True},
                "guardrail_summary": {
                    "hard_exit_blocked": 2,
                    "by_code": {"sell_guardrail_hard_exit_too_early": 2},
                    "buy_blocked_by_kpi": 1,
                    "buy_blocked_by_post_loss": 1,
                    "buy_blocked_by_substrategy": 1,
                },
            },
        )
    )
    db_session.add(
        StrategyDecision(
            timestamp=now - timedelta(hours=6),
            cycle_id="cycle-1",
            ticker="X_US_EQ",
            action="SELL",
            raw_response_json='{"decisions":[{"ticker":"X_US_EQ","action":"SELL","exit_trigger_type":"hard_exit"}]}',
        )
    )
    sell = Order(
        ticker="X_US_EQ",
        action="SELL",
        order_type="market",
        quantity=-5,
        status="filled",
        timestamp=now - timedelta(hours=5),
        exit_trigger_type="hard_exit",
    )
    db_session.add(sell)
    db_session.commit()

    telemetry = compute_guardrail_telemetry(db_session, window_days=30)

    assert telemetry.hard_exit_proposed >= 1
    assert telemetry.hard_exit_blocked == 2
    assert telemetry.hard_exit_executed >= 1
    assert telemetry.kpi_throttle_cycles == 1
    assert telemetry.buy_blocked_by_kpi == 1
    assert telemetry.buy_blocked_by_post_loss == 1
    assert telemetry.buy_blocked_by_substrategy == 1
    assert telemetry.blocked_by_code.get("sell_guardrail_hard_exit_too_early") == 2
