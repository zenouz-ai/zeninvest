"""Read point-in-time membership and FX from SQLite. No network."""

from __future__ import annotations

from datetime import date
from typing import Any

from src.backtesting.universe import MembershipBook, MembershipSpan, weekday_dates


def load_sp500_membership(session: Any) -> MembershipBook:
    """``index_membership`` rows for SP500. Other indexes are ignored."""
    from src.data.models import IndexMembership

    rows = session.query(IndexMembership).filter(IndexMembership.index_name == "SP500").all()
    spans = [
        MembershipSpan(index="SP500", ticker=str(row.ticker), joined=row.joined, left=row.left)
        for row in rows
    ]
    return MembershipBook(spans)


def members_in_window(membership: MembershipBook, *, start: date, end: date) -> set[str]:
    """Tickers that are members on some weekday in ``[start, end]``."""
    needed: set[str] = set()
    for day in weekday_dates(start, end):
        needed.update(membership.members_on(day, indexes={"SP500"}))
    return needed


def missing_member_industries(
    membership: MembershipBook,
    industries: dict[str, str],
    *,
    start: date,
    end: date,
) -> list[str]:
    """In-window members with no confirmed label.

    ``start`` is the warm-up origin. A span that ended before that date is out
    of scope. The label map is the confirmed SIC file, not ``instruments``.
    """
    needed = members_in_window(membership, start=start, end=end)
    return sorted(ticker for ticker in needed if not industries.get(ticker))


def load_fx_table(session: Any) -> dict[date, dict[str, float]]:
    """Daily GBP-per-unit rates. ``pair`` is the foreign currency, such as USD."""
    from src.data.models import FxRate

    fx: dict[date, dict[str, float]] = {}
    for row in session.query(FxRate).all():
        fx.setdefault(row.rate_date, {})[str(row.pair)] = float(row.rate)
    return fx


def require_point_in_time(
    membership: MembershipBook | None,
    fx: dict[date, dict[str, float]] | None,
    *,
    benchmark_present: bool,
    coverage_only: bool,
) -> None:
    """A point-in-time config fails closed. It never treats priced names as members."""
    has_sp500 = membership is not None and any(span.index == "SP500" for span in membership.spans)
    if not has_sp500:
        raise SystemExit(
            "Point-in-time config requires index_membership rows for SP500. "
            "Refusing to treat priced names as members."
        )
    if coverage_only:
        return
    if not fx:
        raise SystemExit("Point-in-time run requires fx_rates. Refusing to price USD names at par.")
    if not benchmark_present:
        raise SystemExit(
            "Point-in-time run requires a ^SP500TR close cache. Refusing to substitute SPY."
        )
