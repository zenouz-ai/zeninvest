"""Loss attribution and guardrail telemetry for Trade Review (US-10.3)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session, aliased

from src.agents.reporting.realized_trades import REALIZED_ORDER_STATUS, realized_trade_outcomes_query
from src.data.models import Order, StrategyDecision, TradeOutcome


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _parse_exit_trigger_from_strategy_row(row: StrategyDecision) -> str | None:
    """Extract per-ticker exit_trigger_type from a strategy decision row."""
    if str(row.action or "").upper() != "SELL":
        return None
    raw = row.raw_response_json
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    ticker = str(row.ticker or "").strip().upper()
    for decision in payload.get("decisions", []):
        if str(decision.get("ticker", "")).strip().upper() != ticker:
            continue
        if str(decision.get("action", "")).strip().upper() != "SELL":
            continue
        trigger = str(decision.get("exit_trigger_type", "") or "").strip().lower()
        return trigger or None
    return None


@dataclass(frozen=True)
class ExitAttributionRow:
    exit_trigger_type: str
    deterministic_exit_reason_code: str
    trade_count: int
    loss_count: int
    win_count: int
    total_pnl_gbp: float
    avg_pnl_pct: float | None
    avg_holding_days: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "exit_trigger_type": self.exit_trigger_type,
            "deterministic_exit_reason_code": self.deterministic_exit_reason_code,
            "trade_count": self.trade_count,
            "loss_count": self.loss_count,
            "win_count": self.win_count,
            "total_pnl_gbp": self.total_pnl_gbp,
            "avg_pnl_pct": self.avg_pnl_pct,
            "avg_holding_days": self.avg_holding_days,
        }


@dataclass(frozen=True)
class ExitAttributionReport:
    window_days: int
    total_trades: int
    total_losses: int
    total_pnl_gbp: float
    rows: list[ExitAttributionRow]

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_days": self.window_days,
            "total_trades": self.total_trades,
            "total_losses": self.total_losses,
            "total_pnl_gbp": self.total_pnl_gbp,
            "rows": [row.to_dict() for row in self.rows],
        }


@dataclass(frozen=True)
class GuardrailTelemetry:
    window_days: int
    hard_exit_proposed: int
    hard_exit_blocked: int
    hard_exit_executed: int
    hard_exit_approval_rate: float | None
    blocked_by_code: dict[str, int] = field(default_factory=dict)
    kpi_throttle_cycles: int = 0
    buy_blocked_by_kpi: int = 0
    buy_blocked_by_post_loss: int = 0
    buy_blocked_by_substrategy: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_days": self.window_days,
            "hard_exit_proposed": self.hard_exit_proposed,
            "hard_exit_blocked": self.hard_exit_blocked,
            "hard_exit_executed": self.hard_exit_executed,
            "hard_exit_approval_rate": self.hard_exit_approval_rate,
            "blocked_by_code": dict(self.blocked_by_code),
            "kpi_throttle_cycles": self.kpi_throttle_cycles,
            "buy_blocked_by_kpi": self.buy_blocked_by_kpi,
            "buy_blocked_by_post_loss": self.buy_blocked_by_post_loss,
            "buy_blocked_by_substrategy": self.buy_blocked_by_substrategy,
        }


def compute_exit_attribution(
    session: Session,
    *,
    window_days: int = 30,
    reference_ts: datetime | None = None,
) -> ExitAttributionReport:
    """Roll up closed trades by sell-order exit attribution fields."""
    now = _ensure_utc(reference_ts) or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)
    now_naive = now.replace(tzinfo=None)

    sell_order = aliased(Order)
    rows = (
        realized_trade_outcomes_query(session)
        .join(sell_order, sell_order.id == TradeOutcome.sell_order_id)
        .filter(
            TradeOutcome.sell_timestamp >= cutoff.replace(tzinfo=None),
            TradeOutcome.sell_timestamp <= now_naive,
        )
        .with_entities(
            TradeOutcome,
            sell_order.exit_trigger_type,
            sell_order.deterministic_exit_reason_code,
        )
        .all()
    )

    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    total_pnl = 0.0
    total_losses = 0

    for outcome, trigger_raw, reason_raw in rows:
        trigger = str(trigger_raw or "null").strip().lower() or "null"
        reason = str(reason_raw or "null").strip().lower() or "null"
        key = (trigger, reason)
        bucket = buckets.setdefault(
            key,
            {
                "trade_count": 0,
                "loss_count": 0,
                "win_count": 0,
                "total_pnl_gbp": 0.0,
                "pnl_pcts": [],
                "holding_days": [],
            },
        )
        pnl_gbp = float(outcome.pnl_gbp or 0.0)
        pnl_pct = float(outcome.pnl_gbp or 0.0)
        if outcome.pnl_pct is not None:
            pnl_pct = float(outcome.pnl_pct)
        holding = float(outcome.holding_days or 0.0) if outcome.holding_days is not None else None

        bucket["trade_count"] += 1
        bucket["total_pnl_gbp"] += pnl_gbp
        total_pnl += pnl_gbp
        if pnl_gbp < 0:
            bucket["loss_count"] += 1
            total_losses += 1
        elif pnl_gbp > 0:
            bucket["win_count"] += 1
        bucket["pnl_pcts"].append(pnl_pct)
        if holding is not None:
            bucket["holding_days"].append(holding)

    attribution_rows: list[ExitAttributionRow] = []
    for (trigger, reason), bucket in sorted(
        buckets.items(),
        key=lambda item: (-item[1]["trade_count"], item[0][0], item[0][1]),
    ):
        pnl_pcts = bucket["pnl_pcts"]
        holding_days = bucket["holding_days"]
        attribution_rows.append(
            ExitAttributionRow(
                exit_trigger_type=trigger,
                deterministic_exit_reason_code=reason,
                trade_count=int(bucket["trade_count"]),
                loss_count=int(bucket["loss_count"]),
                win_count=int(bucket["win_count"]),
                total_pnl_gbp=round(float(bucket["total_pnl_gbp"]), 2),
                avg_pnl_pct=round(sum(pnl_pcts) / len(pnl_pcts), 2) if pnl_pcts else None,
                avg_holding_days=round(sum(holding_days) / len(holding_days), 1) if holding_days else None,
            )
        )

    return ExitAttributionReport(
        window_days=window_days,
        total_trades=len(rows),
        total_losses=total_losses,
        total_pnl_gbp=round(total_pnl, 2),
        rows=attribution_rows,
    )


def compute_guardrail_telemetry(
    session: Session,
    *,
    window_days: int = 30,
    reference_ts: datetime | None = None,
) -> GuardrailTelemetry:
    """Aggregate hard_exit propose/block/execute and BUY guardrail counters."""
    now = _ensure_utc(reference_ts) or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)
    cutoff_naive = cutoff.replace(tzinfo=None)
    now_naive = now.replace(tzinfo=None)

    hard_exit_proposed = 0
    seen_proposals: set[tuple[str, str]] = set()
    strategy_rows = (
        session.query(StrategyDecision)
        .filter(
            StrategyDecision.timestamp >= cutoff_naive,
            StrategyDecision.timestamp <= now_naive,
            StrategyDecision.action == "SELL",
        )
        .all()
    )
    for row in strategy_rows:
        trigger = _parse_exit_trigger_from_strategy_row(row)
        if trigger != "hard_exit":
            continue
        key = (str(row.cycle_id), str(row.ticker).upper())
        if key in seen_proposals:
            continue
        seen_proposals.add(key)
        hard_exit_proposed += 1

    blocked_by_code: dict[str, int] = {}
    kpi_throttle_cycles = 0
    buy_blocked_by_kpi = 0
    buy_blocked_by_post_loss = 0
    buy_blocked_by_substrategy = 0
    hard_exit_blocked = 0

    try:
        from dashboard.backend.app.database import Run

        runs = (
            session.query(Run)
            .filter(Run.started_at >= cutoff_naive, Run.started_at <= now_naive)
            .all()
        )
        for run in runs:
            summary = run.summary_json if isinstance(run.summary_json, dict) else {}
            if not summary:
                continue
            kpi = summary.get("kpi_buy_throttle") or {}
            if isinstance(kpi, dict) and kpi.get("active"):
                kpi_throttle_cycles += 1

            guardrail = summary.get("guardrail_summary") or {}
            if not isinstance(guardrail, dict):
                continue
            buy_blocked_by_kpi += int(guardrail.get("buy_blocked_by_kpi") or 0)
            buy_blocked_by_post_loss += int(guardrail.get("buy_blocked_by_post_loss") or 0)
            buy_blocked_by_substrategy += int(guardrail.get("buy_blocked_by_substrategy") or 0)
            hard_exit_blocked += int(guardrail.get("hard_exit_blocked") or 0)
            by_code = guardrail.get("by_code") or {}
            if isinstance(by_code, dict):
                for code, count in by_code.items():
                    blocked_by_code[str(code)] = blocked_by_code.get(str(code), 0) + int(count or 0)
    except ImportError:
        pass

    hard_exit_executed = (
        session.query(Order)
        .filter(
            Order.timestamp >= cutoff_naive,
            Order.timestamp <= now_naive,
            Order.action == "SELL",
            Order.status == REALIZED_ORDER_STATUS,
            Order.exit_trigger_type == "hard_exit",
        )
        .count()
    )

    denominator = hard_exit_executed + hard_exit_blocked
    approval_rate = round(hard_exit_executed / denominator, 4) if denominator > 0 else None

    return GuardrailTelemetry(
        window_days=window_days,
        hard_exit_proposed=hard_exit_proposed,
        hard_exit_blocked=hard_exit_blocked,
        hard_exit_executed=int(hard_exit_executed),
        hard_exit_approval_rate=approval_rate,
        blocked_by_code=blocked_by_code,
        kpi_throttle_cycles=kpi_throttle_cycles,
        buy_blocked_by_kpi=buy_blocked_by_kpi,
        buy_blocked_by_post_loss=buy_blocked_by_post_loss,
        buy_blocked_by_substrategy=buy_blocked_by_substrategy,
    )
