"""Tests for hold-aware protective stop sizing (Wave 1, 2026-08-24)."""

from datetime import datetime, timedelta, timezone

from src.agents.execution.protective_stop import (
    clamp_stop_price,
    effective_stop_loss_pct,
    holding_days_from_events,
    is_profit_side_stop,
    lot_state_from_events,
    should_widen_premature_loss_stop,
    unrealized_pnl_pct,
)


def test_holding_days_first_buy_after_sell():
    now = datetime(2026, 8, 24, tzinfo=timezone.utc)
    events = [
        (now - timedelta(days=40), "BUY"),
        (now - timedelta(days=20), "SELL"),
        (now - timedelta(days=3), "BUY"),
    ]
    days = holding_days_from_events(events, now=now)
    assert days is not None
    assert abs(days - 3.0) < 0.01


def test_holding_days_none_without_buy():
    now = datetime(2026, 8, 24, tzinfo=timezone.utc)
    assert holding_days_from_events([(now, "SELL")], now=now) is None
    assert holding_days_from_events([], now=now) is None


def test_effective_stop_disabled_uses_requested():
    assert (
        effective_stop_loss_pct(
            holding_days=1,
            requested_pct=-8,
            default_pct=-12,
            early_pct=-20,
            early_hold_days=12,
            enabled=False,
        )
        == -8
    )


def test_effective_stop_young_lot_never_tighter_than_early_floor():
    assert (
        effective_stop_loss_pct(
            holding_days=2,
            requested_pct=-8,
            default_pct=-12,
            early_pct=-20,
            early_hold_days=12,
            enabled=True,
        )
        == -20
    )
    # LLM may still request a *wider* stop
    assert (
        effective_stop_loss_pct(
            holding_days=2,
            requested_pct=-25,
            default_pct=-12,
            early_pct=-20,
            early_hold_days=12,
            enabled=True,
        )
        == -25
    )


def test_effective_stop_mature_lot_uses_default_floor():
    assert (
        effective_stop_loss_pct(
            holding_days=12,
            requested_pct=-8,
            default_pct=-12,
            early_pct=-20,
            early_hold_days=12,
            enabled=True,
        )
        == -12
    )


def test_effective_stop_unknown_hold_treated_as_mature():
    assert (
        effective_stop_loss_pct(
            holding_days=None,
            requested_pct=None,
            default_pct=-12,
            early_pct=-20,
            early_hold_days=12,
            enabled=True,
            unknown_hold_is_mature=True,
        )
        == -12
    )


def test_effective_stop_new_buy_unknown_not_mature():
    assert (
        effective_stop_loss_pct(
            holding_days=0,
            requested_pct=-10,
            default_pct=-12,
            early_pct=-20,
            early_hold_days=12,
            enabled=True,
            unknown_hold_is_mature=False,
        )
        == -20
    )


def test_clamp_stop_price_widens_tight_stop():
    # 12% stop at 88 is tighter than -20% floor at 80
    assert clamp_stop_price(100.0, 88.0, -20.0) == 80.0
    # already wider stays
    assert clamp_stop_price(100.0, 75.0, -20.0) == 75.0


def test_lot_state_tracks_entry_and_resets_on_sell():
    now = datetime(2026, 8, 24, tzinfo=timezone.utc)
    events = [
        (now - timedelta(days=40), "BUY", 50.0),
        (now - timedelta(days=20), "SELL", 40.0),
        (now - timedelta(days=3), "BUY", 100.0),
    ]
    days, entry = lot_state_from_events(events, now=now)
    assert days is not None
    assert abs(days - 3.0) < 0.01
    assert entry == 100.0


def test_profit_side_stop_is_above_entry():
    assert is_profit_side_stop(110.0, 100.0) is True
    assert is_profit_side_stop(88.0, 100.0) is False
    assert is_profit_side_stop(110.0, None) is False


def test_should_widen_only_premature_loss_stop():
    # Premature −12% vs −20% entry floor
    assert should_widen_premature_loss_stop(88.0, entry_price=100.0, stop_loss_pct=-20.0) is True
    # Already at entry floor — do not ratchet with last
    assert should_widen_premature_loss_stop(80.0, entry_price=100.0, stop_loss_pct=-20.0) is False
    # Profit-lock above entry must not be lowered
    assert should_widen_premature_loss_stop(110.0, entry_price=100.0, stop_loss_pct=-20.0) is False
    # No entry → do not guess
    assert should_widen_premature_loss_stop(88.0, entry_price=None, stop_loss_pct=-20.0) is False


def test_unrealized_pnl_pct_prefers_wallet_impact():
    assert (
        unrealized_pnl_pct({
            "walletImpact": {"totalCost": 1000.0, "unrealizedProfitLoss": 250.0},
            "currentPrice": 100.0,
            "averagePrice": 90.0,
        })
        == 25.0
    )


def test_unrealized_pnl_pct_uses_explicit_snapshot_pct():
    assert unrealized_pnl_pct({"pnl_pct": -2.5, "currentPrice": 100.0}) == -2.5


def test_unrealized_pnl_pct_uses_native_average_vs_last():
    assert unrealized_pnl_pct({"currentPrice": 110.0, "averagePrice": 100.0}) == 10.0


def test_unrealized_pnl_pct_unknown_fails_closed():
    assert unrealized_pnl_pct({"currentPrice": 100.0, "quantity": 10}) is None
    assert unrealized_pnl_pct({"walletImpact": {"totalCost": 0, "unrealizedProfitLoss": 0}}) is None
