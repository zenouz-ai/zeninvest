"""Build the Rules-arm engine config from the single settings blocks."""

from __future__ import annotations

from typing import Any

from src.utils.config import get_settings


def engine_config(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Settings are the source of weights, costs, cadence, and sizing bounds.

    A YAML file may set the window and the seed. It cannot turn the quality
    factor on: that key is dropped and the remaining weights are what the
    engine renormalises.
    """
    settings = get_settings()
    config: dict[str, Any] = {
        "policy": "rules",
        "seed": 42,
        "initial_cash": 50_000.0,
        "slippage_bps": settings.backtest_slippage_bps,
        "fx_round_trip_pct": settings.backtest_fx_round_trip_pct,
        "rank_n": settings.arms_rules_rank_n,
        "min_hold": settings.ledger_min_hold_trading_days,
        "max_new_per_day": settings.arms_max_new_positions_per_day,
        "rebalance": settings.arms_rebalance_cadence,
        "atr_stop_mult": settings.ledger_atr_stop_mult,
        "min_stop_distance_pct": settings.min_stop_distance_pct,
        "max_stop_distance_pct": settings.max_stop_distance_pct,
        "vol_target_annual": settings.ledger_vol_target_annual,
        "correlation_penalty": settings.ledger_correlation_penalty,
        "min_position_pct": settings.min_position_pct,
        "max_position_pct": settings.max_position_pct,
        "liquidity_floor_gbp": settings.ranking_liquidity_floor_gbp,
        "cash_floor_pct": settings.cash_floor_pct,
        "exit_rank_mult": settings.arms_rules_exit_rank_mult,
        "min_order_value_gbp": settings.min_order_value_gbp,
        "trend_break_days": settings.ledger_trend_break_lookback_days,
        "ten_week_low": settings.ledger_ten_week_low_exit,
        "weights": dict(settings.ranking_weights),
        "quality": "off",
        "start_date": settings.backtest_start,
    }
    if overrides:
        config.update(overrides)
    weights = {str(key): float(value) for key, value in dict(config.get("weights") or {}).items()}
    weights.pop("quality", None)
    config["weights"] = weights
    config["quality"] = "off"
    return config
