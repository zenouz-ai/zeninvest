"""Rankable member-day coverage. This module computes no performance figure."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd

from src.backtesting.identity import IdentityMap
from src.backtesting.panel import SymbolSeries, feature_row_at, symbol_from_frame
from src.backtesting.universe import PRICE_GAP_DAYS, MembershipBook, weekday_dates
from src.agents.ranking.features import MOM_12_LOOKBACK

# The three scenario windows. They stay inside every candidate start.
SCENARIO_WINDOWS: dict[str, tuple[date, date]] = {
    "bull": (date(2023, 1, 1), date(2023, 12, 31)),
    "bear": (date(2022, 1, 1), date(2022, 12, 31)),
    "sideways": (date(2022, 6, 1), date(2023, 6, 30)),
}

# D4: do the cached bars continue after this date? Same date for all three.
FAILURE_CHECK_AFTER = date(2023, 3, 10)
FAILURE_TICKERS = ("SBNY", "SIVB", "FRC")

SPIN_OFF_TRADING_DAYS = MOM_12_LOOKBACK


def trading_days_before(origin: date, day: date) -> int:
    """Weekdays strictly after ``origin`` and on or before ``day``."""
    if day <= origin:
        return 0
    return len(weekday_dates(origin + timedelta(days=1), day))


def assemble_bar_frames(
    bars_by_code: dict[str, pd.DataFrame],
    identity: IdentityMap,
) -> dict[str, pd.DataFrame]:
    """Membership-ticker frames built only from confirmed EODHD codes.

    A frame is clipped to each row's valid dates. An unconfirmed code is not
    copied in, so a wrong or unconfirmed series cannot later count as covered.
    """
    tickers = {row.ticker for row in identity.rows}
    assembled: dict[str, pd.DataFrame] = {}
    for ticker in sorted(tickers):
        pieces: list[pd.DataFrame] = []
        for row in identity.history_chain(ticker):
            if not row.confirmed:
                continue
            raw = bars_by_code.get(row.eodhd_code)
            if raw is None or raw.empty:
                continue
            frame = raw.copy()
            frame["date"] = pd.to_datetime(frame["date"]).dt.tz_localize(None)
            start = pd.Timestamp(row.valid_from)
            frame = frame[frame["date"] >= start]
            if row.valid_to is not None:
                frame = frame[frame["date"] < pd.Timestamp(row.valid_to)]
            if not frame.empty:
                pieces.append(frame)
        if not pieces:
            continue
        combined = pd.concat(pieces, ignore_index=True)
        combined = combined.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
        assembled[ticker] = combined
    return assembled


def _window_dates(decision_dates: list[date], start: date, end: date) -> list[date]:
    return [day for day in decision_dates if start <= day <= end]


def _gbp_per_unit(
    series: SymbolSeries | None,
    day: date,
    fx: dict[date, dict[str, float]] | None,
) -> float | None:
    if series is None:
        return None
    if series.currency == "GBP":
        return 1.0
    from src.backtesting.engine import _rate

    return _rate(series.currency, day, fx or {})


def _classify_day(
    ticker: str,
    day: date,
    series: SymbolSeries | None,
    identity: IdentityMap | None,
    fx: dict[date, dict[str, float]] | None,
    industry_on: Any | None = None,
) -> tuple[str, str]:
    """Return ``(covered|unranked, reason)``."""
    if identity is None:
        return "unranked", "mapping_missing"
    row = identity.mapping_on(ticker, day)
    if row is None:
        return "unranked", "mapping_missing"
    if not row.confirmed:
        return "unranked", "mapping_unconfirmed"
    if industry_on is not None and not industry_on(ticker, day):
        return "unranked", "missing_industry"
    if series is None:
        return "unranked", "no_bar"
    index = series.row_on(day, gap_days=PRICE_GAP_DAYS)
    if index is None:
        return "unranked", "no_bar"
    gbp_per_unit = _gbp_per_unit(series, day, fx)
    feature = feature_row_at(series, index, gbp_per_unit=gbp_per_unit)
    if feature.excluded_reason == "insufficient_history":
        # The first cached bar is not the issuer's first trading day. Only an
        # explicit first_trade date can use the spin-off exception. A short
        # cache of an established name stays unranked.
        listed = row.first_trade
        if listed is not None and trading_days_before(listed, day) < SPIN_OFF_TRADING_DAYS:
            return "covered", "spin_off"
        return "unranked", "insufficient_history"
    if feature.excluded_reason:
        return "unranked", feature.excluded_reason
    return "covered", "rankable"


def _summarise(
    book: MembershipBook,
    days: list[date],
    symbols: dict[str, SymbolSeries],
    identity: IdentityMap | None,
    fx: dict[date, dict[str, float]] | None,
    industry_on: Any | None = None,
) -> dict[str, Any]:
    member_days = 0
    covered_days = 0
    missing: dict[str, dict[str, Any]] = {}
    spin: dict[str, int] = {}
    for day in days:
        for ticker in sorted(book.members_on(day, indexes={"SP500"})):
            member_days += 1
            status, reason = _classify_day(ticker, day, symbols.get(ticker), identity, fx, industry_on)
            if status == "covered":
                covered_days += 1
                if reason == "spin_off":
                    spin[ticker] = spin.get(ticker, 0) + 1
                continue
            bucket = missing.setdefault(
                ticker,
                {
                    "ticker": ticker,
                    "name": identity.display_name(ticker, day) if identity is not None else ticker,
                    "days": 0,
                    "reasons": {},
                },
            )
            bucket["days"] += 1
            bucket["reasons"][reason] = int(bucket["reasons"].get(reason, 0)) + 1
    ratio = (covered_days / member_days) if member_days else None
    unranked = tuple(sorted(missing.values(), key=lambda item: (-int(item["days"]), item["ticker"])))
    spin_offs = tuple(
        sorted(
            (
                {
                    "ticker": ticker,
                    "name": identity.display_name(ticker, days[0]) if identity is not None and days else ticker,
                    "days": count,
                }
                for ticker, count in spin.items()
            ),
            key=lambda item: item["ticker"],
        )
    )
    return {
        "member_days": member_days,
        "rankable_member_days": covered_days,
        "coverage_ratio": ratio,
        "unranked": list(unranked),
        "spin_offs": list(spin_offs),
    }


def failure_bar_status(series: SymbolSeries | None, cutoff: date = FAILURE_CHECK_AFTER) -> dict[str, Any]:
    """Whether cached bars continue after ``cutoff``. No prices are reported."""
    if series is None or not series.dates:
        return {"check_after": cutoff.isoformat(), "bars": "no_bars", "last_bar": None, "first_bar_after": None}
    after = [day for day in series.dates if day > cutoff]
    return {
        "check_after": cutoff.isoformat(),
        "bars": "continues" if after else "stops",
        "last_bar": series.dates[-1].isoformat(),
        "first_bar_after": after[0].isoformat() if after else None,
    }


def build_coverage_report(
    *,
    membership: MembershipBook,
    symbols: dict[str, SymbolSeries],
    identity: IdentityMap | None,
    start: date,
    end: date,
    fx: dict[date, dict[str, float]] | None = None,
    industry_on: Any | None = None,
) -> dict[str, Any]:
    """Overall, scenario-window, and yearly-fold rankable coverage.

    A member-day whose mapping is missing or ``to_confirm`` is unpriced and
    named. The report has no return, CAGR, or drawdown field.
    """
    from src.backtesting.walk_forward import make_yearly_splits

    decision_dates = weekday_dates(start, end)
    overall = _summarise(membership, decision_dates, symbols, identity, fx, industry_on)
    windows: dict[str, Any] = {}
    for name, (window_start, window_end) in SCENARIO_WINDOWS.items():
        days = _window_dates(decision_dates, window_start, window_end)
        windows[name] = _summarise(membership, days, symbols, identity, fx, industry_on)
        windows[name]["start"] = window_start.isoformat()
        windows[name]["end"] = window_end.isoformat()
    folds: list[dict[str, Any]] = []
    for split in make_yearly_splits(start.isoformat(), end.isoformat()):
        fold_start = date.fromisoformat(split.test_start)
        fold_end = date.fromisoformat(split.test_end)
        days = _window_dates(decision_dates, fold_start, fold_end)
        summary = _summarise(membership, days, symbols, identity, fx, industry_on)
        summary["year"] = fold_start.year
        summary["start"] = split.test_start
        summary["end"] = split.test_end
        folds.append(summary)
    failures = {
        ticker: failure_bar_status(symbols.get(ticker))
        for ticker in FAILURE_TICKERS
    }
    return {
        "index": "SP500",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "overall": overall,
        "windows": windows,
        "folds": folds,
        "failures": failures,
    }


def symbols_from_frames(
    frames: dict[str, pd.DataFrame],
    *,
    sma_days: int,
) -> dict[str, SymbolSeries]:
    """Build feature series. Currency is USD; coverage converts with ``fx``."""
    from src.backtesting.io import prepare_ohlcv

    symbols: dict[str, SymbolSeries] = {}
    for ticker, frame in frames.items():
        prepared, currency = prepare_ohlcv(frame, "USD")
        symbols[ticker] = symbol_from_frame(ticker, prepared, currency=currency, industry=None, sma_days=sma_days)
    return symbols


def coverage_ratios(report: dict[str, Any]) -> tuple[dict[str, float | None], dict[str, float | None]]:
    """Window and fold ratios for the decision gate.

    A window or fold with no member-days stays in the map with a null ratio.
    Dropping it would let the gate pass on the windows that remain.
    """
    windows = {
        name: _ratio(block)
        for name, block in report["windows"].items()
    }
    folds = {str(block["year"]): _ratio(block) for block in report["folds"]}
    return windows, folds


def _ratio(block: dict[str, Any]) -> float | None:
    if not block["member_days"] or block["coverage_ratio"] is None:
        return None
    return float(block["coverage_ratio"])
