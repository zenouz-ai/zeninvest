"""Buy-and-hold total-return index. Dividends are already in the series.

There is no cash dividend credit here. Adding one would count the distribution twice.
"""

from __future__ import annotations

from datetime import date, timedelta


def entry_cost_gbp(
    notional_gbp: float,
    *,
    slippage_bps: float,
    fx_round_trip_pct: float,
    currency: str,
) -> float:
    """Slippage on the entry, plus half the FX round trip when the series is not GBP.

    The hold is never sold inside this arm, so the other half of the FX fee is not charged.
    """
    slip = notional_gbp * slippage_bps / 10_000.0
    fx_fee = 0.0
    if currency.upper() != "GBP":
        fx_fee = notional_gbp * (fx_round_trip_pct / 100.0) / 2.0
    return slip + fx_fee


def index_equity_gbp(
    start_capital: float,
    entry_price_gbp: float,
    mark_price_gbp: float,
    entry_cost_gbp_value: float,
) -> float:
    """Mark a single holding bought on the first day. No second dividend."""
    if entry_price_gbp <= 0 or mark_price_gbp <= 0:
        return start_capital
    investable = max(0.0, start_capital - entry_cost_gbp_value)
    shares = investable / entry_price_gbp
    return shares * mark_price_gbp


def carry_prices(
    prices: dict[date, float],
    start: date,
    end: date,
    *,
    gap_days: int = 5,
) -> tuple[dict[date, float], list[date]]:
    """Fill weekday holes up to ``gap_days``. Longer holes are listed and not invented."""
    from src.backtesting.universe import weekday_dates

    known = {day: price for day, price in prices.items() if start <= day <= end and price > 0}
    filled: dict[date, float] = {}
    gaps: list[date] = []
    last_day: date | None = None
    last_price: float | None = None
    for day in weekday_dates(start, end):
        if day in known:
            last_day = day
            last_price = known[day]
            filled[day] = last_price
            continue
        if last_day is not None and last_price is not None and day - last_day <= timedelta(days=gap_days):
            filled[day] = last_price
            continue
        gaps.append(day)
    return filled, gaps
