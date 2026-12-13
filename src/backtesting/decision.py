"""GO / NO-GO / defer for the Rules-arm backtest.

The primary run is evidence only when point-in-time SP500 membership is present
and at least 98% of member-days are rankable, overall and in every scenario
window and yearly fold. Otherwise the decision is deferred.
"""

from __future__ import annotations

from typing import Any

from src.backtesting.coverage import FAILURE_TICKERS, SCENARIO_WINDOWS

# One home for the coverage gate. 98% of rankable member-days.
COVERAGE_MIN_RATIO = 0.98
REQUIRED_INDEXES = frozenset({"SP500"})
REQUIRED_WINDOWS = tuple(SCENARIO_WINDOWS)


def implied_coverage(
    *,
    stayer_member_days: int,
    leaver_member_days: int,
    stayer_price_rate: float,
    leaver_price_rate: float,
) -> float:
    """Priced member-days over listed member-days, from a two-group rate."""
    total = stayer_member_days + leaver_member_days
    if total <= 0:
        return 0.0
    priced = stayer_member_days * stayer_price_rate + leaver_member_days * leaver_price_rate
    return priced / total


def choose_cadence(
    *,
    monthly_cagr_pct: float,
    quarterly_cagr_pct: float,
    monthly_drawdown_pct: float,
    quarterly_drawdown_pct: float,
) -> str:
    """Pre-registered cadence pick. Monthly is the candidate.

    Quarterly replaces it only when both cells clear CAGR > 0 and drawdown
    < 30% and quarterly's CAGR is higher. A failing monthly cell is not rescued.
    """
    monthly_ok = monthly_cagr_pct > 0 and monthly_drawdown_pct < 30
    quarterly_ok = quarterly_cagr_pct > 0 and quarterly_drawdown_pct < 30
    if monthly_ok and quarterly_ok and quarterly_cagr_pct > monthly_cagr_pct:
        return "quarterly"
    return "monthly"


def exposure_matched_return(previous_invested_fraction: float, benchmark_return: float) -> float:
    """Previous-close invested fraction times that day's GBP ``^SP500TR`` return.

    The rest is cash at 0%. The matched series pays no costs. No new constant.
    """
    fraction = min(max(float(previous_invested_fraction), 0.0), 1.0)
    return fraction * float(benchmark_return)


def matched_index_cagr_pct(
    invested_fraction_at_close: list[float],
    benchmark_levels: list[float | None],
) -> float | None:
    """CAGR of the previous-close invested fraction times the GBP index return.

    Cash earns 0%. The series pays no costs. A day with no index print is
    skipped. The figure is unavailable when fewer than two prints exist.
    The book may already be invested at the first close; that fraction scales
    the next move.
    """
    if len(benchmark_levels) != len(invested_fraction_at_close):
        return None
    # Holidays have no index print. Use the last session's close and the
    # invested fraction at that close. A cache with no levels stays unavailable.
    points = [
        (fraction, level)
        for fraction, level in zip(invested_fraction_at_close, benchmark_levels)
        if level is not None and level > 0
    ]
    if len(points) < 2:
        return None
    equity = 1.0
    curve: list[tuple[int, float]] = [(0, equity)]
    for index in range(1, len(points)):
        previous_fraction, previous_level = points[index - 1]
        _fraction, current_level = points[index]
        step = exposure_matched_return(previous_fraction, current_level / previous_level - 1.0)
        equity *= 1.0 + step
        curve.append((index, equity))
    from src.backtesting.metrics import compute_metrics

    return compute_metrics(curve, []).get("cagr_pct")


def gate_from_run(
    *,
    coverage_ratio: float | None,
    window_coverage: dict[str, float | None] | None,
    fold_coverage: dict[str, float | None] | None,
    cagr_pct: float | None,
    max_drawdown_pct: float | None,
    scenario_returns_pct: list[float] | None,
    matched_index_cagr_pct: float | None,
    failure_bars: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The adopted outcome table for one finished run.

    Data gates are read first. Missing bull/bear/sideways returns are a deferral,
    not a no-go: P3 has not been measured.
    """
    probe = rules_arm_decision(
        indexes_present=set(REQUIRED_INDEXES),
        coverage_ratio=coverage_ratio,
        window_coverage=window_coverage,
        fold_coverage=fold_coverage,
        cagr_pct=1.0,
        max_drawdown_pct=1.0,
        scenario_returns_pct=[1.0, 1.0, 1.0],
        matched_index_cagr_pct=0.0,
        failure_bars=failure_bars,
    )
    if probe["decision"] == "defer":
        return probe
    if scenario_returns_pct is None:
        return {
            "decision": "defer",
            "go_eligible": False,
            "reasons": ["scenario_returns_missing"],
            "indexes_missing": [],
            "coverage_ratio": coverage_ratio,
            "matched_index_cagr_pct": matched_index_cagr_pct,
        }
    return rules_arm_decision(
        indexes_present=set(REQUIRED_INDEXES),
        coverage_ratio=coverage_ratio,
        window_coverage=window_coverage,
        fold_coverage=fold_coverage,
        cagr_pct=cagr_pct,
        max_drawdown_pct=max_drawdown_pct,
        scenario_returns_pct=scenario_returns_pct,
        matched_index_cagr_pct=matched_index_cagr_pct,
        failure_bars=failure_bars,
    )


def exposure_matched_returns(
    invested_fraction_at_close: list[float],
    benchmark_returns: list[float],
) -> list[float]:
    """``benchmark_returns[i]`` uses the invested fraction at the previous close.

    The book starts in cash, so the first benchmark move is scaled by 0 unless
    the caller passes a fraction from before the first return.
    """
    if len(benchmark_returns) != len(invested_fraction_at_close):
        raise ValueError("invested fractions and benchmark returns must be the same length")
    previous = 0.0
    out: list[float] = []
    for fraction, benchmark_return in zip(invested_fraction_at_close, benchmark_returns):
        out.append(exposure_matched_return(previous, benchmark_return))
        previous = fraction
    return out


def _below_coverage(ratio: float | None) -> bool:
    return ratio is None or ratio < COVERAGE_MIN_RATIO


def rules_arm_decision(
    *,
    indexes_present: set[str] | frozenset[str],
    coverage_ratio: float | None,
    window_coverage: dict[str, float | None] | None = None,
    fold_coverage: dict[str, float | None] | None = None,
    cagr_pct: float | None = None,
    max_drawdown_pct: float | None = None,
    scenario_returns_pct: list[float] | None = None,
    matched_index_cagr_pct: float | None = None,
    failure_bars: dict[str, str] | None = None,
) -> dict[str, Any]:
    """One of ``defer``, ``no-go``, ``no-go-selection``, or ``go``.

    Data gates (membership, overall coverage, every scenario window, every
    yearly fold, and failed-name bars when they are supplied) are read first.
    Performance is ignored until those pass. P1–P3 failing is ``no-go``.
    P1–P3 passing and P4 failing is ``no-go-selection``. A missing
    matched-index figure is still a data gap.
    """
    missing = sorted(REQUIRED_INDEXES - set(indexes_present))
    reasons: list[str] = []
    if missing:
        reasons.append("point_in_time_membership_incomplete")
    if window_coverage is None or any(name not in window_coverage for name in REQUIRED_WINDOWS):
        reasons.append("coverage_windows_missing")
    if not fold_coverage:
        reasons.append("coverage_folds_missing")
    ratios = [coverage_ratio]
    ratios.extend((window_coverage or {}).values())
    ratios.extend((fold_coverage or {}).values())
    if any(_below_coverage(ratio) for ratio in ratios):
        reasons.append("coverage_below_98")
    if failure_bars is not None and any(failure_bars.get(ticker) != "continues" for ticker in FAILURE_TICKERS):
        reasons.append("failed_name_bars_incomplete")
    if reasons:
        return {
            "decision": "defer",
            "go_eligible": False,
            "reasons": reasons,
            "indexes_missing": missing,
            "coverage_ratio": coverage_ratio,
        }
    returns = list(scenario_returns_pct or [])
    positive = sum(1 for value in returns if value > 0)
    performance_ok = (
        cagr_pct is not None
        and max_drawdown_pct is not None
        and cagr_pct > 0
        and max_drawdown_pct < 30
        and positive >= 2
    )
    base = {
        "go_eligible": True,
        "indexes_missing": [],
        "coverage_ratio": coverage_ratio,
        "positive_scenarios": positive,
        "cagr_pct": cagr_pct,
        "max_drawdown_pct": max_drawdown_pct,
        "matched_index_cagr_pct": matched_index_cagr_pct,
    }
    if not performance_ok:
        return {"decision": "no-go", "reasons": ["performance_gate_failed"], **base}
    if matched_index_cagr_pct is None:
        return {
            "decision": "defer",
            "go_eligible": False,
            "reasons": ["exposure_matched_index_missing"],
            "indexes_missing": [],
            "coverage_ratio": coverage_ratio,
        }
    if cagr_pct < matched_index_cagr_pct:
        return {"decision": "no-go-selection", "reasons": ["selection_gate_failed"], **base}
    return {"decision": "go", "reasons": [], **base}
