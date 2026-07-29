"""Tests for live shadow scoring."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.data.database import engine, get_session
from src.data.models import Base, DecisionShadowScore
from src.learning.evaluation.outcome_join import join_shadow_outcomes, shadow_summary
from src.learning.evaluation.shadow import ShadowEvaluator


@pytest.fixture
def shadow_env(monkeypatch):
    monkeypatch.setenv("INVESTMENT_AGENT_USE_INMEMORY_DB", "1")
    monkeypatch.setenv("DASHBOARD_INSECURE_DEV_MODE", "true")
    monkeypatch.setattr(
        "src.learning.evaluation.shadow.get_settings",
        lambda: type(
            "S",
            (),
            {
                "learning_shadow_scoring_enabled": True,
                "learning_shadow_policies": ["challenger_gbm", "challenger_combined"],
                "learning_gbm_veto_threshold": 0.35,
                "learning_gbm_prioritize_threshold": 0.40,
                "learning_memory_veto_threshold": 0.5,
                "learning_embeddings_enabled": False,
            },
        )(),
    )
    Base.metadata.create_all(bind=engine)
    session = get_session()
    try:
        session.query(DecisionShadowScore).delete()
        session.commit()
    finally:
        session.close()
    yield
    session = get_session()
    try:
        session.query(DecisionShadowScore).delete()
        session.commit()
    finally:
        session.close()


def test_shadow_evaluator_persists_scores(shadow_env) -> None:
    evaluator = ShadowEvaluator()
    results = evaluator.score_cycle(
        cycle_id="cycle-shadow-1",
        pending_buys=[
            {
                "ticker": "AAPL_US_EQ",
                "conviction": 85,
                "decision": {"reasoning": "Strong momentum", "conviction": 85},
            }
        ],
        macro_regime="RISK_ON",
    )
    assert len(results) == 2
    session = get_session()
    try:
        count = session.query(DecisionShadowScore).count()
        assert count == 2
    finally:
        session.close()


def test_shadow_summary_empty(shadow_env) -> None:
    summary = shadow_summary(days=30)
    assert summary["total_scores"] == 0


def test_shadow_summary_uses_full_history_for_gate_span(shadow_env) -> None:
    now = datetime.now(timezone.utc)
    session = get_session()
    try:
        for idx, decision_ts in enumerate((now - timedelta(days=40), now)):
            session.add(
                DecisionShadowScore(
                    cycle_id=f"span-{idx}",
                    ticker="AAPL_US_EQ",
                    decision_ts=decision_ts,
                    champion_action="buy",
                    policy_id="challenger_gbm",
                    recommended_action="buy",
                    scores_json="{}",
                    artifact_run_ids_json="{}",
                )
            )
        session.commit()
    finally:
        session.close()

    summary = shadow_summary(days=30)
    assert summary["total_scores"] == 1
    assert summary["span_days"] >= 40


def test_shadow_outcome_join_no_crash(shadow_env) -> None:
    evaluator = ShadowEvaluator()
    evaluator.score_cycle(
        cycle_id="cycle-shadow-2",
        pending_buys=[{"ticker": "MSFT_US_EQ", "conviction": 30, "decision": {"reasoning": "weak"}}],
    )
    result = join_shadow_outcomes(lookback_days=90)
    assert result["status"] == "completed"


def test_shadow_outcome_join_clears_stale_causal_match(shadow_env, monkeypatch) -> None:
    now = datetime.now(timezone.utc)
    session = get_session()
    try:
        session.add(
            DecisionShadowScore(
                cycle_id="stale-match",
                ticker="AAPL_US_EQ",
                decision_ts=now,
                champion_action="buy",
                policy_id="challenger_gbm",
                recommended_action="skip",
                scores_json="{}",
                artifact_run_ids_json="{}",
                outcome_json='{"trade_outcome_id": 99}',
                matured_at=now,
            )
        )
        session.commit()
    finally:
        session.close()

    monkeypatch.setattr("src.learning.evaluation.outcome_join._match_outcome", lambda *_: None)
    result = join_shadow_outcomes(lookback_days=90)

    assert result["status"] == "completed"
    assert result["updated"] == 1
    session = get_session()
    try:
        row = session.query(DecisionShadowScore).filter_by(cycle_id="stale-match").one()
        assert row.outcome_json is None
        assert row.matured_at is None
    finally:
        session.close()
