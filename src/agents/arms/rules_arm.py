"""Live Rules arm. Decisions come from the same ``RulesPolicy`` as the backtest.

The Agent arm, when it exists, replaces the seven memo fields and nothing else.
This module does not submit broker orders.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Sequence

from src.agents.arms.policy import Book, PolicyOrder, RankView, RulesPolicy
from src.backtesting.runner import engine_config

# The only fields the Agent overlay is allowed to replace.
MEMO_FIELDS = (
    "size_pct",
    "confidence",
    "invalidation_level",
    "invalidation_condition",
    "target_price",
    "review_date",
    "horizon_days",
)


def rules_policy(config: dict[str, Any] | None = None) -> RulesPolicy:
    """The policy object the backtest engine constructs from the same config."""
    cfg = config or engine_config()
    return RulesPolicy(
        rank_n=int(cfg.get("rank_n", 12)),
        min_hold=int(cfg.get("min_hold", 10)),
        trend_break_days=int(cfg.get("trend_break_days", 200)),
        ten_week_low=bool(cfg.get("ten_week_low", True)),
        rebalance=str(cfg.get("rebalance", "monthly")),
        max_new_per_day=int(cfg.get("max_new_per_day", 5)),
        atr_stop_mult=float(cfg.get("atr_stop_mult", 2.5)),
        min_stop_distance_pct=float(cfg.get("min_stop_distance_pct", 3.0)),
        max_stop_distance_pct=float(cfg.get("max_stop_distance_pct", 15.0)),
        vol_target_annual=float(cfg.get("vol_target_annual", 0.15)),
        correlation_penalty=float(cfg.get("correlation_penalty", 0.5)),
        min_position_pct=float(cfg.get("min_position_pct", 2.0)),
        max_position_pct=float(cfg.get("max_position_pct", 15.0)),
        cash_floor_pct=float(cfg.get("cash_floor_pct", 10.0)),
        exit_rank_mult=float(cfg.get("exit_rank_mult", 2.0)),
    )


def decide(
    day: date,
    rankings: Sequence[RankView],
    book: Book,
    bars: dict[str, dict],
    config: dict[str, Any] | None = None,
) -> list[PolicyOrder]:
    """One daily decision. Identical to ``BacktestEngine.policy.decide``."""
    return rules_policy(config).decide(day, rankings, book, bars)


def memo_values(order: PolicyOrder) -> dict[str, Any]:
    """The seven registered fields. Everything else on the order is shared."""
    return {name: getattr(order.memo, name) for name in MEMO_FIELDS}
