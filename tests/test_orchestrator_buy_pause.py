"""US-14.0 — autonomous BUY pause (`trading.new_buys_enabled`).

The pause must stop every autonomous BUY while leaving SELL, REDUCE, stop
maintenance, reconciliation and reporting untouched. These tests cover the
config default, the guardrail gate, both execution backstops, and — most
importantly — proof that exits still fire while BUYs are paused.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.data.models import Base, SystemState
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


def _orchestrator(*, new_buys_enabled: bool) -> Orchestrator:
    orch = Orchestrator(dry_run=True)
    orch.settings._config.setdefault("trading", {})["new_buys_enabled"] = new_buys_enabled
    return orch


# --- config -----------------------------------------------------------------


def test_new_buys_enabled_defaults_to_true_when_key_absent() -> None:
    """Absent key stays permissive; the shipped YAML may still pause BUYs."""
    orch = Orchestrator(dry_run=True)
    trading = orch.settings._config.setdefault("trading", {})
    previous = trading.pop("new_buys_enabled", None)
    try:
        assert orch.settings.new_buys_enabled is True
    finally:
        if previous is None:
            trading.pop("new_buys_enabled", None)
        else:
            trading["new_buys_enabled"] = previous


def test_shipped_settings_yaml_keeps_buys_paused() -> None:
    """US-14.0 ops: repo ships paused until Agent v2 go-live (US-14.8)."""
    from src.utils import config as config_mod

    config_mod._settings = None
    assert Orchestrator(dry_run=True).settings.new_buys_enabled is False


@pytest.mark.parametrize("value", [True, False])
def test_new_buys_enabled_reads_config_value(value: bool) -> None:
    assert _orchestrator(new_buys_enabled=value).settings.new_buys_enabled is value


# --- guardrail gate ---------------------------------------------------------


def test_buy_is_deferred_when_paused() -> None:
    orch = _orchestrator(new_buys_enabled=False)
    decision = {"ticker": "AAPL_US_EQ", "action": "BUY", "conviction": 85}
    summary: dict[str, object] = {"buy_blocked_by_pause": 0}

    assert orch._apply_buy_pause(decision, summary) is True
    assert decision["action"] == "QUEUED"
    assert decision["guardrail_original_action"] == "BUY"
    assert decision["guardrail_reason_code"] == "buys_paused"
    assert summary["buy_blocked_by_pause"] == 1


def test_buy_is_untouched_when_not_paused() -> None:
    orch = _orchestrator(new_buys_enabled=True)
    decision = {"ticker": "AAPL_US_EQ", "action": "BUY", "conviction": 85}
    summary: dict[str, object] = {"buy_blocked_by_pause": 0}

    assert orch._apply_buy_pause(decision, summary) is False
    assert decision["action"] == "BUY"
    assert "guardrail_reason_code" not in decision
    assert summary["buy_blocked_by_pause"] == 0


def test_pause_logs_buys_paused(caplog: pytest.LogCaptureFixture) -> None:
    """Acceptance criterion: a paused cycle logs `buys_paused`."""
    orch = _orchestrator(new_buys_enabled=False)
    with caplog.at_level("INFO"):
        orch._apply_buy_pause({"ticker": "AAPL_US_EQ", "action": "BUY"}, None)

    assert "buys_paused" in caplog.text


def test_pause_counter_survives_missing_key() -> None:
    orch = _orchestrator(new_buys_enabled=False)
    summary: dict[str, object] = {}

    orch._apply_buy_pause({"ticker": "AAPL_US_EQ", "action": "BUY"}, summary)

    assert summary["buy_blocked_by_pause"] == 1


# --- exits stay live --------------------------------------------------------


@pytest.mark.parametrize("action", ["SELL", "REDUCE", "HOLD"])
def test_pause_never_touches_non_buy_decisions(action: str) -> None:
    """The whole premise of US-14.0: the book still closes while BUYs are paused."""
    orch = _orchestrator(new_buys_enabled=False)
    decision = {"ticker": "AAPL_US_EQ", "action": action, "conviction": 70}

    # Prove the decision is unchanged even when the pause is called directly, so a
    # future refactor cannot route an exit through it and stop the book closing.
    assert orch._apply_buy_pause(decision, None) is False
    assert decision["action"] == action
    assert "guardrail_reason_code" not in decision


def test_sell_guardrail_still_evaluates_while_paused() -> None:
    """Deterministic exit guardrails are unaffected by the BUY pause."""
    orch = _orchestrator(new_buys_enabled=False)
    trading = orch.settings._config.setdefault("trading", {})
    trading["hard_exit_min_loss_pct"] = -8.0
    trading["hard_exit_min_hold_days"] = 12.0
    trading["hard_exit_min_hold_hours"] = 24.0
    trading["hard_exit_deep_loss_pct"] = -12.0
    trading["stagnation_min_days"] = 12.0

    allowed, code, _reason = orch._evaluate_sell_guardrail(
        ticker="LOSS_US_EQ",
        decision={"action": "SELL", "exit_trigger_type": "hard_exit"},
        position_context={"LOSS_US_EQ": {"pnl_pct": -13.0, "held_hours": 2 * 24}},
    )

    assert allowed is True
    assert code is None


# --- execution backstop -----------------------------------------------------


def _execute_buy(orch: Orchestrator) -> dict:
    """Drive _execute_trade for a BUY with the broker and pricing stubbed out."""
    return orch._execute_trade(
        cycle_id="test-cycle",
        decision={"ticker": "AAPL_US_EQ", "action": "BUY", "conviction": 85},
        action="BUY",
        ticker="AAPL_US_EQ",
        final_alloc=5.0,
        current_value=10_000.0,
        cash_gbp=5_000.0,
        total_return_pct=0.0,
        alpha_pct=0.0,
        existing_tickers=set(),
        market_regime="NEUTRAL",
        vix=None,
        macro={},
        stocks_data=[],
        analyst_data_map={},
        av_broad_sentiment={},
        mod_result=MagicMock(consensus="APPROVED"),
        risk_verdict=MagicMock(verdict="APPROVE"),
        portfolio_data={"total_value": 10_000.0, "cash": 5_000.0, "positions": []},
    )


def test_execution_backstop_blocks_buy_when_paused() -> None:
    """Reaching execution with the pause on must still send no order."""
    orch = _orchestrator(new_buys_enabled=False)
    orch._notification_service = MagicMock()
    orch._order_manager = MagicMock()

    with patch.object(orch, "_get_current_price", return_value=150.0), \
            patch.object(orch, "_compute_fx_price_gbp", return_value=120.0):
        entry = _execute_buy(orch)

    assert entry is not None
    assert entry["execution"]["status"] == "skipped"
    assert entry["execution"]["reason"] == "buys_paused"
    assert entry["reason_code"] == "buys_paused"
    assert entry["execution"]["quantity"] == 0
    orch._order_manager.execute_trade.assert_not_called()


def test_execution_backstop_allows_buy_when_enabled() -> None:
    """The backstop is inert when buying is enabled — it never blocks normal flow."""
    orch = _orchestrator(new_buys_enabled=True)
    orch._notification_service = MagicMock()
    orch._order_manager = MagicMock()

    with patch.object(orch, "_get_current_price", return_value=150.0), \
            patch.object(orch, "_compute_fx_price_gbp", return_value=120.0):
        entry = _execute_buy(orch)

    assert (entry or {}).get("reason_code") != "buys_paused"


def test_enforce_buy_pause_cancels_resting_autonomous_orders() -> None:
    orch = _orchestrator(new_buys_enabled=False)
    orch._order_manager = MagicMock()
    orch._order_manager.cancel_pending_autonomous_buys.return_value = {
        "status": "ok",
        "cancelled": ["auto-1"],
    }

    result = orch.enforce_buy_pause()

    assert result["cancelled"] == ["auto-1"]
    orch._order_manager.cancel_pending_autonomous_buys.assert_called_once_with(
        reason="Cancelled because trading.new_buys_enabled is false",
    )


def test_enforce_buy_pause_refuses_when_switch_is_enabled() -> None:
    orch = _orchestrator(new_buys_enabled=True)
    orch._order_manager = MagicMock()

    result = orch.enforce_buy_pause()

    assert result["status"] == "not_paused"
    orch._order_manager.cancel_pending_autonomous_buys.assert_not_called()


def test_cycle_cleans_resting_buys_before_paused_early_return() -> None:
    """The broker cleanup must run even when the ordinary cycle is already paused."""
    orch = _orchestrator(new_buys_enabled=False)
    orch.dry_run = False
    orch.state_machine = MagicMock(is_paused=True)
    orch._notification_service = MagicMock()
    orch.attribution_service = MagicMock()
    orch.attribution_service.resolve_active_episode_ids.return_value = []
    cleanup = {"status": "ok", "cancelled": ["auto-1"]}

    with patch("src.orchestrator.main.acquire_runtime_lock", return_value=MagicMock()), \
            patch("src.orchestrator.main.DASHBOARD_AVAILABLE", False), \
            patch("src.orchestrator.main.get_degradation_level"), \
            patch("src.orchestrator.main.get_cost_summary", return_value={}), \
            patch("src.orchestrator.main.fetch_slow_calls_for_cycle", return_value=[]), \
            patch("src.orchestrator.main.persist_latency_spans"), \
            patch.object(orch, "enforce_buy_pause", return_value=cleanup) as enforce, \
            patch.object(orch, "_capture_audit_baselines", return_value={}), \
            patch.object(orch, "_build_cycle_fingerprints", return_value={}), \
            patch.object(orch, "_upsert_cycle_context_snapshot"), \
            patch.object(orch, "_build_cycle_summary_payload", return_value={}), \
            patch.object(orch, "_build_cycle_audit_entries", return_value=[]), \
            patch.object(orch, "_persist_run_dataset_audits", return_value={}), \
            patch.object(orch, "_emit_degraded_run_event"):
        result = orch.run_cycle("scheduled-test-cycle")

    assert result["status"] == "paused"
    assert result["buy_pause_order_cleanup"] == cleanup
    enforce.assert_called_once_with()


def test_cycle_continues_when_buy_pause_cleanup_raises() -> None:
    """Unexpected cleanup errors must not abort exits/stops for the cycle."""
    orch = _orchestrator(new_buys_enabled=False)
    orch.dry_run = False
    orch.state_machine = MagicMock(is_paused=True)
    orch._notification_service = MagicMock()
    orch.attribution_service = MagicMock()
    orch.attribution_service.resolve_active_episode_ids.return_value = []

    with patch("src.orchestrator.main.acquire_runtime_lock", return_value=MagicMock()), \
            patch("src.orchestrator.main.DASHBOARD_AVAILABLE", False), \
            patch("src.orchestrator.main.get_degradation_level"), \
            patch("src.orchestrator.main.get_cost_summary", return_value={}), \
            patch("src.orchestrator.main.fetch_slow_calls_for_cycle", return_value=[]), \
            patch("src.orchestrator.main.persist_latency_spans"), \
            patch.object(
                orch, "enforce_buy_pause", side_effect=RuntimeError("broker blip")
            ) as enforce, \
            patch.object(orch, "_capture_audit_baselines", return_value={}), \
            patch.object(orch, "_build_cycle_fingerprints", return_value={}), \
            patch.object(orch, "_upsert_cycle_context_snapshot"), \
            patch.object(orch, "_build_cycle_summary_payload", return_value={}), \
            patch.object(orch, "_build_cycle_audit_entries", return_value=[]), \
            patch.object(orch, "_persist_run_dataset_audits", return_value={}), \
            patch.object(orch, "_emit_degraded_run_event"):
        result = orch.run_cycle("scheduled-test-cycle")

    assert result["status"] == "paused"
    assert result["buy_pause_order_cleanup"]["status"] == "failed"
    assert "broker blip" in result["buy_pause_order_cleanup"]["error"]
    assert any(
        str(err).startswith("buy_pause_order_cleanup:failed")
        for err in result.get("errors", [])
    )
    enforce.assert_called_once_with()
