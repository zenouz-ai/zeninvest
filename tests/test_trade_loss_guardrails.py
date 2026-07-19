"""Tests for hard_exit guardrails, long-hold profit floor, and KPI buy throttle."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.data.models import Base, Order, SystemState, TradeOutcome
from src.orchestrator.main import Orchestrator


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
    session.add(SystemState(state="ACTIVE", peak_portfolio_value=10_000.0))
    session.commit()
    yield session
    session.close()


@pytest.fixture(autouse=True)
def _patch_get_session(db_session):
    targets = [
        "src.data.database.get_session",
        "src.orchestrator.main.get_session",
        "src.orchestrator.state_machine.get_session",
        "src.agents.execution.order_manager.get_session",
        "src.agents.execution.stop_loss_manager.get_session",
        "src.agents.execution.t212_client.get_session",
        "src.agents.notifications.service.get_session",
        "src.agents.strategy.engine.get_session",
        "src.utils.cost_tracker.get_session",
    ]
    patches = []
    for target in targets:
        try:
            p = patch(target, return_value=db_session)
            p.start()
            patches.append(p)
        except (AttributeError, ModuleNotFoundError):
            continue
    yield
    for p in patches:
        p.stop()


def _configure_hard_exit(orchestrator: Orchestrator) -> None:
    trading = orchestrator.settings._config.setdefault("trading", {})
    trading["hard_exit_min_loss_pct"] = -8.0
    trading["hard_exit_min_hold_days"] = 12.0
    trading["hard_exit_min_hold_hours"] = 24.0
    trading["hard_exit_deep_loss_pct"] = -12.0
    trading["stagnation_min_days"] = 12.0


def test_hard_exit_blocked_on_shallow_loss_short_hold() -> None:
    orchestrator = Orchestrator(dry_run=True)
    _configure_hard_exit(orchestrator)

    decision = {"action": "SELL", "exit_trigger_type": "hard_exit"}
    position_context = {"LOSS_US_EQ": {"pnl_pct": -4.0, "held_hours": 3 * 24}}

    allowed, code, _reason = orchestrator._evaluate_sell_guardrail(
        ticker="LOSS_US_EQ",
        decision=decision,
        position_context=position_context,
    )

    assert allowed is False
    assert code == "sell_guardrail_hard_exit_too_early"


def test_hard_exit_allowed_at_deep_loss() -> None:
    orchestrator = Orchestrator(dry_run=True)
    _configure_hard_exit(orchestrator)

    decision = {"action": "SELL", "exit_trigger_type": "hard_exit"}
    position_context = {"LOSS_US_EQ": {"pnl_pct": -13.0, "held_hours": 2 * 24}}

    allowed, code, _reason = orchestrator._evaluate_sell_guardrail(
        ticker="LOSS_US_EQ",
        decision=decision,
        position_context=position_context,
    )

    assert allowed is True
    assert code is None


def test_hard_exit_allowed_after_min_hold_days() -> None:
    orchestrator = Orchestrator(dry_run=True)
    _configure_hard_exit(orchestrator)

    decision = {"action": "SELL", "exit_trigger_type": "hard_exit"}
    position_context = {"LOSS_US_EQ": {"pnl_pct": -5.0, "held_hours": 14 * 24}}

    allowed, code, _reason = orchestrator._evaluate_sell_guardrail(
        ticker="LOSS_US_EQ",
        decision=decision,
        position_context=position_context,
    )

    assert allowed is True
    assert code is None


def test_hard_exit_blocked_within_24h_unless_deep_loss() -> None:
    orchestrator = Orchestrator(dry_run=True)
    _configure_hard_exit(orchestrator)

    decision = {"action": "SELL", "exit_trigger_type": "hard_exit"}
    position_context = {"LOSS_US_EQ": {"pnl_pct": -9.0, "held_hours": 10}}

    allowed, code, _reason = orchestrator._evaluate_sell_guardrail(
        ticker="LOSS_US_EQ",
        decision=decision,
        position_context=position_context,
    )

    assert allowed is False
    assert code == "sell_guardrail_hard_exit_min_hold"


def test_long_hold_reduced_profit_floor() -> None:
    orchestrator = Orchestrator(dry_run=True)
    trading = orchestrator.settings._config.setdefault("trading", {})
    trading["sell_min_profit_pct"] = 10.0
    trading["sell_min_profit_long_hold_days"] = 15.0
    trading["sell_min_profit_long_hold_pct"] = 7.0
    trading["pace_aware_sell_enabled"] = False

    decision = {"action": "SELL", "exit_trigger_type": "gain_realization"}
    position_context = {"WIN_US_EQ": {"pnl_pct": 8.0, "held_hours": 20 * 24}}

    allowed, code, _reason = orchestrator._evaluate_sell_guardrail(
        ticker="WIN_US_EQ",
        decision=decision,
        position_context=position_context,
    )

    assert allowed is True
    assert code is None


def test_compute_kpi_buy_throttle_active(db_session) -> None:
    orchestrator = Orchestrator(dry_run=True)
    trading = orchestrator.settings._config.setdefault("trading", {})
    trading["kpi_throttle_enabled"] = True
    trading["kpi_throttle_window_days"] = 30
    trading["kpi_throttle_big_loser_rate_max"] = 0.20
    trading["kpi_throttle_min_conviction"] = 80

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for idx in range(35):
        pnl = -5.0 if idx < 25 else 15.0
        sell_ts = now - timedelta(days=idx % 20)
        buy_ts = sell_ts - timedelta(days=5)
        buy = Order(
            ticker=f"T{idx}_US_EQ",
            action="BUY",
            order_type="market",
            quantity=10,
            price=10.0,
            value_gbp=100.0,
            status="filled",
            timestamp=buy_ts,
        )
        sell = Order(
            ticker=f"T{idx}_US_EQ",
            action="SELL",
            order_type="market",
            quantity=-10,
            price=10.0,
            value_gbp=100.0 + pnl,
            status="filled",
            timestamp=sell_ts,
        )
        db_session.add(buy)
        db_session.add(sell)
        db_session.flush()
        db_session.add(
            TradeOutcome(
                buy_order_id=buy.id,
                sell_order_id=sell.id,
                ticker=buy.ticker,
                buy_timestamp=buy_ts,
                sell_timestamp=sell_ts,
                holding_days=5.0,
                buy_value_gbp=100.0,
                sell_value_gbp=100.0 + pnl,
                pnl_gbp=pnl,
                pnl_pct=pnl,
            )
        )
    db_session.commit()

    state = orchestrator._compute_kpi_buy_throttle()

    assert state.get("active") is True
    assert state.get("min_conviction") == 80
