"""Dashboard API tests for exit attribution and guardrail telemetry."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from dashboard.backend.app.database import Base as DashboardBase, Run
from dashboard.backend.app.routers import outcomes as outcomes_router
from src.data.models import Base, Order, TradeOutcome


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


@pytest.fixture
def client(db_session):
    app = FastAPI()
    app.include_router(outcomes_router.router, prefix="/api/outcomes")
    with patch("src.data.database.get_session", return_value=db_session), patch(
        "dashboard.backend.app.routers.outcomes.get_session",
        return_value=db_session,
    ), patch("dashboard.backend.app.routers.outcomes.settings") as mock_settings:
        mock_settings.dashboard_enabled = True
        yield TestClient(app)


def _seed_trade(db_session) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    buy = Order(
        ticker="T_US_EQ",
        action="BUY",
        order_type="market",
        quantity=10,
        status="filled",
        timestamp=now - timedelta(days=15),
        value_gbp=500.0,
    )
    sell = Order(
        ticker="T_US_EQ",
        action="SELL",
        order_type="market",
        quantity=-10,
        status="filled",
        timestamp=now - timedelta(days=5),
        value_gbp=450.0,
        exit_trigger_type="hard_exit",
        deterministic_exit_reason_code="manual_or_strategy",
    )
    db_session.add_all([buy, sell])
    db_session.flush()
    db_session.add(
        TradeOutcome(
            buy_order_id=buy.id,
            sell_order_id=sell.id,
            ticker="T_US_EQ",
            buy_timestamp=buy.timestamp,
            sell_timestamp=sell.timestamp,
            holding_days=10.0,
            buy_value_gbp=500.0,
            sell_value_gbp=450.0,
            pnl_gbp=-50.0,
            pnl_pct=-10.0,
        )
    )
    db_session.commit()


def test_attribution_endpoint(client, db_session) -> None:
    _seed_trade(db_session)
    resp = client.get("/api/outcomes/attribution", params={"window_days": 30})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_trades"] == 1
    assert body["total_losses"] == 1
    assert len(body["rows"]) >= 1


def test_guardrails_endpoint(client, db_session) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db_session.add(
        Run(
            cycle_id="c1",
            run_type="scheduled",
            started_at=now,
            status="completed",
            summary_json={"guardrail_summary": {"hard_exit_blocked": 1, "by_code": {}}},
        )
    )
    db_session.commit()

    resp = client.get("/api/outcomes/guardrails", params={"window_days": 30})
    assert resp.status_code == 200
    body = resp.json()
    assert body["hard_exit_blocked"] == 1
    assert "buy_blocked_by_post_loss" in body


def test_attribution_disabled_when_dashboard_off(client) -> None:
    with patch("dashboard.backend.app.routers.outcomes.settings") as mock_settings:
        mock_settings.dashboard_enabled = False
        resp = client.get("/api/outcomes/attribution")
        assert resp.status_code == 503
