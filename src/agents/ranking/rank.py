"""Cross-sectional z-score rank. Hard filters run before the composite."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date

from src.agents.ranking.features import (
    Bar,
    FeatureRow,
    InstrumentInput,
    build_feature_row,
)
from src.agents.ranking.industry import IndustryScore, attach_industry_rs, industry_scores

# Quality is off in the frozen policy. These weights are the single live copy
# of the quality-off mix; config supplies the same numbers.
DEFAULT_WEIGHTS: dict[str, float] = {
    "mom_12_1": 0.375,
    "mom_6": 0.1875,
    "industry_rs": 0.25,
    "low_vol": 0.1875,
}


@dataclass(frozen=True)
class RankedName:
    ticker: str
    rank: int | None
    composite: float | None
    excluded_reason: str | None
    row: FeatureRow


@dataclass(frozen=True)
class RankResult:
    as_of: date
    names: tuple[RankedName, ...]
    industries: tuple[IndustryScore, ...]

    @property
    def ranked(self) -> tuple[RankedName, ...]:
        return tuple(name for name in self.names if name.rank is not None)

    @property
    def ranked_count(self) -> int:
        return len(self.ranked)

    @property
    def excluded_count(self) -> int:
        return sum(1 for name in self.names if name.excluded_reason)


def zscores(values: list[float]) -> list[float]:
    """Population z-scores. A zero-variance cross-section scores 0, not NaN."""
    if not values:
        return []
    mean = statistics.fmean(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    std = variance ** 0.5
    if std == 0:
        return [0.0 for _ in values]
    return [(value - mean) / std for value in values]


def _exclude_remaining(
    row: FeatureRow,
    *,
    denied: set[str],
    liquidity_floor_gbp: float,
) -> None:
    if row.excluded_reason:
        return
    if not row.industry:
        row.excluded_reason = "missing_industry"
        return
    if row.ticker in denied:
        row.excluded_reason = "denylisted"
        return
    if row.liquidity_gbp is None or row.liquidity_gbp < liquidity_floor_gbp:
        row.excluded_reason = "below_liquidity"
        return
    if row.trend is not True:
        row.excluded_reason = "below_trend"


def _score(eligible: list[FeatureRow], weights: dict[str, float]) -> dict[str, float]:
    if not eligible:
        return {}
    factors: dict[str, list[float]] = {
        "mom_12_1": [float(row.mom_12_1 or 0.0) for row in eligible],
        "mom_6": [float(row.mom_6 or 0.0) for row in eligible],
        "industry_rs": [float(row.industry_rs or 0.0) for row in eligible],
        "low_vol": [-float(row.vol_60 or 0.0) for row in eligible],
    }
    scored = {key: zscores(values) for key, values in factors.items()}
    composites: dict[str, float] = {}
    for index, row in enumerate(eligible):
        total = 0.0
        for key, weight in weights.items():
            if key not in scored or weight == 0:
                continue
            total += weight * scored[key][index]
        composites[row.ticker] = total
    return composites


def attach_quality(rows: list[FeatureRow]) -> None:
    """Cross-sectional quality among names that have all three inputs.

    Names missing any input stay ``quality_missing`` with ``quality is None``.
    The frozen weights do not use this value.
    """
    complete = [
        row
        for row in rows
        if row.roe is not None and row.op_margin is not None and row.debt_equity is not None
    ]
    if not complete:
        return
    z_roe = zscores([float(row.roe) for row in complete])
    z_margin = zscores([float(row.op_margin) for row in complete])
    z_debt = zscores([float(row.debt_equity) for row in complete])
    for index, row in enumerate(complete):
        row.quality = (z_roe[index] + z_margin[index] - z_debt[index]) / 3.0
        row.quality_missing = False


def score_feature_rows(
    rows: list[FeatureRow],
    *,
    as_of: date,
    weights: dict[str, float] | None = None,
    denied: set[str] | None = None,
    liquidity_floor_gbp: float = 500_000,
) -> RankResult:
    """Score rows that were already built from data on or before ``as_of``.

    The backtest calls this with precomputed price features. Quality is attached
    when the row carries fundamentals and ignored when the weights omit it.
    """
    halted = denied or set()
    used_weights = dict(DEFAULT_WEIGHTS if weights is None else weights)
    scores = industry_scores(rows)
    attach_industry_rs(rows, scores)
    attach_quality(rows)
    for row in rows:
        _exclude_remaining(row, denied=halted, liquidity_floor_gbp=liquidity_floor_gbp)
    eligible = [row for row in rows if row.excluded_reason is None]
    composites = _score(eligible, used_weights)
    ordered = sorted(eligible, key=lambda row: (-composites[row.ticker], row.ticker))
    rank_of = {row.ticker: index + 1 for index, row in enumerate(ordered)}
    names = tuple(
        RankedName(
            ticker=row.ticker,
            rank=rank_of.get(row.ticker),
            composite=composites.get(row.ticker),
            excluded_reason=row.excluded_reason,
            row=row,
        )
        for row in sorted(rows, key=lambda row: (rank_of.get(row.ticker) or 10**9, row.ticker))
    )
    return RankResult(as_of=as_of, names=names, industries=tuple(scores))


def rank_universe(
    instruments: list[InstrumentInput],
    bars_by_ticker: dict[str, list[Bar]],
    *,
    as_of: date,
    fx_rates: dict[str, float] | None = None,
    denied: set[str] | None = None,
    liquidity_floor_gbp: float = 500_000,
    trend_filter_days: int = 200,
    weights: dict[str, float] | None = None,
    fundamentals: dict[str, tuple[float | None, float | None, float | None]] | None = None,
    earnings_announcements: dict[str, date] | None = None,
) -> RankResult:
    """Rank the universe. Earnings dates are accepted and ignored as a filter.

    ``earnings_announcements`` is part of the signature so a later pre-registered
    filter has a place to land. Passing dates does not exclude a name.
    """
    del earnings_announcements  # recorded by the service; not a hard filter
    rates = fx_rates or {}
    rows = [
        build_feature_row(
            instrument,
            bars_by_ticker.get(instrument.ticker, []),
            as_of=as_of,
            fx_rates=rates,
            sma_days=trend_filter_days,
        )
        for instrument in instruments
    ]
    for row in rows:
        obs = (fundamentals or {}).get(row.ticker)
        if obs is not None:
            row.roe, row.op_margin, row.debt_equity = obs
    return score_feature_rows(
        rows,
        as_of=as_of,
        weights=weights,
        denied=denied,
        liquidity_floor_gbp=liquidity_floor_gbp,
    )
