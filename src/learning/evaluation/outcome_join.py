"""Mature shadow scores with forward outcomes and labels."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, func

from src.agents.reporting.outcome_classification import derive_label_3class
from src.agents.reporting.realized_trades import count_realized_trade_outcomes, realized_trade_outcomes_query
from src.data.database import get_session
from src.data.models import DecisionShadowScore, TradeOutcome
from src.learning.evaluation.policies import BAD_LABELS
from src.utils.logger import get_logger

logger = get_logger("learning.evaluation.outcome_join")


def join_shadow_outcomes(*, lookback_days: int = 90) -> dict[str, Any]:
    """Attach matured outcome labels to shadow score rows."""
    session = get_session()
    cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    updated = 0
    matched = 0
    try:
        rows = (
            session.query(DecisionShadowScore)
            .filter(
                DecisionShadowScore.decision_ts >= cutoff,
            )
            .all()
        )
        for row in rows:
            outcome = _match_outcome(session, row.ticker, row.decision_ts)
            if outcome is None:
                # Causal matching rules can tighten over time.  Remove a stale
                # attachment instead of leaving the dashboard/evaluator with an
                # outcome that no longer belongs to this decision.
                if row.outcome_json is not None or row.matured_at is not None:
                    row.outcome_json = None
                    row.matured_at = None
                    updated += 1
                continue
            matched += 1
            label = _outcome_label(outcome)
            champion_bad = label in BAD_LABELS or label == "big_loser"
            challenger_would_skip = row.recommended_action == "skip"
            payload = {
                "trade_outcome_id": outcome.id,
                "pnl_gbp": outcome.pnl_gbp,
                "pnl_pct": outcome.pnl_pct,
                "label_3class": label,
                "champion_bad": champion_bad,
                "challenger_would_skip": challenger_would_skip,
                "counterfactual_correct": challenger_would_skip and champion_bad,
                "counterfactual_missed_winner": challenger_would_skip and not champion_bad,
            }
            try:
                existing = json.loads(row.outcome_json) if row.outcome_json else None
            except (TypeError, json.JSONDecodeError):
                existing = None
            if existing == payload and row.matured_at is not None:
                continue
            row.outcome_json = json.dumps(payload, default=str, sort_keys=True)
            row.matured_at = datetime.now(timezone.utc)
            updated += 1
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.exception("Shadow outcome join failed: %s", exc)
        return {"status": "failed", "error": str(exc)}
    finally:
        session.close()

    logger.info("Shadow outcome join: %s rows updated (%s matched)", updated, matched)
    return {"status": "completed", "updated": updated, "matched": matched}


def _match_outcome(session, ticker: str, decision_ts: datetime) -> TradeOutcome | None:
    match_window = timedelta(hours=1)
    return (
        realized_trade_outcomes_query(session)
        .filter(
            and_(
                TradeOutcome.ticker == ticker,
                TradeOutcome.buy_timestamp >= decision_ts - match_window,
                TradeOutcome.buy_timestamp <= decision_ts + match_window,
            )
        )
        .order_by(TradeOutcome.buy_timestamp.asc())
        .first()
    )


def _outcome_label(outcome: TradeOutcome) -> str:
    return derive_label_3class(
        pnl_pct=float(outcome.pnl_pct or 0.0),
        holding_days=float(outcome.holding_days or 0.0) if outcome.holding_days is not None else None,
        exit_reason=None,
    )


def shadow_summary(*, days: int = 30) -> dict[str, Any]:
    """Aggregate shadow scoring vs champion for dashboard."""
    session = get_session()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    try:
        rows = (
            session.query(DecisionShadowScore)
            .filter(DecisionShadowScore.decision_ts >= cutoff)
            .all()
        )
        if not rows:
            return {"days": days, "total_scores": 0, "by_policy": {}}

        by_policy: dict[str, dict[str, Any]] = {}
        for row in rows:
            bucket = by_policy.setdefault(
                row.policy_id,
                {
                    "policy_id": row.policy_id,
                    "n": 0,
                    "matured": 0,
                    "champion_bad": 0,
                    "veto_correct": 0,
                    "veto_missed_winner": 0,
                    "disagreements": 0,
                },
            )
            bucket["n"] += 1
            if row.recommended_action != row.champion_action:
                bucket["disagreements"] += 1
            if not row.outcome_json:
                continue
            bucket["matured"] += 1
            outcome = json.loads(row.outcome_json)
            if outcome.get("champion_bad"):
                bucket["champion_bad"] += 1
            if outcome.get("counterfactual_correct"):
                bucket["veto_correct"] += 1
            if outcome.get("counterfactual_missed_winner"):
                bucket["veto_missed_winner"] += 1

        first_score, last_score = session.query(
            func.min(DecisionShadowScore.decision_ts),
            func.max(DecisionShadowScore.decision_ts),
        ).one()
        span_days = 0
        if first_score is not None and last_score is not None:
            span_days = max(1, (last_score - first_score).days + 1)

        return {
            "days": days,
            "span_days": span_days,
            "first_score_at": first_score,
            "last_score_at": last_score,
            "total_scores": len(rows),
            "by_policy": by_policy,
        }
    finally:
        session.close()


def entry_advisory_summary(*, days: int = 30) -> dict[str, Any]:
    """Shadow-only BUY advisory: stall/loser probability aggregates (no live influence)."""
    from src.learning.evaluation.gates import GATE_MIN_CLOSED_TRADES_INFLUENCE_REVIEW

    session = get_session()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    try:
        rows = (
            session.query(DecisionShadowScore)
            .filter(
                DecisionShadowScore.decision_ts >= cutoff,
                DecisionShadowScore.champion_action.in_(("buy", "BUY")),
            )
            .all()
        )
        if not rows:
            return {
                "days": days,
                "total_buy_scores": 0,
                "influence_gate_closed_trades": GATE_MIN_CLOSED_TRADES_INFLUENCE_REVIEW,
                "live_influence_enabled": False,
                "advisory_only": True,
                "summary": {},
            }

        closed_trades = count_realized_trade_outcomes(session)
        high_stall = 0
        high_loser = 0
        would_skip = 0
        scored = 0
        for row in rows:
            if not row.scores_json:
                continue
            try:
                scores = json.loads(row.scores_json)
            except json.JSONDecodeError:
                continue
            scored += 1
            p_stall = float(scores.get("p_stall") or 0.0)
            p_bl = float(scores.get("p_big_loser") or 0.0)
            if p_stall >= 0.35:
                high_stall += 1
            if p_bl >= 0.35:
                high_loser += 1
            if row.recommended_action == "skip":
                would_skip += 1

        return {
            "days": days,
            "total_buy_scores": len(rows),
            "scored_with_probs": scored,
            "high_stall_probability": high_stall,
            "high_loser_probability": high_loser,
            "challenger_would_skip": would_skip,
            "closed_trades": closed_trades,
            "influence_gate_closed_trades": GATE_MIN_CLOSED_TRADES_INFLUENCE_REVIEW,
            "influence_gate_met": closed_trades >= GATE_MIN_CLOSED_TRADES_INFLUENCE_REVIEW,
            "live_influence_enabled": False,
            "advisory_only": True,
            "message": (
                "Shadow advisory only — challenger does not influence live execution "
                f"until ≥{GATE_MIN_CLOSED_TRADES_INFLUENCE_REVIEW} closed trades and gates pass."
            ),
        }
    finally:
        session.close()
