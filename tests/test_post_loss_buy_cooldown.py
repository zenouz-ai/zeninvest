"""Tests for post-loss BUY cooldown guardrail (C9)."""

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


def test_post_loss_buy_blocked_within_cooldown(db_session) -> None:
    orchestrator = Orchestrator(dry_run=True)
    trading = orchestrator.settings._config.setdefault("trading", {})
    trading["post_loss_buy_cooldown_enabled"] = True
    trading["post_loss_buy_cooldown_hours"] = 72
    trading["post_loss_min_loss_pct"] = 0

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    buy = Order(
        ticker="LOSS_US_EQ",
        action="BUY",
        order_type="market",
        quantity=10,
        status="filled",
        timestamp=now - timedelta(days=5),
        value_gbp=100.0,
    )
    sell = Order(
        ticker="LOSS_US_EQ",
        action="SELL",
        order_type="market",
        quantity=-10,
        status="filled",
        timestamp=now - timedelta(hours=24),
        value_gbp=90.0,
    )
    db_session.add_all([buy, sell])
    db_session.flush()
    db_session.add(
        TradeOutcome(
            buy_order_id=buy.id,
            sell_order_id=sell.id,
            ticker="LOSS_US_EQ",
            buy_timestamp=buy.timestamp,
            sell_timestamp=sell.timestamp,
            holding_days=4.0,
            buy_value_gbp=100.0,
            sell_value_gbp=90.0,
            pnl_gbp=-10.0,
            pnl_pct=-10.0,
        )
    )
    db_session.commit()

    blocked, reason = orchestrator._is_post_loss_buy_blocked("LOSS_US_EQ")

    assert blocked is True
    assert "post-loss cooldown" in reason.lower() or "cooldown" in reason.lower()


def test_post_loss_buy_allowed_after_cooldown(db_session) -> None:
    orchestrator = Orchestrator(dry_run=True)
    trading = orchestrator.settings._config.setdefault("trading", {})
    trading["post_loss_buy_cooldown_enabled"] = True
    trading["post_loss_buy_cooldown_hours"] = 72

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    buy = Order(
        ticker="OLD_US_EQ",
        action="BUY",
        order_type="market",
        quantity=10,
        status="filled",
        timestamp=now - timedelta(days=20),
        value_gbp=100.0,
    )
    sell = Order(
        ticker="OLD_US_EQ",
        action="SELL",
        order_type="market",
        quantity=-10,
        status="filled",
        timestamp=now - timedelta(days=10),
        value_gbp=90.0,
    )
    db_session.add_all([buy, sell])
    db_session.flush()
    db_session.add(
        TradeOutcome(
            buy_order_id=buy.id,
            sell_order_id=sell.id,
            ticker="OLD_US_EQ",
            buy_timestamp=buy.timestamp,
            sell_timestamp=sell.timestamp,
            holding_days=10.0,
            buy_value_gbp=100.0,
            sell_value_gbp=90.0,
            pnl_gbp=-10.0,
            pnl_pct=-10.0,
        )
    )
    db_session.commit()

    blocked, _reason = orchestrator._is_post_loss_buy_blocked("OLD_US_EQ")

    assert blocked is False
