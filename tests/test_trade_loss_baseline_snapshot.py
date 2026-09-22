"""Tests for trade-loss baseline snapshot and checklist (US-10.4)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.agents.reporting.trade_loss_review import (
    build_baseline_review_report,
    build_checklist,
    count_early_shallow_loss_cuts,
    load_baseline_fixture,
    write_baseline_snapshot,
)
from scripts import trade_loss_baseline_snapshot as snapshot_cli
from dashboard.backend.app.database import Base as DashboardBase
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


def test_load_baseline_fixture() -> None:
    baseline = load_baseline_fixture()
    assert baseline["baseline_date"] == "2026-07-11"
    assert "targets_4w" in baseline


def test_load_baseline_fixture_missing(tmp_path) -> None:
    missing = tmp_path / "missing_baseline.json"
    try:
        load_baseline_fixture(missing)
        raise AssertionError("expected FileNotFoundError")
    except FileNotFoundError as exc:
        assert "missing_baseline.json" in str(exc)


def test_build_checklist_pass_fail() -> None:
    baseline = load_baseline_fixture()
    current = {
        "win_rate_pct": 50.0,
        "big_loser_rate": 0.25,
        "big_winner_hit_rate": 0.30,
        "expectancy_gbp": 1.0,
        "avg_loss_hold_days": 12.0,
        "early_shallow_loss_cuts": 2,
        "kpi_throttle_needed": False,
        "kpi_throttle_observed": False,
        "total_pnl_gbp": -50.0,
    }
    items = build_checklist(baseline, current)
    by_metric = {item.metric: item.pass_ for item in items}
    assert by_metric["win_rate_pct"] is True
    assert by_metric["big_loser_rate"] is True
    assert by_metric["total_pnl_gbp"] is False


def test_count_early_shallow_loss_cuts(db_session) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    buy = Order(
        ticker="T_US_EQ",
        action="BUY",
        order_type="market",
        quantity=10,
        status="filled",
        timestamp=now - timedelta(days=3),
        value_gbp=500.0,
    )
    sell = Order(
        ticker="T_US_EQ",
        action="SELL",
        order_type="market",
        quantity=-10,
        status="filled",
        timestamp=now - timedelta(days=1),
        value_gbp=490.0,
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
            holding_days=2.0,
            buy_value_gbp=500.0,
            sell_value_gbp=490.0,
            pnl_gbp=-10.0,
            pnl_pct=-2.0,
        )
    )
    db_session.commit()

    count = count_early_shallow_loss_cuts(db_session, window_days=30)
    assert count == 1


def test_write_baseline_snapshot(tmp_path, db_session) -> None:
    out = write_baseline_snapshot(db_session, output_dir=tmp_path, window_days=30)
    assert out.exists()
    payload = json.loads(out.read_text())
    assert "checklist" in payload
    assert payload["checklist_total"] == 8


def test_build_baseline_review_report_shape(db_session) -> None:
    report = build_baseline_review_report(db_session, window_days=30)
    data = report.to_dict()
    assert data["checklist_total"] == len(data["checklist"])


def test_historical_snapshot_excludes_trades_after_reference_time(db_session) -> None:
    reference = datetime(2026, 9, 8, 23, 59, tzinfo=timezone.utc)
    buy = Order(
        ticker="FUTURE_US_EQ",
        action="BUY",
        order_type="market",
        quantity=1,
        status="filled",
        timestamp=reference.replace(tzinfo=None) - timedelta(days=2),
        value_gbp=100.0,
    )
    sell = Order(
        ticker="FUTURE_US_EQ",
        action="SELL",
        order_type="market",
        quantity=-1,
        status="filled",
        timestamp=reference.replace(tzinfo=None) + timedelta(days=1),
        value_gbp=90.0,
    )
    db_session.add_all([buy, sell])
    db_session.flush()
    db_session.add(
        TradeOutcome(
            buy_order_id=buy.id,
            sell_order_id=sell.id,
            ticker="FUTURE_US_EQ",
            buy_timestamp=buy.timestamp,
            sell_timestamp=sell.timestamp,
            holding_days=3.0,
            buy_value_gbp=100.0,
            sell_value_gbp=90.0,
            pnl_gbp=-10.0,
            pnl_pct=-10.0,
        )
    )
    db_session.commit()

    report = build_baseline_review_report(
        db_session,
        window_days=30,
        reference_ts=reference,
    )

    assert report.current["as_of"] == "2026-09-08"
    assert report.current["closed_trades"] == 0


def test_snapshot_cli_stdout_is_pure_json(monkeypatch, tmp_path, capsys) -> None:
    payload_path = tmp_path / "snapshot_2026-09-08.json"
    payload_path.write_text('{"current": {"as_of": "2026-09-08"}}')
    fake_session = MagicMock()
    monkeypatch.setattr(snapshot_cli, "get_session", lambda: fake_session)
    monkeypatch.setattr(snapshot_cli, "write_baseline_snapshot", lambda *args, **kwargs: payload_path)
    monkeypatch.setattr(
        snapshot_cli.sys,
        "argv",
        ["trade_loss_baseline_snapshot.py", "--stdout", "--as-of", "2026-09-08"],
    )

    assert snapshot_cli.main() == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"current": {"as_of": "2026-09-08"}}
    assert "Wrote" in captured.err
    fake_session.close.assert_called_once()
