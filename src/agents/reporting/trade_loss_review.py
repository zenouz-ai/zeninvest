"""Trade-loss baseline review snapshots and checklist (US-10.4)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session, aliased

from src.agents.reporting.loss_attribution import compute_exit_attribution, compute_guardrail_telemetry
from src.agents.reporting.north_star_metrics import compute_north_star_metrics
from src.agents.reporting.realized_trades import realized_trade_outcomes_query
from src.data.models import Order, TradeOutcome
from src.utils.config import Settings, get_settings

DEFAULT_BASELINE_FIXTURE = (
    Path(__file__).resolve().parents[3] / "fixtures/dev/trade_loss_review_baseline_2026-07-11.json"
)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def load_baseline_fixture(path: Path | str | None = None) -> dict[str, Any]:
    fixture_path = Path(path) if path else DEFAULT_BASELINE_FIXTURE
    if not fixture_path.is_file():
        raise FileNotFoundError(
            f"Trade-loss baseline fixture missing: {fixture_path}. "
            "Ensure fixtures/dev/*.json is present in the image or mounted at /app/fixtures."
        )
    return json.loads(fixture_path.read_text())


def count_early_shallow_loss_cuts(
    session: Session,
    *,
    window_days: int = 30,
    reference_ts: datetime | None = None,
) -> int:
    """Market loss cuts between -1% and -5% with hold under 5 days (§6 checklist)."""
    now = _ensure_utc(reference_ts) or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)
    cutoff_naive = cutoff.replace(tzinfo=None)
    now_naive = now.replace(tzinfo=None)

    sell_order = aliased(Order)
    rows = (
        realized_trade_outcomes_query(session)
        .join(sell_order, sell_order.id == TradeOutcome.sell_order_id)
        .filter(
            TradeOutcome.sell_timestamp >= cutoff_naive,
            TradeOutcome.sell_timestamp <= now_naive,
        )
        .with_entities(TradeOutcome, sell_order)
        .all()
    )

    count = 0
    for outcome, sell in rows:
        if float(outcome.pnl_gbp or 0.0) >= 0:
            continue
        hold = float(outcome.holding_days or 0.0)
        if hold >= 5:
            continue
        pnl_pct = float(outcome.pnl_pct or 0.0)
        if pnl_pct > -1 or pnl_pct < -5:
            continue
        if str(sell.order_type or "").lower() != "market":
            continue
        code = str(sell.deterministic_exit_reason_code or "").lower()
        if code in {"stagnation_exit", "slow_bleed_exit", "small_position_cleanup"}:
            continue
        count += 1
    return count


def compute_current_review_metrics(
    session: Session,
    *,
    window_days: int = 30,
    reference_ts: datetime | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Aggregate live metrics used for the §6 checklist."""
    settings = settings or get_settings()
    now = _ensure_utc(reference_ts) or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)
    cutoff_naive = cutoff.replace(tzinfo=None)
    now_naive = now.replace(tzinfo=None)

    outcomes = (
        realized_trade_outcomes_query(session)
        .filter(
            TradeOutcome.sell_timestamp >= cutoff_naive,
            TradeOutcome.sell_timestamp <= now_naive,
        )
        .all()
    )
    wins = sum(1 for row in outcomes if float(row.pnl_gbp or 0.0) > 0)
    losses = sum(1 for row in outcomes if float(row.pnl_gbp or 0.0) < 0)
    total_pnl = round(sum(float(row.pnl_gbp or 0.0) for row in outcomes), 2)
    win_rate_pct = round(100.0 * wins / len(outcomes), 1) if outcomes else 0.0

    loss_holds = [
        float(row.holding_days or 0.0)
        for row in outcomes
        if float(row.pnl_gbp or 0.0) < 0 and row.holding_days is not None
    ]
    avg_loss_hold_days = round(sum(loss_holds) / len(loss_holds), 1) if loss_holds else None

    north_star = compute_north_star_metrics(outcomes, window_days=window_days, reference_ts=now)
    guardrails = compute_guardrail_telemetry(session, window_days=window_days, reference_ts=now)
    attribution = compute_exit_attribution(session, window_days=window_days, reference_ts=now)
    early_shallow = count_early_shallow_loss_cuts(
        session, window_days=window_days, reference_ts=now
    )

    throttle_needed = (
        north_star.big_loser_rate is not None
        and north_star.big_loser_rate > settings.kpi_throttle_big_loser_rate_max
    )
    kpi_throttle_observed = guardrails.kpi_throttle_cycles > 0

    return {
        "as_of": now.strftime("%Y-%m-%d"),
        "window_days": window_days,
        "closed_trades": len(outcomes),
        "wins": wins,
        "losses": losses,
        "win_rate_pct": win_rate_pct,
        "total_pnl_gbp": total_pnl,
        "expectancy_gbp": north_star.expectancy_gbp,
        "avg_gain_per_day_pct": north_star.avg_gain_per_day_pct,
        "avg_pnl_pct": north_star.avg_pnl_pct,
        "big_winner_hit_rate": north_star.big_winner_hit_rate,
        "big_loser_rate": north_star.big_loser_rate,
        "stall_rate": north_star.stall_rate,
        "avg_loss_hold_days": avg_loss_hold_days,
        "early_shallow_loss_cuts": early_shallow,
        "kpi_throttle_needed": throttle_needed,
        "kpi_throttle_observed": kpi_throttle_observed,
        "north_star": north_star.to_dict(),
        "guardrails": guardrails.to_dict(),
        "attribution": attribution.to_dict(),
    }


@dataclass(frozen=True)
class ChecklistItem:
    metric: str
    baseline: Any
    current: Any
    target: Any
    pass_: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric": self.metric,
            "baseline": self.baseline,
            "current": self.current,
            "target": self.target,
            "pass": self.pass_,
        }


@dataclass(frozen=True)
class BaselineReviewReport:
    baseline: dict[str, Any]
    current: dict[str, Any]
    checklist: list[ChecklistItem] = field(default_factory=list)
    checklist_pass_count: int = 0
    checklist_total: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline": self.baseline,
            "current": self.current,
            "checklist": [item.to_dict() for item in self.checklist],
            "checklist_pass_count": self.checklist_pass_count,
            "checklist_total": self.checklist_total,
        }


def build_checklist(
    baseline: dict[str, Any],
    current: dict[str, Any],
    *,
    settings: Settings | None = None,
) -> list[ChecklistItem]:
    """Compare live metrics to frozen baseline targets (TRADE_LOSS_REVIEW_BASELINE §6)."""
    settings = settings or get_settings()
    targets = baseline.get("targets_4w") or {}
    items: list[ChecklistItem] = []

    def _add(metric: str, baseline_val: Any, current_val: Any, target: Any, passed: bool) -> None:
        items.append(
            ChecklistItem(
                metric=metric,
                baseline=baseline_val,
                current=current_val,
                target=target,
                pass_=passed,
            )
        )

    win_rate = float(current.get("win_rate_pct") or 0.0)
    win_target = float(targets.get("win_rate_pct_min", 45))
    _add("win_rate_pct", baseline.get("win_rate_pct"), win_rate, f">= {win_target}", win_rate >= win_target)

    bl_rate = current.get("big_loser_rate")
    bl_max = float(targets.get("big_loser_rate_max", 0.30))
    _add(
        "big_loser_rate",
        baseline.get("big_loser_rate"),
        bl_rate,
        f"<= {bl_max}",
        bl_rate is not None and float(bl_rate) <= bl_max,
    )

    bw_rate = current.get("big_winner_hit_rate")
    bw_min = float(targets.get("big_winner_hit_rate_min", 0.25))
    _add(
        "big_winner_hit_rate",
        baseline.get("big_winner_hit_rate"),
        bw_rate,
        f">= {bw_min}",
        bw_rate is not None and float(bw_rate) >= bw_min,
    )

    expectancy = current.get("expectancy_gbp")
    exp_min = float(targets.get("expectancy_gbp_min", 0))
    _add(
        "expectancy_gbp",
        baseline.get("expectancy_gbp"),
        expectancy,
        f"> {exp_min}",
        expectancy is not None and float(expectancy) > exp_min,
    )

    avg_loss_hold = current.get("avg_loss_hold_days")
    hold_min = float(targets.get("avg_loss_hold_days_min", 10))
    _add(
        "avg_loss_hold_days",
        None,
        avg_loss_hold,
        f">= {hold_min}",
        avg_loss_hold is not None and float(avg_loss_hold) >= hold_min,
    )

    shallow = int(current.get("early_shallow_loss_cuts") or 0)
    shallow_max = int(targets.get("early_shallow_loss_cuts_max", 3))
    _add(
        "early_shallow_loss_cuts",
        None,
        shallow,
        f"<= {shallow_max}",
        shallow <= shallow_max,
    )

    throttle_needed = bool(current.get("kpi_throttle_needed"))
    throttle_observed = bool(current.get("kpi_throttle_observed"))
    _add(
        "kpi_throttle_logged",
        None,
        throttle_observed,
        "logged when throttle active",
        (not throttle_needed) or throttle_observed,
    )

    total_pnl = float(current.get("total_pnl_gbp") or 0.0)
    baseline_pnl = float(baseline.get("total_pnl_gbp") or 0.0)
    _add(
        "total_pnl_gbp",
        baseline_pnl,
        total_pnl,
        f"> {baseline_pnl}",
        total_pnl > baseline_pnl,
    )

    return items


def build_baseline_review_report(
    session: Session,
    *,
    window_days: int = 30,
    baseline_path: Path | str | None = None,
    reference_ts: datetime | None = None,
    settings: Settings | None = None,
) -> BaselineReviewReport:
    baseline = load_baseline_fixture(baseline_path)
    current = compute_current_review_metrics(
        session,
        window_days=window_days,
        reference_ts=reference_ts,
        settings=settings,
    )
    checklist = build_checklist(baseline, current, settings=settings)
    passed = sum(1 for item in checklist if item.pass_)
    return BaselineReviewReport(
        baseline=baseline,
        current=current,
        checklist=checklist,
        checklist_pass_count=passed,
        checklist_total=len(checklist),
    )


def write_baseline_snapshot(
    session: Session,
    *,
    output_dir: Path | str | None = None,
    window_days: int = 30,
    baseline_path: Path | str | None = None,
    reference_ts: datetime | None = None,
    settings: Settings | None = None,
) -> Path:
    """Write snapshot JSON under data/trade_loss_review/."""
    settings = settings or get_settings()
    report = build_baseline_review_report(
        session,
        window_days=window_days,
        baseline_path=baseline_path,
        reference_ts=reference_ts,
        settings=settings,
    )
    now = _ensure_utc(reference_ts) or datetime.now(timezone.utc)
    root = Path(output_dir) if output_dir else Path("data/trade_loss_review")
    root.mkdir(parents=True, exist_ok=True)
    out_path = root / f"snapshot_{now.strftime('%Y-%m-%d')}.json"
    payload = report.to_dict()
    payload["generated_at"] = now.isoformat()
    out_path.write_text(json.dumps(payload, indent=2, default=str))
    return out_path
