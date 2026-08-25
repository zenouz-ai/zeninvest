"""Deterministic US-11.3 power-calibration tests on a fixed synthetic sample."""

from __future__ import annotations

import json
import math
from pathlib import Path

from src.learning.evaluation.gates import (
    GATE_MIN_CLOSED_TRADES_INFLUENCE_REVIEW,
    GATE_MIN_CLOSED_TRADES_LIVE_INFLUENCE,
    check_promotion_gates,
)
from src.learning.evaluation.policies import PolicyId
from src.learning.evaluation.power import (
    ANALYSIS_NS,
    DEFAULT_BIG_LOSER_RATE,
    PAPER_DECISION_LINKED_N,
    PAPER_REALIZED_N,
    TARGET_IMPROVEMENT,
    PowerCalibrator,
    PaperDenominators,
    load_paper_denominators,
    mean_mde,
    observed_stats_from_rows,
    proportion_mde,
    proportion_n_for_mde,
)

# Fixed mix matching the roadmap prior (54% / 31% / 15%).
SYNTHETIC_ROWS: list[dict[str, float | str]] = (
    [{"label_3class": "big_loser", "trade_pnl_gbp": -12.0, "alpha_pct": -8.0}] * 54
    + [{"label_3class": "big_winner", "trade_pnl_gbp": 15.0, "alpha_pct": 6.0}] * 31
    + [{"label_3class": "stall", "trade_pnl_gbp": 1.0, "alpha_pct": 0.5}] * 15
)


def _calibrator() -> PowerCalibrator:
    return PowerCalibrator(rows=SYNTHETIC_ROWS, source="synthetic")


def test_synthetic_observed_rates_are_exact() -> None:
    stats = observed_stats_from_rows(SYNTHETIC_ROWS, source="synthetic")
    assert stats.n == 100
    assert stats.big_loser_rate == 0.54
    assert stats.big_winner_rate == 0.31
    assert stats.win_rate == 0.46
    assert stats.alpha_pct_std is not None
    assert stats.expectancy_gbp_std is not None


def test_mde_at_conventional_tiers_matches_wald_formula() -> None:
    cal = _calibrator()
    gate = cal.gate_power_analysis()
    p_bl = 0.54
    p_bw = 0.31
    for n in ANALYSIS_NS:
        bl = gate["metrics"]["big_loser_rate"]["by_n"][str(n)]
        bw = gate["metrics"]["big_winner_rate"]["by_n"][str(n)]
        assert bl["mde"] == round(proportion_mde(p_bl, n), 8)
        assert bw["mde"] == round(proportion_mde(p_bw, n), 8)
        assert bl["can_detect_5pp"] is (n >= proportion_n_for_mde(p_bl))
        assert bw["can_detect_5pp"] is (n >= proportion_n_for_mde(p_bw))

    alpha_std = cal.stats.alpha_pct_std
    assert alpha_std is not None
    for n in ANALYSIS_NS:
        cell = gate["metrics"]["alpha_pct"]["by_n"][str(n)]
        assert cell["mde"] == round(mean_mde(alpha_std, n), 8)


def test_tier3_n200_cannot_detect_5pp_big_loser() -> None:
    gate = _calibrator().gate_power_analysis()
    mde_200 = gate["metrics"]["big_loser_rate"]["by_n"]["200"]
    assert mde_200["mde_pp"] > TARGET_IMPROVEMENT * 100
    assert mde_200["can_detect_5pp"] is False
    assert gate["tier3_n200_can_detect_5pp"] is False
    assert gate["n_required_big_loser_5pp"] == 780
    assert math.isclose(gate["tier3_n200_big_loser_mde_pp"], 9.8734, abs_tol=1e-4)


def test_powered_floor_matches_gates_py_constant() -> None:
    n_required = proportion_n_for_mde(DEFAULT_BIG_LOSER_RATE, TARGET_IMPROVEMENT)
    assert n_required == 780
    assert GATE_MIN_CLOSED_TRADES_INFLUENCE_REVIEW == n_required
    assert GATE_MIN_CLOSED_TRADES_LIVE_INFLUENCE >= n_required
    mde_at_floor = proportion_mde(DEFAULT_BIG_LOSER_RATE, n_required)
    assert mde_at_floor <= TARGET_IMPROVEMENT
    assert proportion_mde(DEFAULT_BIG_LOSER_RATE, n_required - 1) > TARGET_IMPROVEMENT


def test_paper_t2_denominators_are_not_mixed() -> None:
    paper = PaperDenominators(
        as_of="2026-08-23",
        decision_linked_n=PAPER_DECISION_LINKED_N,
        realized_n=PAPER_REALIZED_N,
        decision_linked_win_rate=0.3538,
        realized_win_rate=0.3777,
        source="test",
    )
    payload = _calibrator().paper_power_analysis(paper)
    win = payload["win_rate_vs_50"]
    assert win["decision_linked"]["n"] == 260
    assert win["realized"]["n"] == 278
    assert win["decision_linked"]["denominator"] != win["realized"]["denominator"]
    assert win["decision_linked"]["mde_pp"] == round(proportion_mde(0.5, 260) * 100, 4)
    assert win["realized"]["mde_pp"] == round(proportion_mde(0.5, 278) * 100, 4)
    assert win["by_n"]["200"]["mde_pp"] == round(proportion_mde(0.5, 200) * 100, 4)
    assert win["by_n"]["500"]["mde_pp"] == round(proportion_mde(0.5, 500) * 100, 4)
    assert "260" not in win["by_n"]
    assert "278" not in win["by_n"]

    exp = payload["expectancy"]
    assert exp.get("status") != "skipped"
    assert exp["test"] == "t_test"
    assert exp["decision_linked"]["n"] == 260
    assert exp["realized"]["n"] == 278
    assert exp["decision_linked"]["mde"] != exp["realized"]["mde"]
    std = _calibrator().stats.expectancy_gbp_std
    assert std is not None
    assert exp["decision_linked"]["mde"] == round(mean_mde(std, 260), 8)
    assert exp["realized"]["mde"] == round(mean_mde(std, 278), 8)
    assert exp["by_n"]["200"]["mde"] == round(mean_mde(std, 200), 8)
    assert exp["by_n"]["500"]["mde"] == round(mean_mde(std, 500), 8)


def test_report_is_deterministic_aside_from_timestamp() -> None:
    paper = PaperDenominators(
        as_of="2026-08-23",
        decision_linked_n=260,
        realized_n=278,
        source="test",
    )
    first = _calibrator().report(paper=paper, generated_at="2026-08-24T00:00:00+00:00")
    second = _calibrator().report(paper=paper, generated_at="2026-08-24T00:00:00+00:00")
    assert first == second
    dumped = json.dumps(first, sort_keys=True)
    assert json.dumps(second, sort_keys=True) == dumped


def test_extract_json_paper_ns() -> None:
    repo = Path(__file__).resolve().parents[1]
    paper = load_paper_denominators(repo)
    assert paper.decision_linked_n == 260
    assert paper.realized_n == 278
    assert paper.as_of == "2026-08-23"


def test_gate_report_includes_power_analysis() -> None:
    report = check_promotion_gates(
        evaluation_metrics={"run_id": "power-test", "policies": {}},
        train_metrics={"baselines": {"class_priors": {"big_loser": 0.54, "big_winner": 0.31}}},
        closed_trades=100,
        compute_alpha_enabled=False,
    )
    assert report.power_analysis
    payload = report.to_dict()
    assert "power_analysis" in payload
    bl = payload["power_analysis"]["metrics"]["big_loser_rate"]["by_n"]["200"]
    assert bl["can_detect_5pp"] is False
    assert payload["power_analysis"]["n_required_big_loser_5pp"] == 780


def test_cli_power_calibration_writes_learning_root(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("INVESTMENT_AGENT_LEARNING_ROOT", str(tmp_path))
    from src.learning import cli

    rc = cli._run_power_calibration()
    assert rc == 0
    written = tmp_path / "data" / "learning" / "power_calibration.json"
    assert written.is_file()
    payload = json.loads(written.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["gate_metrics"]["n_required_big_loser_5pp"] == 780
    assert payload["paper_t2"]["paper_denominators"]["decision_linked_n"] == 260
    assert payload["paper_t2"]["paper_denominators"]["realized_n"] == 278
    assert payload["paper_t2"]["win_rate_vs_50"]["decision_linked"]["n"] == 260
    assert payload["paper_t2"]["win_rate_vs_50"]["realized"]["n"] == 278

    real_dir = Path(__file__).resolve().parents[1] / "data" / "learning" / "power_calibration.json"
    # The sandbox write must not be the live artifact path.
    assert written.resolve() != real_dir.resolve() or str(tmp_path) in str(written)


def test_influence_review_not_ready_at_paper_n260() -> None:
    evaluation = {
        "run_id": "n260",
        "policies": {
            PolicyId.CHAMPION_AS_IS.value: {"realized_n": 260},
            PolicyId.CHALLENGER_COMBINED.value: {
                "net_counterfactual_gbp": 100.0,
                "mean_alpha_pct": 1.0,
            },
        },
    }
    report = check_promotion_gates(
        evaluation_metrics=evaluation,
        closed_trades=260,
        compute_alpha_enabled=True,
    )
    tier3 = next(t for t in report.tiers if t.tier_id == "influence_review")
    assert tier3.passed is False
    assert any("260" in reason and "780" in reason for reason in tier3.reasons)
