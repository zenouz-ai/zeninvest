"""Point-in-time index membership and the coverage gate."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

# A local holiday is not a missing series. Longer gaps are unpriced.
PRICE_GAP_DAYS = 5
_SUFFIX = re.compile(r"-\d{6}$")


@dataclass(frozen=True)
class MembershipSpan:
    index: str
    ticker: str
    joined: date
    left: date | None = None


@dataclass(frozen=True)
class CoverageReport:
    member_days: int
    priced_member_days: int
    coverage_ratio: float
    unpriced: tuple[tuple[str, int], ...]

    @property
    def passed(self) -> bool:
        from src.backtesting.decision import COVERAGE_MIN_RATIO

        return self.member_days > 0 and self.coverage_ratio >= COVERAGE_MIN_RATIO


class MembershipBook:
    """Dated constituent spans. A name is a member on ``day`` when joined <= day < left."""

    def __init__(self, spans: list[MembershipSpan]) -> None:
        self.spans = list(spans)

    @property
    def indexes(self) -> set[str]:
        return {span.index for span in self.spans}

    def members_on(self, day: date, *, indexes: set[str] | None = None) -> set[str]:
        chosen: set[str] = set()
        for span in self.spans:
            if indexes is not None and span.index not in indexes:
                continue
            if span.joined <= day and (span.left is None or day < span.left):
                chosen.add(span.ticker)
        return chosen


def strip_removal_suffix(ticker: str) -> str:
    """Drop the ``-YYYYMM`` marker some S&P history files append to removed names."""
    return _SUFFIX.sub("", ticker.strip())


def intervals_from_snapshots(
    snapshots: list[tuple[date, set[str]]],
    *,
    index: str,
) -> list[MembershipSpan]:
    """Change-rows to joined/left spans. ``left`` is the first day the name is out."""
    ordered = sorted(snapshots, key=lambda item: item[0])
    open_join: dict[str, date] = {}
    spans: list[MembershipSpan] = []
    previous: set[str] | None = None
    for day, members in ordered:
        cleaned = {strip_removal_suffix(ticker) for ticker in members if ticker.strip()}
        if previous is None:
            for ticker in sorted(cleaned):
                open_join[ticker] = day
            previous = cleaned
            continue
        for ticker in sorted(cleaned - previous):
            open_join[ticker] = day
        for ticker in sorted(previous - cleaned):
            joined = open_join.pop(ticker, None)
            if joined is not None:
                spans.append(MembershipSpan(index=index, ticker=ticker, joined=joined, left=day))
        previous = cleaned
    for ticker, joined in sorted(open_join.items()):
        spans.append(MembershipSpan(index=index, ticker=ticker, joined=joined, left=None))
    return spans


def weekday_dates(start: date, end: date) -> list[date]:
    days: list[date] = []
    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def cover_member_days(
    book: MembershipBook,
    decision_dates: list[date],
    priced_on: dict[date, set[str]],
    *,
    indexes: set[str] | None = None,
) -> CoverageReport:
    """Count listed versus priced members. Every unpriced name is named."""
    member_days = 0
    priced_days = 0
    missing: Counter[str] = Counter()
    for day in decision_dates:
        members = book.members_on(day, indexes=indexes)
        have = priced_on.get(day, set())
        for ticker in members:
            member_days += 1
            if ticker in have:
                priced_days += 1
            else:
                missing[ticker] += 1
    ratio = (priced_days / member_days) if member_days else 0.0
    unpriced = tuple(sorted(missing.items(), key=lambda item: (-item[1], item[0])))
    return CoverageReport(
        member_days=member_days,
        priced_member_days=priced_days,
        coverage_ratio=ratio,
        unpriced=unpriced,
    )


def is_rebalance_date(day: date, decision_dates: list[date], cadence: str) -> bool:
    """True on the last decision date of the month, or of the quarter."""
    if day not in set(decision_dates):
        return False
    if cadence == "quarterly" and day.month not in {3, 6, 9, 12}:
        return False
    later = [
        other
        for other in decision_dates
        if other.year == day.year and other.month == day.month and other > day
    ]
    return not later
