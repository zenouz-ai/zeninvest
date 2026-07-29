"""Dashboard API tests for baseline review endpoint (US-10.4)."""

from __future__ import annotations

from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from dashboard.backend.app.database import Base as DashboardBase
from dashboard.backend.app.routers import outcomes as outcomes_router
from src.data.models import Base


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


def test_baseline_review_endpoint(client) -> None:
    resp = client.get("/api/outcomes/baseline-review", params={"window_days": 30})
    assert resp.status_code == 200
    body = resp.json()
    assert "baseline" in body
    assert "current" in body
    assert "checklist" in body
    assert body["checklist_total"] == 8
    assert len(body["checklist"]) == 8
    first = body["checklist"][0]
    assert "metric" in first
    assert "pass" in first


def test_baseline_review_disabled_when_dashboard_off(client) -> None:
    with patch("dashboard.backend.app.routers.outcomes.settings") as mock_settings:
        mock_settings.dashboard_enabled = False
        resp = client.get("/api/outcomes/baseline-review")
        assert resp.status_code == 503


def test_baseline_review_missing_fixture_returns_503(client) -> None:
    with patch(
        "src.agents.reporting.trade_loss_review.load_baseline_fixture",
        side_effect=FileNotFoundError("baseline missing"),
    ):
        resp = client.get("/api/outcomes/baseline-review", params={"window_days": 30})
    assert resp.status_code == 503
    assert "baseline missing" in resp.json()["detail"]
