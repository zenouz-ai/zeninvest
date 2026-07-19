#!/usr/bin/env python3
"""Grid-search exit parameters against closed trade_outcomes (counterfactual sensitivity).

Replays historical realized trades and estimates how exit guardrails would have
classified early discretionary loss cuts vs allowed exits. Does not require price
paths — uses realized PnL and holding period only.

Usage:
    poetry run python scripts/exit_parameter_grid.py
    poetry run python scripts/exit_parameter_grid.py --window-days 30
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from itertools import product

from src.agents.reporting.realized_trades import realized_trade_outcomes_query
from src.data.database import get_session
from src.data.models import Order, TradeOutcome


@dataclass(frozen=True)
class ExitParams:
    hard_exit_min_loss_pct: float
    hard_exit_min_hold_days: float
    sell_min_profit_pct: float
    sell_min_profit_long_hold_pct: float
    sell_min_profit_long_hold_days: float


@dataclass
class GridRow:
    params: ExitParams
    total_trades: int
    blocked_early_loss_cuts: int
    blocked_pnl_gbp: float
    allowed_pnl_gbp: float
    allowed_win_rate: float


def _is_early_discretionary_loss(
    outcome: TradeOutcome,
    sell_order: Order | None,
    *,
    min_loss_pct: float,
    min_hold_days: float,
) -> bool:
    if outcome.pnl_gbp is None or outcome.pnl_gbp >= 0:
        return False
    hold = float(outcome.holding_days or 0.0)
    pnl_pct = float(outcome.pnl_pct or 0.0)
    if hold >= min_hold_days:
        return False
    if pnl_pct <= min_loss_pct:
        return False
    if sell_order is None or sell_order.order_type != "market":
        return False
    code = sell_order.deterministic_exit_reason_code
    if code in {"stagnation_exit", "slow_bleed_exit", "small_position_cleanup"}:
        return False
    return True


def _would_block_hard_exit(outcome: TradeOutcome, params: ExitParams) -> bool:
    return _is_early_discretionary_loss(
        outcome,
        None,
        min_loss_pct=params.hard_exit_min_loss_pct,
        min_hold_days=params.hard_exit_min_hold_days,
    )


def evaluate_grid(
    outcomes: list[TradeOutcome],
    orders_by_id: dict[int, Order],
    params: ExitParams,
) -> GridRow:
    blocked = 0
    blocked_pnl = 0.0
    allowed_pnl = 0.0
    allowed_wins = 0
    allowed_n = 0

    for outcome in outcomes:
        sell = orders_by_id.get(int(outcome.sell_order_id))
        is_early = _is_early_discretionary_loss(
            outcome,
            sell,
            min_loss_pct=params.hard_exit_min_loss_pct,
            min_hold_days=params.hard_exit_min_hold_days,
        )
        pnl = float(outcome.pnl_gbp or 0.0)
        if is_early:
            blocked += 1
            blocked_pnl += pnl
        else:
            allowed_n += 1
            allowed_pnl += pnl
            if pnl > 0:
                allowed_wins += 1

    win_rate = (allowed_wins / allowed_n) if allowed_n else 0.0
    return GridRow(
        params=params,
        total_trades=len(outcomes),
        blocked_early_loss_cuts=blocked,
        blocked_pnl_gbp=round(blocked_pnl, 2),
        allowed_pnl_gbp=round(allowed_pnl, 2),
        allowed_win_rate=round(win_rate, 4),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Exit parameter grid search on trade_outcomes")
    parser.add_argument("--window-days", type=int, default=30, help="Only include trades closed within N days")
    args = parser.parse_args()

    hard_loss_grid = [-6.0, -8.0, -10.0]
    min_hold_grid = [10.0, 12.0, 15.0]
    profit_floor_grid = [7.0, 10.0]
    long_hold_profit_grid = [5.0, 7.0]

    session = get_session()
    try:
        from datetime import datetime, timedelta, timezone

        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=args.window_days)
        outcomes = (
            realized_trade_outcomes_query(session)
            .filter(TradeOutcome.sell_timestamp >= cutoff)
            .all()
        )
        order_ids = {o.sell_order_id for o in outcomes} | {o.buy_order_id for o in outcomes}
        orders = session.query(Order).filter(Order.id.in_(order_ids)).all() if order_ids else []
        orders_by_id = {int(o.id): o for o in orders}

        rows: list[GridRow] = []
        for hard_loss, min_hold, profit_floor, long_profit in product(
            hard_loss_grid,
            min_hold_grid,
            profit_floor_grid,
            long_hold_profit_grid,
        ):
            params = ExitParams(
                hard_exit_min_loss_pct=hard_loss,
                hard_exit_min_hold_days=min_hold,
                sell_min_profit_pct=profit_floor,
                sell_min_profit_long_hold_pct=long_profit,
                sell_min_profit_long_hold_days=15.0,
            )
            rows.append(evaluate_grid(outcomes, orders_by_id, params))

        rows.sort(key=lambda r: (r.allowed_pnl_gbp, r.allowed_win_rate), reverse=True)

        print(f"Exit parameter grid ({len(outcomes)} closed trades, last {args.window_days}d)\n")
        print(
            "hard_loss  min_hold  profit_floor  long_profit  blocked  blocked_pnl  allowed_pnl  allowed_win%"
        )
        print("-" * 95)
        for row in rows[:12]:
            p = row.params
            print(
                f"{p.hard_exit_min_loss_pct:>8.1f}  "
                f"{p.hard_exit_min_hold_days:>7.0f}  "
                f"{p.sell_min_profit_pct:>11.1f}  "
                f"{p.sell_min_profit_long_hold_pct:>10.1f}  "
                f"{row.blocked_early_loss_cuts:>7d}  "
                f"{row.blocked_pnl_gbp:>11.2f}  "
                f"{row.allowed_pnl_gbp:>11.2f}  "
                f"{row.allowed_win_rate * 100:>13.1f}"
            )

        best = rows[0] if rows else None
        if best:
            p = best.params
            print(
                f"\nBest allowed_pnl combo: hard_loss={p.hard_exit_min_loss_pct}, "
                f"min_hold={p.hard_exit_min_hold_days}, profit_floor={p.sell_min_profit_pct}, "
                f"long_hold_profit={p.sell_min_profit_long_hold_pct}"
            )
    finally:
        session.close()


if __name__ == "__main__":
    main()
