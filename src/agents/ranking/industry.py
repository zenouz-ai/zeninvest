"""Industry relative strength and breadth from the same feature rows."""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from src.agents.ranking.features import FeatureRow


@dataclass(frozen=True)
class IndustryScore:
    industry: str
    relative_strength: float
    breadth_pct: float
    members: tuple[str, ...]


def industry_scores(rows: list[FeatureRow]) -> list[IndustryScore]:
    """Median 3-month return of each industry versus the universe median.

    Breadth is the percent of members with a positive 3-month return.
    Names without a 3-month return are omitted from both the industry and the
    universe median; they are not filled with zero.
    """
    usable = [row for row in rows if row.ret_3m is not None and row.industry]
    if not usable:
        return []
    universe_median = statistics.median([row.ret_3m for row in usable if row.ret_3m is not None])
    by_industry: dict[str, list[FeatureRow]] = {}
    for row in usable:
        by_industry.setdefault(str(row.industry), []).append(row)

    scores: list[IndustryScore] = []
    for industry, members in sorted(by_industry.items()):
        returns = [member.ret_3m for member in members if member.ret_3m is not None]
        breadth = 100.0 * sum(1 for value in returns if value > 0) / len(returns)
        scores.append(
            IndustryScore(
                industry=industry,
                relative_strength=statistics.median(returns) - universe_median,
                breadth_pct=breadth,
                members=tuple(sorted(member.ticker for member in members)),
            )
        )
    return scores


def attach_industry_rs(rows: list[FeatureRow], scores: list[IndustryScore]) -> None:
    by_name = {score.industry: score.relative_strength for score in scores}
    for row in rows:
        if row.industry and row.industry in by_name:
            row.industry_rs = by_name[row.industry]
