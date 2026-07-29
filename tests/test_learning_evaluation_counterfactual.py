"""Tests for champion/challenger counterfactual evaluation."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from src.data.database import engine, get_session
from src.data.models import Base, LearningEvaluationRun
from src.learning.evaluation.counterfactual import run_counterfactual_evaluation
from src.learning.evaluation.gates import check_promotion_gates
from src.learning.evaluation.policies import PolicyId


@pytest.fixture
def eval_sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("INVESTMENT_AGENT_LEARNING_ROOT", str(tmp_path))
    root = tmp_path
    parquet_dir = root / "data" / "learning" / "parquet" / "v6"
    exports_dir = root / "data" / "learning" / "exports" / "v6"
    parquet_dir.mkdir(parents=True)
    exports_dir.mkdir(parents=True)

    rows = []
    for i in range(10):
        label = ["big_winner", "big_loser", "neutral", "stall"][i % 4]
        pnl = 50.0 if label == "big_winner" else (-50.0 if label == "big_loser" else 5.0)
        rows.append(
            {
                "cycle_id": f"c{i}",
                "ticker": f"T{i}_US_EQ",
                "decision_ts": datetime(2026, 4, 1, tzinfo=timezone.utc),
                "action": "BUY",
                "conviction": 40 + i * 5,
                "label_3class": label,
                "ret_30d": pnl,
                "actually_traded": i % 2 == 0,
                "trade_pnl_gbp": pnl if i % 2 == 0 else None,
                "realized_pnl_pct": pnl if i % 2 == 0 else None,
            }
        )
    df = pd.DataFrame(rows)
    df.to_parquet(parquet_dir / "merged.parquet", index=False)

    with open(exports_dir / "memory_bundle.jsonl", "w", encoding="utf-8") as fh:
        for i, row in enumerate(rows):
            fh.write(
                json.dumps(
                    {
                        "doc_id": f"d{i}",
                        "ticker": row["ticker"],
                        "label_3class": row["label_3class"],
                        "metadata": {"label_3class": row["label_3class"]},
                    }
                )
                + "\n"
            )

    Base.metadata.create_all(bind=engine)
    return root


def test_counterfactual_evaluation_completes(eval_sandbox) -> None:
    result = run_counterfactual_evaluation(
        project_root=eval_sandbox,
        run_id="eval-test",
        policies=[
            PolicyId.CHAMPION_AS_IS,
            PolicyId.CHALLENGER_GBM,
            PolicyId.CHALLENGER_MEMORY,
            PolicyId.CHALLENGER_COMBINED,
        ],
    )
    assert result["status"] == "completed"
    assert result["n_rows"] == 10
    assert PolicyId.CHAMPION_AS_IS.value in result["policies"]
    assert PolicyId.CHALLENGER_COMBINED.value in result["policies"]
    assert "gates" in result
    assert (eval_sandbox / "data" / "learning" / "evaluation" / "eval-test" / "metrics.json").exists()

    session = get_session()
    try:
        row = session.query(LearningEvaluationRun).filter(LearningEvaluationRun.run_id == "eval-test").first()
        assert row is not None
        assert row.n_rows == 10
    finally:
        session.close()


def test_committee_policies_in_evaluation(eval_sandbox) -> None:
    rows = []
    for i in range(6):
        rows.append(
            {
                "cycle_id": f"c{i}",
                "ticker": f"T{i}_US_EQ",
                "decision_ts": datetime(2026, 4, 1, tzinfo=timezone.utc),
                "action": "BUY",
                "conviction": 70,
                "label_3class": "big_loser" if i % 2 == 0 else "big_winner",
                "ret_30d": -12.0 if i % 2 == 0 else 15.0,
                "moderation_consensus": "BLOCKED" if i == 0 else "APPROVED",
                "gpt_verdict": "DISAGREE" if i == 1 else "AGREE",
                "gemini_verdict": "DISAGREE" if i == 2 else "AGREE",
                "risk_verdict": "REJECT" if i == 3 else "APPROVE",
                "actually_traded": i >= 4,
                "trade_pnl_gbp": -40.0 if i == 4 else (50.0 if i == 5 else None),
                "realized_pnl_pct": -12.0 if i == 4 else (15.0 if i == 5 else None),
            }
        )
    df = pd.DataFrame(rows)
    parquet_dir = eval_sandbox / "data" / "learning" / "parquet" / "v6"
    df.to_parquet(parquet_dir / "merged.parquet", index=False)

    result = run_counterfactual_evaluation(
        project_root=eval_sandbox,
        run_id="eval-committee",
        policies=[
            PolicyId.CHAMPION_AS_IS,
            PolicyId.BASELINE_STRATEGY_ONLY,
            PolicyId.CHALLENGER_MODERATION,
            PolicyId.CHALLENGER_GPT_ONLY,
            PolicyId.CHALLENGER_GEMINI_ONLY,
            PolicyId.CHALLENGER_RISK_ONLY,
        ],
    )
    assert result["status"] == "completed"
    assert "committee" in result
    assert PolicyId.CHALLENGER_MODERATION.value in result["policies"]
    assert result["policies"][PolicyId.CHALLENGER_MODERATION.value]["forward_precision_at_veto"] is not None


def test_promotion_gates_low_sample_not_ready(eval_sandbox) -> None:
    result = run_counterfactual_evaluation(project_root=eval_sandbox, run_id="eval-gates")
    gates = check_promotion_gates(
        evaluation_metrics=result,
        closed_trades=int(result.get("closed_trades") or 0),
    )
    assert gates.tiers[0].passed is True
    assert gates.promotion_ready is False
    assert "Not promotion-ready" in gates.summary or "Continue shadow" in gates.summary


def test_realized_trade_metrics_count_each_outcome_once(eval_sandbox) -> None:
    buy_ts = datetime(2026, 4, 10, 14, 5, tzinfo=timezone.utc)
    sell_ts = datetime(2026, 4, 20, 14, 5, tzinfo=timezone.utc)
    rows = [
        {
            "cycle_id": "old-thesis",
            "ticker": "DUP_US_EQ",
            "decision_ts": datetime(2026, 4, 1, tzinfo=timezone.utc),
            "action": "BUY",
            "conviction": 70,
            "label_3class": "big_loser",
            "actually_traded": True,
            "trade_buy_timestamp": buy_ts,
            "trade_sell_timestamp": sell_ts,
            "trade_pnl_gbp": -10.0,
            "realized_pnl_pct": -2.0,
        },
        {
            "cycle_id": "entry-thesis",
            "ticker": "DUP_US_EQ",
            "decision_ts": buy_ts - pd.Timedelta(minutes=2),
            "action": "BUY",
            "conviction": 80,
            "label_3class": "big_loser",
            "actually_traded": True,
            "trade_buy_timestamp": buy_ts,
            "trade_sell_timestamp": sell_ts,
            "trade_pnl_gbp": -10.0,
            "realized_pnl_pct": -2.0,
        },
        {
            "cycle_id": "second-trade",
            "ticker": "WIN_US_EQ",
            "decision_ts": datetime(2026, 4, 12, tzinfo=timezone.utc),
            "action": "BUY",
            "conviction": 85,
            "label_3class": "big_winner",
            "actually_traded": True,
            "trade_outcome_id": 22,
            "trade_buy_timestamp": datetime(2026, 4, 12, 0, 5, tzinfo=timezone.utc),
            "trade_sell_timestamp": datetime(2026, 4, 25, tzinfo=timezone.utc),
            "trade_pnl_gbp": 20.0,
            "realized_pnl_pct": 4.0,
        },
    ]
    parquet = eval_sandbox / "data" / "learning" / "parquet" / "v6" / "merged.parquet"
    pd.DataFrame(rows).to_parquet(parquet, index=False)

    result = run_counterfactual_evaluation(
        project_root=eval_sandbox,
        run_id="eval-unique-trades",
        policies=[PolicyId.CHAMPION_AS_IS],
    )

    champion = result["policies"][PolicyId.CHAMPION_AS_IS.value]
    assert result["closed_trades"] == 2
    assert champion["realized_n"] == 2
    assert champion["realized_pnl_gbp_sum"] == pytest.approx(10.0)


def test_gate_summary_reports_actual_failed_requirement() -> None:
    evaluation = {
        "run_id": "eval-summary",
        "policies": {
            PolicyId.CHAMPION_AS_IS.value: {"realized_n": 250},
            PolicyId.CHALLENGER_COMBINED.value: {
                "net_counterfactual_gbp": 100.0,
                "mean_alpha_pct": -0.5,
            },
        },
    }
    train_metrics = {
        "gbm": {
            "aggregate_metrics": {
                "n_folds": 2,
                "per_class_recall": {"big_loser": 0.8, "big_winner": 0.5},
            },
            "decile_lift": [
                {"decile": 1, "mean_ret_30d_pct": -1.0},
                {"decile": 10, "mean_ret_30d_pct": 4.0},
            ],
        }
    }

    gates = check_promotion_gates(
        evaluation_metrics=evaluation,
        train_metrics=train_metrics,
        closed_trades=250,
        compute_alpha_enabled=True,
    )

    assert gates.promotion_ready is False
    assert "Mean alpha not positive" in gates.summary
    assert "realized n < 200" not in gates.summary
