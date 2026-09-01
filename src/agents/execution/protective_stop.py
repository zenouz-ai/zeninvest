"""Hold-aware protective stop sizing (trade-loss Wave 1, 2026-08-24).

Broker stops at the default −12% were filling in 0–5 days and bypassing the
LLM hold-time floor. Until a position has been held for
``early_wide_stop_hold_days`` (default 12, aligned with hard_exit / ≥12d
winner zone), never place a stop tighter than ``early_stop_loss_pct``
(default −20). After that, use ``default_stop_loss_pct`` (−12).

More negative pct = wider stop. Kill switch: ``early_wide_stop_enabled``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

# (timestamp, action) with action in {"BUY", "SELL"}
OrderEvent = tuple[datetime, str]
# (timestamp, action, fill_price) — fill_price is used as lot entry on the first BUY
LotEvent = tuple[datetime, str, float | None]

_PRICE_EPS = 0.005


def _as_utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def _positive_price(value: float | None) -> float | None:
    if value is None:
        return None
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    return price if price > 0 else None


def lot_state_from_events(
    events: Iterable[LotEvent],
    *,
    now: datetime | None = None,
) -> tuple[float | None, float | None]:
    """Return ``(holding_days, entry_price)`` for the current lot.

    Current lot = first BUY after the last full SELL. SELL includes filled
    broker stops. REDUCE is ignored (not passed in). Entry is the first BUY
    fill of that lot.
    """
    now_utc = _as_utc(now or datetime.now(timezone.utc))
    first_buy: datetime | None = None
    entry_price: float | None = None
    for ts, action, price in sorted(
        ((_as_utc(ts), action, price) for ts, action, price in events),
        key=lambda row: row[0],
    ):
        upper = action.upper()
        if upper == "SELL":
            first_buy = None
            entry_price = None
        elif upper == "BUY" and first_buy is None:
            first_buy = ts
            entry_price = _positive_price(price)
    if first_buy is None:
        return None, None
    days = max((now_utc - first_buy).total_seconds() / 86400.0, 0.0)
    return days, entry_price


def holding_days_from_events(
    events: Iterable[OrderEvent],
    *,
    now: datetime | None = None,
) -> float | None:
    """Holding days of the current lot: first BUY after the last full SELL."""
    days, _ = lot_state_from_events(
        ((ts, action, None) for ts, action in events),
        now=now,
    )
    return days


def unrealized_pnl_pct(position: dict[str, Any]) -> float | None:
    """Unrealised P&L % for a T212 or snapshot position.

    Prefers ``walletImpact`` cost basis, then an explicit ``pnl_pct``, then
    native ``averagePrice`` vs ``currentPrice``. Returns ``None`` when P&L
    cannot be measured — callers must fail closed (do not trail).
    """
    wallet = position.get("walletImpact") or {}
    try:
        total_cost = float(wallet.get("totalCost") or 0)
        unrealized = float(wallet.get("unrealizedProfitLoss") or 0)
    except (TypeError, ValueError):
        total_cost, unrealized = 0.0, 0.0
    if total_cost > 0:
        return (unrealized / total_cost) * 100.0

    raw_pct = position.get("pnl_pct")
    if isinstance(raw_pct, (int, float)):
        return float(raw_pct)

    try:
        current = float(position.get("currentPrice") or 0)
        avg = float(position.get("averagePrice") or position.get("average_price") or 0)
    except (TypeError, ValueError):
        return None
    if current > 0 and avg > 0:
        return ((current - avg) / avg) * 100.0
    return None


def is_profit_side_stop(stop_price: float, entry_price: float | None) -> bool:
    """True when the stop is above entry (profit-lock / tier), not a loss stop."""
    entry = _positive_price(entry_price)
    if entry is None:
        return False
    return float(stop_price) > entry + _PRICE_EPS


def should_widen_premature_loss_stop(
    old_stop_price: float | None,
    *,
    entry_price: float | None,
    stop_loss_pct: float | None,
) -> bool:
    """Allow loosening ``only_tighten_stops`` only to correct a tight *loss* stop.

    A premature −12% (stop above the entry-based −20% floor, still at or below
    entry) may be widened once. Profit-lock stops above entry must not be
    lowered, and a stop already at the entry floor must not ratchet down with
    the last price.
    """
    if old_stop_price is None or stop_loss_pct is None or stop_loss_pct >= 0:
        return False
    entry = _positive_price(entry_price)
    if entry is None:
        return False
    if is_profit_side_stop(old_stop_price, entry):
        return False
    floor = entry * (1.0 + stop_loss_pct / 100.0)
    return old_stop_price > floor + _PRICE_EPS


def effective_stop_loss_pct(
    *,
    holding_days: float | None,
    requested_pct: float | None,
    default_pct: float,
    early_pct: float,
    early_hold_days: float,
    enabled: bool,
    unknown_hold_is_mature: bool = True,
) -> float:
    """Stop-loss percent to send to the broker.

    ``requested_pct`` may be the strategy LLM's stop. Invalid / non-negative
    requests are ignored. When ``holding_days`` is unknown, treat as mature
    so we do not widen stops on inherited lots we cannot date.
    """
    valid_requested = requested_pct if requested_pct is not None and requested_pct < 0 else None
    if not enabled:
        return float(valid_requested if valid_requested is not None else default_pct)

    if holding_days is None:
        floor = float(default_pct) if unknown_hold_is_mature else float(early_pct)
    elif holding_days < early_hold_days:
        floor = float(early_pct)
    else:
        floor = float(default_pct)

    if valid_requested is None:
        return floor
    return min(float(valid_requested), floor)


def clamp_stop_price(current_price: float, stop_price: float, stop_loss_pct: float) -> float:
    """Ensure ``stop_price`` is not tighter than ``stop_loss_pct`` below ``current_price``.

    Pass *entry* as ``current_price`` to floor against fill rather than last,
    so a falling market cannot ratchet a −20% stop below −20% from entry.
    """
    if current_price <= 0 or stop_loss_pct >= 0:
        return round(stop_price, 2)
    floor_price = current_price * (1.0 + stop_loss_pct / 100.0)
    return round(min(stop_price, floor_price), 2)


# Names used by StopLossManager
clamp_stop_price = clamp_stop_price
holding_days_from_events = holding_days_from_events
