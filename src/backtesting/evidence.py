"""One evidence run: primary window, three scenarios, folds, and the grid.

Scenario returns are measured here and passed to the gate. A config file
cannot supply them.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from src.backtesting.coverage import FAILURE_TICKERS
from src.backtesting.decision import gate_from_run
from src.backtesting.sensitivity import sensitivity_grid

SCENARIO_ORDER = ("bull", "bear", "sideways")
WindowRunner = Callable[[dict[str, Any]], dict[str, Any]]


def assert_no_supplied_scenarios(config: dict[str, Any]) -> None:
    """Reject a config that tries to hand the gate its scenario returns."""
    if "scenario_returns_pct" in config and config.get("scenario_returns_pct") is not None:
        raise ValueError(
            "scenario_returns_pct cannot be set in config. The evidence run measures it."
        )


def run_evidence(
    config: dict[str, Any],
    scenario_configs: Sequence[tuple[str, dict[str, Any]]],
    *,
    run_window: WindowRunner,
    run_folds: Callable[[dict[str, Any]], list[dict[str, Any]]],
    coverage_ratio: float | None,
    window_coverage: dict[str, float | None] | None,
    fold_coverage: dict[str, float | None] | None,
    failure_bars: dict[str, str],
) -> dict[str, Any]:
    """Run every leg and feed the measured scenario returns to the gate.

    ``run_window`` and ``run_folds`` perform the backtests. This function does
    not read scenario returns from ``config``.
    """
    assert_no_supplied_scenarios(config)
    ordered = list(scenario_configs)
    names = [name for name, _scenario in ordered]
    if names != list(SCENARIO_ORDER):
        raise ValueError("The evidence run needs bull, bear, and sideways, in that order.")
    for _name, scenario in ordered:
        assert_no_supplied_scenarios(scenario)

    primary = run_window(dict(config))
    scenarios: dict[str, dict[str, Any]] = {}
    for name, scenario in ordered:
        scenarios[name] = run_window(dict(scenario))
    folds = run_folds(dict(config))
    grid: list[dict[str, Any]] = []
    for cell in sensitivity_grid(exit_rank_mult=float(config.get("exit_rank_mult", 2))):
        cell_config = dict(config)
        cell_config.update(
            {
                "rank_n": cell["rank_n"],
                "rebalance": cell["rebalance"],
                "slippage_bps": cell["slippage_bps"],
                "exit_rank_mult": cell["exit_rank_mult"],
            }
        )
        cell_config.pop("scenario_returns_pct", None)
        grid.append({"cell": cell, "result": run_window(cell_config)})

    measured_raw = [(scenarios[name].get("metrics") or {}).get("cagr_pct") for name in SCENARIO_ORDER]
    primary_metrics = primary.get("metrics") or {}
    if any(value is None for value in measured_raw):
        gate = gate_from_run(
            coverage_ratio=coverage_ratio,
            window_coverage=window_coverage,
            fold_coverage=fold_coverage,
            cagr_pct=primary_metrics.get("cagr_pct"),
            max_drawdown_pct=primary_metrics.get("max_drawdown_pct"),
            scenario_returns_pct=None,
            matched_index_cagr_pct=primary_metrics.get("matched_index_cagr_pct"),
            failure_bars=failure_bars,
        )
        if "scenario_returns_missing" in gate.get("reasons", []):
            gate["reasons"] = [
                "scenario_return_missing" if reason == "scenario_returns_missing" else reason
                for reason in gate["reasons"]
            ]
        return {
            "gate": gate,
            "primary": primary,
            "scenarios": scenarios,
            "folds": folds,
            "grid": grid,
        }
    measured = [float(value) for value in measured_raw if value is not None]
    gate = gate_from_run(
        coverage_ratio=coverage_ratio,
        window_coverage=window_coverage,
        fold_coverage=fold_coverage,
        cagr_pct=primary_metrics.get("cagr_pct"),
        max_drawdown_pct=primary_metrics.get("max_drawdown_pct"),
        scenario_returns_pct=measured,
        matched_index_cagr_pct=primary_metrics.get("matched_index_cagr_pct"),
        failure_bars=failure_bars,
    )
    return {
        "gate": gate,
        "primary": primary,
        "scenarios": scenarios,
        "folds": folds,
        "grid": grid,
    }


def continuing_failure_bars() -> dict[str, str]:
    """The D4 status map when every required name has post-halt bars."""
    return {ticker: "continues" for ticker in FAILURE_TICKERS}


def _leg_summary(result: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "metrics": result.get("metrics") or {},
        "coverage": result.get("coverage") or {},
    }
    if result.get("error"):
        summary["error"] = result["error"]
    return summary


def evidence_record(outcome: dict[str, Any]) -> dict[str, Any]:
    """Gate plus each leg. The file has to be enough to audit the decision."""
    return {
        "gate": outcome["gate"],
        "primary": _leg_summary(outcome.get("primary") or {}),
        "scenarios": {
            name: _leg_summary(result)
            for name, result in (outcome.get("scenarios") or {}).items()
        },
        "folds": outcome.get("folds") or [],
        "grid": [
            {"cell": item.get("cell"), "result": _leg_summary(item.get("result") or {})}
            for item in (outcome.get("grid") or [])
        ],
    }
