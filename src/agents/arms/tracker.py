"""Daily paper snapshots for the Index, Rules, and Agent arms.

The Rules series is a ``BacktestEngine`` replay, so it cannot drift from the
backtest. Nothing in this module sends an order to the broker. The Agent
series is starting capital plus memo-linked P&L only; legacy holdings stay out.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

from src.agents.arms.index_arm import carry_prices, entry_cost_gbp, index_equity_gbp
from src.agents.arms.rules_arm import MEMO_FIELDS, rules_policy
from src.backtesting.engine import BacktestEngine
from src.backtesting.universe import weekday_dates
from src.utils.logger import get_logger

logger = get_logger("arms.tracker")

ARMS = ("index", "rules", "agent")


def missing_dates(start: date, end: date, have: set[date]) -> list[date]:
    """Weekdays in the window that do not yet have a snapshot. Gaps are included."""
    if end < start:
        return []
    return [day for day in weekday_dates(start, end) if day not in have]


def agent_equity_gbp(start_capital: float, memo_pnl_gbp: float) -> float:
    """Experiment equity. Pre-v2 holdings are not added."""
    return start_capital + memo_pnl_gbp


def _next_weekday(day: date) -> date:
    cursor = day + timedelta(days=1)
    while cursor.weekday() >= 5:
        cursor += timedelta(days=1)
    return cursor


def _rules_replay_end(start: date, end: date) -> date:
    """The engine needs two weekdays. A one-day mark still gets a Rules row."""
    if len(weekday_dates(start, end)) >= 2:
        return end
    return _next_weekday(end)


def _trade_date(trade: dict[str, Any]) -> date | None:
    raw = trade.get("timestamp")
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if raw is None:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def _cost_to_date(trades: list[dict[str, Any]], day: date) -> tuple[float, list[float]]:
    """Fees and closed sell P&L realised on or before this day."""
    cost = 0.0
    closed: list[float] = []
    for trade in trades:
        when = _trade_date(trade)
        if when is None or when > day:
            continue
        cost += float(trade.get("fx_fee_gbp") or 0.0) + float(trade.get("slippage_gbp") or 0.0)
        if trade.get("side") == "SELL" and trade.get("pnl_gbp") is not None:
            closed.append(float(trade["pnl_gbp"]))
    return cost, closed


def rules_engine(config: dict[str, Any]) -> BacktestEngine:
    """Engine whose policy is the object ``rules_policy`` builds."""
    engine = BacktestEngine(config)
    engine.policy = rules_policy(config)
    return engine


def build_snapshots(
    *,
    start: date,
    end: date,
    capital: float,
    index_prices_gbp: dict[date, float],
    index_currency: str,
    slippage_bps: float,
    fx_round_trip_pct: float,
    rules_config: dict[str, Any],
    rules_bars: dict[str, Any],
    rules_currencies: dict[str, str] | None = None,
    rules_fx: dict[date, dict[str, float]] | None = None,
    memo_pnl_gbp: dict[date, float] | None = None,
    already_have: set[date] | None = None,
) -> list[dict[str, Any]]:
    """One row per arm per missing weekday. A short index hole is carried; a long one is skipped."""
    days = missing_dates(start, end, already_have or set())
    if not days:
        return []
    prices, gaps = carry_prices(index_prices_gbp, start, end)
    gap_set = set(gaps)
    first_price_day = min(prices) if prices else None
    entry_cost = 0.0
    entry_price = 0.0
    if first_price_day is not None:
        entry_price = prices[first_price_day]
        entry_cost = entry_cost_gbp(
            capital,
            slippage_bps=slippage_bps,
            fx_round_trip_pct=fx_round_trip_pct,
            currency=index_currency,
        )
    rules_result: dict[str, Any] = {}
    if rules_bars:
        config = dict(rules_config)
        config["initial_cash"] = capital
        rules_result = rules_engine(config).run(
            rules_bars,
            currencies=rules_currencies,
            fx=rules_fx,
            start=start,
            end=_rules_replay_end(start, end),
        )
    equity_by_day = {day: value for day, value in rules_result.get("equity_curve", [])}
    trades = list(rules_result.get("trades") or [])
    memo = memo_pnl_gbp or {}
    rows: list[dict[str, Any]] = []
    for day in days:
        if day not in gap_set and first_price_day is not None and day in prices:
            rows.append(
                {
                    "as_of_date": day,
                    "arm": "index",
                    "equity_gbp": index_equity_gbp(capital, entry_price, prices[day], entry_cost),
                    "cash_gbp": 0.0,
                    "positions": [{"ticker": "index", "price_gbp": prices[day]}],
                    "modelled_cost_gbp": entry_cost,
                    "closed_pnl_gbp": [],
                    "start_capital_gbp": capital,
                }
            )
        if day.isoformat() in equity_by_day or day in equity_by_day:
            equity = equity_by_day.get(day.isoformat(), equity_by_day.get(day))
            modelled_cost, closed_pnl = _cost_to_date(trades, day)
            rows.append(
                {
                    "as_of_date": day,
                    "arm": "rules",
                    "equity_gbp": float(equity),
                    "cash_gbp": None,
                    "positions": [],
                    "modelled_cost_gbp": modelled_cost,
                    "closed_pnl_gbp": closed_pnl,
                    "start_capital_gbp": capital,
                }
            )
        rows.append(
            {
                "as_of_date": day,
                "arm": "agent",
                "equity_gbp": agent_equity_gbp(capital, float(memo.get(day, 0.0))),
                "cash_gbp": None,
                "positions": [],
                "modelled_cost_gbp": 0.0,
                "closed_pnl_gbp": [],
                "start_capital_gbp": capital,
                "memo_linked": True,
            }
        )
    return rows


def arm_report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Net return, expectancy, hit rate, max drawdown, and cost drag per arm."""
    from src.backtesting.metrics import compute_metrics

    report: dict[str, Any] = {}
    for arm in ARMS:
        series = sorted((row for row in rows if row["arm"] == arm), key=lambda row: row["as_of_date"])
        if not series:
            report[arm] = {"days": 0}
            continue
        curve = [(row["as_of_date"], float(row["equity_gbp"])) for row in series]
        pnls = list(series[-1].get("closed_pnl_gbp") or [])
        trades = [{"pnl_gbp": pnl, "side": "SELL"} for pnl in pnls]
        metrics = compute_metrics(curve, trades)
        first = float(series[0]["start_capital_gbp"])
        last = float(series[-1]["equity_gbp"])
        avg_equity = sum(value for _, value in curve) / len(curve)
        cost = float(series[-1].get("modelled_cost_gbp") or 0.0)
        report[arm] = {
            "days": len(series),
            "start_capital_gbp": first,
            "equity_gbp": last,
            "net_return_pct": ((last / first) - 1.0) * 100.0 if first else None,
            "expectancy_gbp": (sum(pnls) / len(pnls)) if pnls else None,
            "hit_rate_pct": metrics.get("hit_rate_pct"),
            "max_drawdown_pct": metrics.get("max_drawdown_pct"),
            "cost_drag_pct": (cost / avg_equity * 100.0) if avg_equity else None,
        }
    report["memo_fields"] = list(MEMO_FIELDS)
    return report


def snapshot_status(settings: Any) -> dict[str, Any]:
    """Why the live job will or will not mark. Never places an order."""
    if getattr(settings, "arms_enabled", False) is not True:
        return {"status": "disabled"}
    start = getattr(settings, "arms_start_date", None)
    capital = getattr(settings, "arms_initial_capital_gbp", None)
    if not start or capital is None:
        return {"status": "not_started"}
    benchmark = getattr(settings, "benchmark_ticker", None)
    index = getattr(settings, "arms_index_ticker", None)
    if benchmark != index:
        return {"status": "benchmark_mismatch", "benchmark": benchmark, "index": index}
    return {"status": "ready", "start_date": start.isoformat(), "capital_gbp": capital}


def persist_snapshots(session: Any, rows: list[dict[str, Any]]) -> int:
    """Insert missing arm days. Existing (date, arm) rows are left as written."""
    from src.data.models import ArmSnapshot

    written = 0
    for row in rows:
        exists = (
            session.query(ArmSnapshot)
            .filter(ArmSnapshot.as_of_date == row["as_of_date"], ArmSnapshot.arm == row["arm"])
            .first()
        )
        if exists is not None:
            continue
        payload = {
            "positions": row.get("positions") or [],
            "closed_pnl_gbp": row.get("closed_pnl_gbp") or [],
            "memo_linked": bool(row.get("memo_linked")),
        }
        session.add(
            ArmSnapshot(
                as_of_date=row["as_of_date"],
                arm=row["arm"],
                equity_gbp=float(row["equity_gbp"]),
                cash_gbp=row.get("cash_gbp"),
                positions_json=json.dumps(payload),
                modelled_cost_gbp=float(row.get("modelled_cost_gbp") or 0.0),
                start_capital_gbp=float(row["start_capital_gbp"]),
            )
        )
        written += 1
    session.commit()
    return written


def load_snapshots(session: Any) -> list[dict[str, Any]]:
    from src.data.models import ArmSnapshot

    rows = session.query(ArmSnapshot).order_by(ArmSnapshot.as_of_date, ArmSnapshot.arm).all()
    loaded: list[dict[str, Any]] = []
    for row in rows:
        payload = json.loads(row.positions_json or "{}")
        loaded.append(
            {
                "as_of_date": row.as_of_date,
                "arm": row.arm,
                "equity_gbp": row.equity_gbp,
                "cash_gbp": row.cash_gbp,
                "positions": payload.get("positions") or [],
                "closed_pnl_gbp": payload.get("closed_pnl_gbp") or [],
                "modelled_cost_gbp": row.modelled_cost_gbp,
                "start_capital_gbp": row.start_capital_gbp,
                "memo_linked": bool(payload.get("memo_linked")),
            }
        )
    return loaded


def rows_to_json(rows: list[dict[str, Any]]) -> str:
    def _convert(value: Any) -> Any:
        if isinstance(value, date):
            return value.isoformat()
        return value

    return json.dumps(rows, default=_convert)
