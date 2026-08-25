"""Statistical power calibration for promotion-gate sample sizes (US-11.3).

Computes minimum detectable effects (MDEs) at conventional tier sizes
(n=50, 200, 500) and at the paper T2 denominators, given observed outcome
variance. Rate metrics use a one-sample two-proportion z-test (Wald);
means use a one-sample t-test under the normal approximation.

The n=200 influence-review floor cannot detect a 5pp improvement in
``big_loser_rate`` at the calibration prior p=0.54 (MDE ≈ 9.87pp). The
powered floor is 780; see ``data/learning/power_calibration.json`` after
``poetry run python -m src.learning.cli power-calibration``.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist, mean, stdev
from typing import Any, Iterable, Mapping, Sequence

ALPHA = 0.05
POWER = 0.80
TARGET_IMPROVEMENT_PP = 5.0
TARGET_IMPROVEMENT = TARGET_IMPROVEMENT_PP / 100.0
ANALYSIS_NS: tuple[int, ...] = (50, 200, 500)

# Roadmap-stated class mix used when a sample is not supplied.
DEFAULT_BIG_LOSER_RATE = 0.54
DEFAULT_BIG_WINNER_RATE = 0.31

# Paper T2 freeze (fixtures/dev/paper/extract.json, as-of 2026-08-23).
# Do not mix these denominators.
PAPER_EXTRACT_REL = Path("fixtures") / "dev" / "paper" / "extract.json"
PAPER_DECISION_LINKED_N = 260
PAPER_REALIZED_N = 278

Z_ALPHA_2 = NormalDist().inv_cdf(1.0 - ALPHA / 2.0)
Z_POWER = NormalDist().inv_cdf(POWER)
Z_SUM = Z_ALPHA_2 + Z_POWER

POWER_CALIBRATION_SCHEMA = 1


def proportion_mde(p: float, n: int) -> float:
    """Wald MDE for a one-sample / two-proportion z-test at sample size n.

    ``mde = (z_{α/2} + z_{1-β}) * sqrt(p(1-p)/n)`` with two-sided α=0.05
    and 80% power. ``p`` is the baseline rate (or p0=0.5 for a test vs 50%).
    """
    if n <= 0:
        return float("inf")
    p_clipped = min(max(float(p), 1e-12), 1.0 - 1e-12)
    return Z_SUM * math.sqrt(p_clipped * (1.0 - p_clipped) / n)


def proportion_n_for_mde(p: float, delta: float = TARGET_IMPROVEMENT) -> int:
    """Smallest n with Wald MDE ≤ ``delta`` (two-sided α=0.05, 80% power)."""
    if delta <= 0:
        raise ValueError("delta must be positive")
    p_clipped = min(max(float(p), 1e-12), 1.0 - 1e-12)
    raw = (Z_SUM**2) * p_clipped * (1.0 - p_clipped) / (delta**2)
    return max(1, math.ceil(raw))


def mean_mde(std: float, n: int) -> float:
    """MDE for a one-sample t-test (normal approximation) at sample size n.

    ``mde = (z_{α/2} + z_{1-β}) * s / sqrt(n)``. Units match ``std``.
    """
    if n <= 0 or std < 0:
        return float("inf")
    return Z_SUM * float(std) / math.sqrt(n)


def mean_n_for_mde(std: float, delta: float) -> int:
    """Smallest n with t-test (z-approx) MDE ≤ ``delta``."""
    if delta <= 0:
        raise ValueError("delta must be positive")
    if std <= 0:
        return 2
    raw = (Z_SUM**2) * (float(std) ** 2) / (delta**2)
    return max(2, math.ceil(raw))


def _round_mde(value: float) -> float:
    if not math.isfinite(value):
        return value
    return round(value, 8)


def _mde_pp(mde: float) -> float:
    return round(mde * 100.0, 4)


def _rate_cell(p: float, n: int) -> dict[str, Any]:
    mde = proportion_mde(p, n)
    n_required = proportion_n_for_mde(p, TARGET_IMPROVEMENT)
    return {
        "n": n,
        "mde": _round_mde(mde),
        "mde_pp": _mde_pp(mde),
        "can_detect_5pp": n >= n_required,
        "two_sample_mde": _round_mde(mde * math.sqrt(2.0)),
        "two_sample_mde_pp": _mde_pp(mde * math.sqrt(2.0)),
    }


def _mean_cell(std: float, n: int, *, unit: str) -> dict[str, Any]:
    mde = mean_mde(std, n)
    cell: dict[str, Any] = {
        "n": n,
        "mde": _round_mde(mde),
        "unit": unit,
    }
    if unit in {"pct", "pp"}:
        cell["mde_pp"] = round(mde, 4)
        n_required = mean_n_for_mde(std, TARGET_IMPROVEMENT_PP)
        cell["can_detect_5pp"] = n >= n_required
    return cell


def _by_n_rates(p: float, ns: Sequence[int]) -> dict[str, dict[str, Any]]:
    return {str(n): _rate_cell(p, n) for n in ns}


def _finite_floats(values: Iterable[Any]) -> list[float]:
    out: list[float] = []
    for value in values:
        if value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            out.append(number)
    return out


@dataclass(frozen=True)
class ObservedStats:
    n: int
    big_loser_rate: float
    big_winner_rate: float
    win_rate: float | None
    alpha_pct_mean: float | None
    alpha_pct_std: float | None
    expectancy_gbp_mean: float | None
    expectancy_gbp_std: float | None
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "big_loser_rate": self.big_loser_rate,
            "big_winner_rate": self.big_winner_rate,
            "win_rate": self.win_rate,
            "alpha_pct_mean": self.alpha_pct_mean,
            "alpha_pct_std": self.alpha_pct_std,
            "expectancy_gbp_mean": self.expectancy_gbp_mean,
            "expectancy_gbp_std": self.expectancy_gbp_std,
            "source": self.source,
        }


@dataclass(frozen=True)
class PaperDenominators:
    as_of: str
    decision_linked_n: int
    realized_n: int
    decision_linked_win_rate: float | None = None
    realized_win_rate: float | None = None
    source: str = str(PAPER_EXTRACT_REL)

    def to_dict(self) -> dict[str, Any]:
        return {
            "as_of": self.as_of,
            "decision_linked_n": self.decision_linked_n,
            "realized_n": self.realized_n,
            "decision_linked_win_rate": self.decision_linked_win_rate,
            "realized_win_rate": self.realized_win_rate,
            "source": self.source,
            "note": "Do not mix decision-linked n with realized-row n.",
        }


def default_paper_denominators() -> PaperDenominators:
    return PaperDenominators(
        as_of="2026-08-23",
        decision_linked_n=PAPER_DECISION_LINKED_N,
        realized_n=PAPER_REALIZED_N,
        source="hardcoded T2 freeze fallback (extract.json unavailable)",
    )


def load_paper_denominators(repo_root: Path) -> PaperDenominators:
    """Load T2 ns from the committed paper extract. Never hits the live DB."""
    path = repo_root / PAPER_EXTRACT_REL
    if not path.is_file():
        return default_paper_denominators()
    payload = json.loads(path.read_text(encoding="utf-8"))
    analysis = (payload.get("exclusion_flow") or {}).get("analysis_set") or {}
    realized = (payload.get("entry_quality") or {}).get("all_time_realized_rows") or {}
    decision_n = int(analysis.get("n") or PAPER_DECISION_LINKED_N)
    realized_n = int(realized.get("n") or PAPER_REALIZED_N)
    return PaperDenominators(
        as_of=str(payload.get("as_of") or "2026-08-23"),
        decision_linked_n=decision_n,
        realized_n=realized_n,
        decision_linked_win_rate=_optional_float(analysis.get("win_rate")),
        realized_win_rate=_optional_float(realized.get("win_rate")),
        source=str(PAPER_EXTRACT_REL),
    )


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def observed_stats_from_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    source: str = "sample",
) -> ObservedStats:
    """Summarise a realized-trade sample. Empty input falls back to defaults."""
    if not rows:
        return ObservedStats(
            n=0,
            big_loser_rate=DEFAULT_BIG_LOSER_RATE,
            big_winner_rate=DEFAULT_BIG_WINNER_RATE,
            win_rate=None,
            alpha_pct_mean=None,
            alpha_pct_std=None,
            expectancy_gbp_mean=None,
            expectancy_gbp_std=None,
            source="default_priors",
        )

    labels = [str(row.get("label_3class") or "") for row in rows]
    n = len(rows)
    n_bl = sum(1 for label in labels if label == "big_loser")
    n_bw = sum(1 for label in labels if label == "big_winner")
    p_bl = n_bl / n if n else DEFAULT_BIG_LOSER_RATE
    p_bw = n_bw / n if n else DEFAULT_BIG_WINNER_RATE

    pnls = _finite_floats(row.get("trade_pnl_gbp") for row in rows)
    if not pnls:
        pnls = _finite_floats(row.get("realized_pnl_pct") for row in rows)
        win_values = pnls
    else:
        win_values = pnls
    win_rate = (sum(1 for value in win_values if value > 0) / len(win_values)) if win_values else None

    alphas = _finite_floats(row.get("alpha_pct") for row in rows)
    gbp = _finite_floats(row.get("trade_pnl_gbp") for row in rows)

    return ObservedStats(
        n=n,
        big_loser_rate=p_bl,
        big_winner_rate=p_bw,
        win_rate=win_rate,
        alpha_pct_mean=mean(alphas) if alphas else None,
        alpha_pct_std=stdev(alphas) if len(alphas) >= 2 else None,
        expectancy_gbp_mean=mean(gbp) if gbp else None,
        expectancy_gbp_std=stdev(gbp) if len(gbp) >= 2 else None,
        source=source,
    )


class PowerCalibrator:
    """Minimum-detectable-effect calculator for gate and paper metrics."""

    def __init__(
        self,
        stats: ObservedStats | None = None,
        *,
        rows: Sequence[Mapping[str, Any]] | None = None,
        source: str = "sample",
    ) -> None:
        if stats is not None:
            self.stats = stats
        elif rows is not None:
            self.stats = observed_stats_from_rows(rows, source=source)
        else:
            self.stats = observed_stats_from_rows([], source="default_priors")

    @classmethod
    def from_priors(
        cls,
        *,
        big_loser_rate: float = DEFAULT_BIG_LOSER_RATE,
        big_winner_rate: float = DEFAULT_BIG_WINNER_RATE,
        n: int = 0,
        alpha_pct_std: float | None = None,
        expectancy_gbp_std: float | None = None,
        win_rate: float | None = None,
        source: str = "priors",
    ) -> "PowerCalibrator":
        stats = ObservedStats(
            n=n,
            big_loser_rate=float(big_loser_rate),
            big_winner_rate=float(big_winner_rate),
            win_rate=win_rate,
            alpha_pct_mean=None,
            alpha_pct_std=alpha_pct_std,
            expectancy_gbp_mean=None,
            expectancy_gbp_std=expectancy_gbp_std,
            source=source,
        )
        return cls(stats)

    @classmethod
    def from_evaluation_metrics(
        cls,
        evaluation_metrics: Mapping[str, Any] | None = None,
        train_metrics: Mapping[str, Any] | None = None,
    ) -> "PowerCalibrator":
        """Build from gate-check inputs; fall back to the 0.54 / 0.31 priors."""
        priors = ((train_metrics or {}).get("baselines") or {}).get("class_priors") or {}
        p_bl = _optional_float(priors.get("big_loser")) or DEFAULT_BIG_LOSER_RATE
        p_bw = _optional_float(priors.get("big_winner")) or DEFAULT_BIG_WINNER_RATE
        n = 0
        eval_metrics = evaluation_metrics or {}
        champion = (eval_metrics.get("policies") or {}).get("champion_as_is") or {}
        n = int(champion.get("realized_n") or eval_metrics.get("closed_trades") or 0)
        return cls.from_priors(
            big_loser_rate=p_bl,
            big_winner_rate=p_bw,
            n=n,
            source="evaluation_priors" if priors else "default_priors",
        )

    def gate_power_analysis(self) -> dict[str, Any]:
        """MDE at each conventional tier and whether it can detect a 5pp move."""
        stats = self.stats
        p_bl = stats.big_loser_rate
        p_bw = stats.big_winner_rate
        n_required_bl = proportion_n_for_mde(p_bl, TARGET_IMPROVEMENT)
        n_required_bw = proportion_n_for_mde(p_bw, TARGET_IMPROVEMENT)
        mde_200_bl = proportion_mde(p_bl, 200)

        metrics: dict[str, Any] = {
            "big_loser_rate": {
                "observed": p_bl,
                "test": "two_proportion",
                "design": "one_sample",
                "by_n": _by_n_rates(p_bl, ANALYSIS_NS),
                "n_required_for_5pp": n_required_bl,
            },
            "big_winner_rate": {
                "observed": p_bw,
                "test": "two_proportion",
                "design": "one_sample",
                "by_n": _by_n_rates(p_bw, ANALYSIS_NS),
                "n_required_for_5pp": n_required_bw,
            },
        }
        if stats.alpha_pct_std is not None:
            metrics["alpha_pct"] = {
                "observed_std": stats.alpha_pct_std,
                "observed_mean": stats.alpha_pct_mean,
                "test": "t_test",
                "design": "one_sample",
                "unit": "pct",
                "by_n": {
                    str(n): _mean_cell(stats.alpha_pct_std, n, unit="pct") for n in ANALYSIS_NS
                },
                "n_required_for_5pp": mean_n_for_mde(stats.alpha_pct_std, TARGET_IMPROVEMENT_PP),
            }
        else:
            metrics["alpha_pct"] = {
                "test": "t_test",
                "design": "one_sample",
                "unit": "pct",
                "status": "skipped",
                "reason": "no alpha_pct sample standard deviation",
            }

        return {
            "alpha": ALPHA,
            "power": POWER,
            "target_improvement_pp": TARGET_IMPROVEMENT_PP,
            "analysis_ns": list(ANALYSIS_NS),
            "observed": stats.to_dict(),
            "metrics": metrics,
            "tier3_n200_big_loser_mde_pp": _mde_pp(mde_200_bl),
            "tier3_n200_can_detect_5pp": 200 >= n_required_bl,
            "n_required_big_loser_5pp": n_required_bl,
            "influence_review_floor_justified": n_required_bl,
        }

    def paper_power_analysis(self, paper: PaperDenominators) -> dict[str, Any]:
        """MDEs the field note needs, on T2 units, denominators kept separate."""
        win_p0 = 0.5
        decision_n = paper.decision_linked_n
        realized_n = paper.realized_n
        ns_extra = (200, 500)

        win_rate: dict[str, Any] = {
            "test": "two_proportion",
            "design": "one_sample",
            "null_p": win_p0,
            "hypothesis": "win_rate vs 50%",
            "observed_decision_linked_win_rate": paper.decision_linked_win_rate,
            "observed_realized_win_rate": paper.realized_win_rate,
            "decision_linked": {
                **_rate_cell(win_p0, decision_n),
                "denominator": "decision_linked_unique_buys",
            },
            "realized": {
                **_rate_cell(win_p0, realized_n),
                "denominator": "realized_outcome_rows",
            },
            "by_n": _by_n_rates(win_p0, ns_extra),
            "n_required_for_5pp": proportion_n_for_mde(win_p0, TARGET_IMPROVEMENT),
        }

        expectancy: dict[str, Any]
        std = self.stats.expectancy_gbp_std
        if std is None:
            expectancy = {
                "test": "t_test",
                "design": "one_sample",
                "unit": "gbp",
                "status": "skipped",
                "reason": "no per-trade GBP PnL sample for expectancy variance",
            }
        else:
            expectancy = {
                "test": "t_test",
                "design": "one_sample",
                "unit": "gbp",
                "observed_mean_gbp": self.stats.expectancy_gbp_mean,
                "observed_std_gbp": std,
                "variance_source": self.stats.source,
                "hypothesis": "mean GBP expectancy vs 0",
                "decision_linked": {
                    **_mean_cell(std, decision_n, unit="gbp"),
                    "denominator": "decision_linked_unique_buys",
                },
                "realized": {
                    **_mean_cell(std, realized_n, unit="gbp"),
                    "denominator": "realized_outcome_rows",
                },
                "by_n": {str(n): _mean_cell(std, n, unit="gbp") for n in ns_extra},
            }

        return {
            "paper_denominators": paper.to_dict(),
            "win_rate_vs_50": win_rate,
            "expectancy": expectancy,
        }

    def report(
        self,
        *,
        paper: PaperDenominators | None = None,
        generated_at: str | None = None,
    ) -> dict[str, Any]:
        paper = paper or default_paper_denominators()
        gate = self.gate_power_analysis()
        payload = {
            "schema_version": POWER_CALIBRATION_SCHEMA,
            "generated_at": generated_at or datetime.now(timezone.utc).isoformat(),
            "method": {
                "alpha": ALPHA,
                "power": POWER,
                "z_alpha_2": Z_ALPHA_2,
                "z_power": Z_POWER,
                "rate_test": "one_sample_two_proportion_z_wald",
                "rate_formula": "mde = (z_{α/2} + z_{1-β}) * sqrt(p(1-p)/n)",
                "mean_test": "one_sample_t_normal_approx",
                "mean_formula": "mde = (z_{α/2} + z_{1-β}) * s / sqrt(n)",
                "target_improvement_pp": TARGET_IMPROVEMENT_PP,
                "two_sample_note": (
                    "two_sample_mde = one_sample_mde * sqrt(2); that is the "
                    "equal-n two-arm design. Gate calibration uses one-sample "
                    "because tier n is the system's closed-trade count, not n per arm."
                ),
            },
            "gate_metrics": gate,
            "paper_t2": self.paper_power_analysis(paper),
            "summary": _build_summary(gate, paper, self.stats),
        }
        return payload


def _build_summary(
    gate: Mapping[str, Any],
    paper: PaperDenominators,
    stats: ObservedStats,
) -> str:
    mde_pp = gate.get("tier3_n200_big_loser_mde_pp")
    n_req = gate.get("n_required_big_loser_5pp")
    can = gate.get("tier3_n200_can_detect_5pp")
    p_bl = stats.big_loser_rate
    win_dl = proportion_mde(0.5, paper.decision_linked_n)
    win_rz = proportion_mde(0.5, paper.realized_n)
    parts = [
        (
            f"big_loser_rate p={p_bl:.2f}: MDE at n=200 is {mde_pp}pp "
            f"({'can' if can else 'cannot'} detect a 5pp improvement at "
            f"α={ALPHA:.2f} / power={POWER:.2f})."
        ),
        f"Powered influence-review floor for 5pp is n={n_req}.",
        (
            f"Paper T2 win-rate-vs-50% MDE is {_mde_pp(win_dl)}pp at "
            f"n={paper.decision_linked_n} decision-linked and {_mde_pp(win_rz)}pp "
            f"at n={paper.realized_n} realized (as-of {paper.as_of})."
        ),
    ]
    if stats.expectancy_gbp_std is not None:
        exp_dl = mean_mde(stats.expectancy_gbp_std, paper.decision_linked_n)
        exp_rz = mean_mde(stats.expectancy_gbp_std, paper.realized_n)
        parts.append(
            f"Expectancy MDE is £{exp_dl:.2f} at n={paper.decision_linked_n} "
            f"decision-linked and £{exp_rz:.2f} at n={paper.realized_n} realized."
        )
    return " ".join(parts)


def outcomes_from_dataframe(df: Any, *, source: str = "merged.parquet") -> list[dict[str, Any]]:
    """Collapse a learning frame to realized rows without importing the evaluator.

    Unique-buy collapse: prefer ``trade_outcome_id``, else ticker+buy/sell
    timestamps. This is a local copy of the gate-count rule so power
    calibration does not import ``counterfactual.py``.
    """
    if df is None or getattr(df, "empty", True):
        return []

    realized = df
    if "actually_traded" in df.columns:
        traded = df["actually_traded"].fillna(False).astype(bool)
        if traded.any():
            realized = df.loc[traded]
    elif "trade_pnl_gbp" in df.columns:
        has_pnl = df["trade_pnl_gbp"].notna()
        if has_pnl.any():
            realized = df.loc[has_pnl]

    if "trade_outcome_id" in realized.columns and realized["trade_outcome_id"].notna().any():
        realized = realized.drop_duplicates(subset=["trade_outcome_id"], keep="first")
    elif all(col in realized.columns for col in ("ticker", "trade_buy_timestamp", "trade_sell_timestamp")):
        keys = realized[["ticker", "trade_buy_timestamp", "trade_sell_timestamp"]]
        if keys.notna().all(axis=1).any():
            realized = realized.loc[keys.notna().all(axis=1)].drop_duplicates(
                subset=["ticker", "trade_buy_timestamp", "trade_sell_timestamp"],
                keep="first",
            )

    columns = [
        col
        for col in ("label_3class", "alpha_pct", "trade_pnl_gbp", "realized_pnl_pct")
        if col in realized.columns
    ]
    if not columns:
        return []
    records: list[dict[str, Any]] = realized[columns].to_dict(orient="records")
    for record in records:
        record["_source"] = source
    return records
