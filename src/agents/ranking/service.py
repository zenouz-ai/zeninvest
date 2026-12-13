"""Load cached bars, rank, and persist one trading day's universe ranking.

The rank step reads the cache only. It does not call a broker or place orders.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from zoneinfo import ZoneInfo

from src.agents.execution import instrument_denylist
from src.agents.ranking.features import Bar, InstrumentInput
from src.agents.ranking.rank import RankResult, rank_universe
from src.data.database import get_session, write_transaction
from src.data.models import (
    EarningsEvent,
    IndustryLeaderboard,
    Instrument,
    InstrumentFundamental,
    MarketDataCache,
    UniverseRanking,
)
from src.utils.config import Settings, get_settings
from src.utils.logger import get_logger
from src.utils.ticker_utils import t212_to_yf

logger = get_logger("ranking")

DAILY_BARS = "daily_bars"
FX_RATES = "fx_rates"
FX_TICKER = "FX"
_NY = ZoneInfo("America/New_York")


def cache_is_fresh(expires_at: datetime | None, now: datetime) -> bool:
    if expires_at is None:
        return True
    stamp = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=timezone.utc)
    return stamp > now


def refresh_fx_rates(fetch_rate: Any | None = None) -> dict[str, float]:
    """Refresh GBP-per-unit rates for currencies in the universe and cache them.

    The rank itself stays cache-only. The daily job and ``--rank-universe``
    call this first so a 24-hour ``fx_rates`` row does not lapse and drop
    every non-GBP name. A failed pair is left out; GBP and GBX need no rate.
    """
    settings = get_settings()
    loader = fetch_rate or _yahoo_gbp_per_unit
    session = get_session()
    try:
        currencies = sorted(
            {
                str(row[0]).strip().upper()
                for row in session.query(Instrument.currency).distinct()
                if row[0] and str(row[0]).strip()
            }
        )
    finally:
        session.close()
    rates: dict[str, float] = {}
    for code in currencies:
        if code in {"GBP", "GBX"}:
            continue
        try:
            rate = loader(code)
        except Exception:
            logger.warning("FX refresh failed for %s", code, exc_info=True)
            continue
        if rate is None:
            continue
        try:
            value = float(rate)
        except (TypeError, ValueError):
            continue
        if value > 0:
            rates[code] = value
    if not rates:
        logger.warning("FX refresh stored no rates")
        return {}
    # Keep the last stored pair when this fetch missed it, including after the
    # 24-hour row has expired. A weekend partial success must not drop USD.
    merged = {**_latest_fx_rates(), **rates}
    store_market_payload(
        FX_TICKER,
        FX_RATES,
        {"rates": merged},
        settings.cache_ttl_hours(FX_RATES),
    )
    return merged


def _yahoo_gbp_per_unit(code: str) -> float | None:
    """Last close of ``{code}GBP=X``: pounds per one unit of ``code``."""
    import yfinance as yf

    frame = yf.Ticker(f"{code}GBP=X").history(period="5d")
    if frame is None or getattr(frame, "empty", True) or "Close" not in frame:
        return None
    close = float(frame["Close"].iloc[-1])
    if close != close or close <= 0:
        return None
    return close


def _latest_fx_rates() -> dict[str, float]:
    """Newest stored pairs, including an expired row, for a partial refresh to keep."""
    return _stored_fx_rates(fresh_only=False)


def _stored_fx_rates(*, fresh_only: bool) -> dict[str, float]:
    session = get_session()
    try:
        fx_row = (
            session.query(MarketDataCache)
            .filter(
                MarketDataCache.ticker == FX_TICKER,
                MarketDataCache.data_type == FX_RATES,
            )
            .order_by(MarketDataCache.timestamp.desc())
            .first()
        )
        if fx_row is None:
            return {}
        if fresh_only and not cache_is_fresh(fx_row.expires_at, datetime.now(timezone.utc)):
            return {}
        return _rates_from_payload(json.loads(fx_row.data_json))
    finally:
        session.close()


def previous_session(day: date) -> date:
    """Weekday before ``day``. The 07:30 ranking runs before that day's close."""
    cursor = day - timedelta(days=1)
    while cursor.weekday() >= 5:
        cursor -= timedelta(days=1)
    return cursor


def series_covers_session(bars: list[Bar], as_of: date, min_bars: int = 260) -> bool:
    """True when the series is long enough and includes the previous session."""
    if len(bars) < min_bars:
        return False
    return max(bar.date for bar in bars) >= previous_session(as_of)


def merge_daily_bars(existing: list[Bar], fresh: list[Bar], keep: int = 400) -> list[Bar]:
    """Overlay ``fresh`` onto ``existing`` by date and keep the newest ``keep`` bars."""
    by_date = {bar.date: bar for bar in existing}
    for bar in fresh:
        by_date[bar.date] = bar
    ordered = [by_date[key] for key in sorted(by_date)]
    return ordered[-keep:]


def bars_from_ohlcv_frame(frame: Any) -> list[Bar]:
    if frame is None or getattr(frame, "empty", True):
        return []
    bars: list[Bar] = []
    for stamp, row in frame.iterrows():
        close = row.get("Close")
        volume = row.get("Volume")
        if close is None or close != close:
            continue
        raw_date = stamp.date() if hasattr(stamp, "date") else date.fromisoformat(str(stamp)[:10])
        bars.append(Bar(date=raw_date, close=float(close), volume=float(volume or 0.0)))
    return bars[-400:]


def _extend_period(bars: list[Bar], as_of: date) -> str:
    """One month only when that window still overlaps the cached tail.

    A longer hole is refilled from two years so the merge cannot treat the
    jump as a single daily return.
    """
    if len(bars) < 260:
        return "2y"
    gap_days = (previous_session(as_of) - max(bar.date for bar in bars)).days
    if gap_days > 25:
        return "2y"
    return "1mo"


def _bars_advanced(existing: list[Bar], fetched: list[Bar]) -> bool:
    """True when the fetch adds a newer close without leaving a hole."""
    if not fetched:
        return False
    previous = max((bar.date for bar in existing), default=None)
    if previous is None:
        return True
    newest = max(bar.date for bar in fetched)
    oldest = min(bar.date for bar in fetched)
    if newest <= previous:
        return False
    return oldest <= previous + timedelta(days=5)


def refresh_stale_daily_bars(
    *,
    fetch_ohlcv: Any | None = None,
    sleep_s: float = 0.25,
    limit: int = 0,
    as_of: date | None = None,
    include_missing: bool = True,
) -> dict[str, int]:
    """Bring ``daily_bars`` forward through the previous session.

    The 400-day TTL is retention, not a freshness guarantee. An existing long
    series is extended from a one-month window. A missing series is backfilled
    for two years. Does not place orders.
    """
    import time

    ranked_on = as_of or datetime.now(_NY).date()
    settings = get_settings()
    ttl = settings.cache_ttl_hours(DAILY_BARS)
    session = get_session()
    try:
        tickers = [
            row.ticker
            for row in session.query(Instrument).filter(Instrument.data_available.isnot(False)).all()
            if row.ticker
        ]
    finally:
        session.close()

    own_fetcher: Any | None = None
    loader = fetch_ohlcv
    if loader is None:
        from src.agents.market_data.data_fetcher import DataFetcher

        own_fetcher = DataFetcher()

        def loader(yf_ticker: str, period: str) -> list[Bar]:
            return bars_from_ohlcv_frame(own_fetcher.get_ohlcv(yf_ticker, period=period, interval="1d"))

    updated = 0
    skipped = 0
    failed = 0
    try:
        for ticker in tickers:
            bars, fresh = _cached_daily_bars(ticker)
            if fresh and series_covers_session(bars, ranked_on):
                skipped += 1
                continue
            if len(bars) < 260 and not include_missing:
                skipped += 1
                continue
            if limit and updated + failed >= limit:
                break
            period = _extend_period(bars, ranked_on)
            try:
                fetched = loader(t212_to_yf(ticker), period)
            except Exception:
                logger.warning("daily bar refresh failed for %s", ticker, exc_info=True)
                failed += 1
                time.sleep(sleep_s)
                continue
            merged = merge_daily_bars(bars, fetched or [])
            if len(merged) < 260 or not _bars_advanced(bars, fetched or []):
                failed += 1
            else:
                store_market_payload(
                    ticker,
                    DAILY_BARS,
                    {
                        "bars": [
                            {"date": bar.date.isoformat(), "close": bar.close, "volume": bar.volume}
                            for bar in merged
                        ]
                    },
                    ttl,
                )
                updated += 1
            time.sleep(sleep_s)
    finally:
        if own_fetcher is not None:
            own_fetcher.close()
    return {"updated": updated, "skipped": skipped, "failed": failed}


def _cached_daily_bars(ticker: str) -> tuple[list[Bar], bool]:
    session = get_session()
    try:
        row = (
            session.query(MarketDataCache)
            .filter(MarketDataCache.ticker == ticker, MarketDataCache.data_type == DAILY_BARS)
            .order_by(MarketDataCache.timestamp.desc())
            .first()
        )
        if row is None or not row.data_json:
            return [], False
        try:
            bars = parse_daily_bars(json.loads(row.data_json))
        except (TypeError, ValueError):
            return [], False
        return bars, cache_is_fresh(row.expires_at, datetime.now(timezone.utc))
    finally:
        session.close()


def _rates_from_payload(payload: Any) -> dict[str, float]:
    rates = payload.get("rates") if isinstance(payload, dict) else None
    if not isinstance(rates, dict):
        return {}
    parsed: dict[str, float] = {}
    for key, value in rates.items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number > 0:
            parsed[str(key).upper()] = number
    return parsed


def store_market_payload(ticker: str, data_type: str, payload: dict[str, Any], ttl_hours: int) -> None:
    """Append a cache row. Ranking reads the newest unexpired row of that type."""
    expires = datetime.now(timezone.utc) + timedelta(hours=ttl_hours)
    with write_transaction() as session:
        session.add(
            MarketDataCache(
                ticker=ticker,
                data_type=data_type,
                timestamp=datetime.now(timezone.utc),
                data_json=json.dumps(payload),
                expires_at=expires,
            )
        )


@dataclass(frozen=True)
class FundamentalView:
    roe: float | None
    op_margin: float | None
    debt_equity: float | None


def parse_daily_bars(payload: dict[str, Any]) -> list[Bar]:
    bars: list[Bar] = []
    for raw in payload.get("bars") or []:
        if not isinstance(raw, dict):
            continue
        try:
            bars.append(
                Bar(
                    date=date.fromisoformat(str(raw["date"])[:10]),
                    close=float(raw["close"]),
                    volume=float(raw.get("volume") or 0.0),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return bars


def select_fundamental(
    observations: list[tuple[date, float | None, float | None, float | None]],
    as_of: date,
) -> FundamentalView | None:
    """Latest observation with ``as_of_date <= as_of``. Later rows are ignored."""
    eligible = [obs for obs in observations if obs[0] <= as_of]
    if not eligible:
        return None
    chosen = max(eligible, key=lambda obs: obs[0])
    return FundamentalView(roe=chosen[1], op_margin=chosen[2], debt_equity=chosen[3])


class RankingService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def run_for_today(self) -> RankResult:
        return self.run_for_date(datetime.now(_NY).date())

    def run_for_date(self, as_of: date) -> RankResult:
        if not self.settings.ranking_enabled:
            logger.info("ranking.enabled is false; daily ranking skipped")
            return RankResult(as_of=as_of, names=(), industries=())
        self.snapshot_cached_observations(as_of)
        instruments, bars, fundamentals, fx_rates, denied = self._load(as_of)
        result = rank_universe(
            instruments,
            bars,
            as_of=as_of,
            fx_rates=fx_rates,
            denied=denied,
            liquidity_floor_gbp=self.settings.ranking_liquidity_floor_gbp,
            trend_filter_days=self.settings.ranking_trend_filter_days,
            weights=self.settings.ranking_weights,
            fundamentals={
                ticker: (view.roe, view.op_margin, view.debt_equity)
                for ticker, view in fundamentals.items()
            },
        )
        self.persist(result)
        logger.info(
            "Ranked %s: %d ranked, %d excluded",
            as_of.isoformat(),
            result.ranked_count,
            result.excluded_count,
        )
        return result

    def top_n(self, as_of: date, n: int | None = None) -> list[UniverseRanking]:
        limit = self.settings.ranking_top_n if n is None else n
        session = get_session()
        try:
            return (
                session.query(UniverseRanking)
                .filter(
                    UniverseRanking.as_of_date == as_of,
                    UniverseRanking.excluded_reason.is_(None),
                )
                .order_by(UniverseRanking.rank.asc())
                .limit(limit)
                .all()
            )
        finally:
            session.close()

    def shortlist_for(self, as_of: date) -> list[str]:
        """Top of the ranking. Held-name and veto filters arrive in US-14.4."""
        return [row.ticker for row in self.top_n(as_of, self.settings.ranking_top_n)]

    def leaderboard(self, as_of: date) -> list[IndustryLeaderboard]:
        session = get_session()
        try:
            return (
                session.query(IndustryLeaderboard)
                .filter(IndustryLeaderboard.as_of_date == as_of)
                .order_by(IndustryLeaderboard.relative_strength.desc())
                .all()
            )
        finally:
            session.close()

    def record_earnings(self, ticker: str, announcement_date: date, observed_at: datetime | None = None) -> None:
        seen = observed_at or datetime.now(timezone.utc)
        with write_transaction() as session:
            existing = (
                session.query(EarningsEvent)
                .filter(
                    EarningsEvent.ticker == ticker,
                    EarningsEvent.announcement_date == announcement_date,
                )
                .one_or_none()
            )
            if existing is None:
                session.add(
                    EarningsEvent(
                        ticker=ticker,
                        announcement_date=announcement_date,
                        observed_at=seen,
                    )
                )

    def record_fundamentals(
        self,
        ticker: str,
        as_of: date,
        *,
        roe: float | None,
        op_margin: float | None,
        debt_equity: float | None,
        source: str = "yfinance",
        retrieved_at: datetime | None = None,
    ) -> None:
        stamped = retrieved_at or datetime.now(timezone.utc)
        with write_transaction() as session:
            existing = (
                session.query(InstrumentFundamental)
                .filter(
                    InstrumentFundamental.ticker == ticker,
                    InstrumentFundamental.as_of_date == as_of,
                )
                .one_or_none()
            )
            if existing is None:
                session.add(
                    InstrumentFundamental(
                        ticker=ticker,
                        as_of_date=as_of,
                        roe=roe,
                        op_margin=op_margin,
                        debt_equity=debt_equity,
                        source=source,
                        retrieved_at=stamped,
                    )
                )
                return
            existing.roe = roe
            existing.op_margin = op_margin
            existing.debt_equity = debt_equity
            existing.source = source
            existing.retrieved_at = stamped

    def snapshot_cached_observations(self, as_of: date) -> int:
        """Copy the newest analysis cache into the dated fundamental and earnings tables.

        Ranking stays cache-only. Each name is stamped with the cache row's own
        date, so a later ranking cannot treat an old payload as observed today.
        """
        session = get_session()
        try:
            instruments = session.query(Instrument.ticker).all()
            newest_id = (
                select(func.max(MarketDataCache.id))
                .where(MarketDataCache.data_type.in_(("full_analysis", "lite_analysis")))
                .group_by(MarketDataCache.ticker)
            )
            cache_rows = (
                session.query(MarketDataCache)
                .filter(MarketDataCache.id.in_(newest_id))
                .all()
            )
        finally:
            session.close()
        latest: dict[str, tuple[date, dict[str, Any]]] = {}
        for cache in cache_rows:
            if cache.ticker in latest or not cache.data_json:
                continue
            stamp = cache.timestamp or datetime.now(timezone.utc)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            try:
                payload = json.loads(cache.data_json)
            except (TypeError, ValueError):
                continue
            if isinstance(payload, dict):
                latest[cache.ticker] = (stamp.astimezone(_NY).date(), payload)
        written = 0
        for (ticker,) in instruments:
            yf_ticker = t212_to_yf(ticker)
            found = latest.get(ticker) or latest.get(yf_ticker)
            if found is None:
                continue
            observed_on, payload = found
            if observed_on > as_of:
                continue
            self._record_payload(ticker, observed_on, payload)
            written += 1
        return written

    def _record_payload(self, ticker: str, as_of: date, payload: dict[str, Any]) -> None:
        fundamentals = payload.get("fundamentals") if isinstance(payload.get("fundamentals"), dict) else payload
        if isinstance(fundamentals, dict) and "error" not in fundamentals:
            roe = _optional_float(fundamentals.get("roe"))
            op_margin = _optional_float(
                fundamentals.get("operating_margin")
                if fundamentals.get("operating_margin") is not None
                else fundamentals.get("op_margin", fundamentals.get("profit_margin"))
            )
            debt_equity = _optional_float(fundamentals.get("debt_equity"))
            if roe is not None or op_margin is not None or debt_equity is not None:
                self.record_fundamentals(
                    ticker,
                    as_of,
                    roe=roe,
                    op_margin=op_margin,
                    debt_equity=debt_equity,
                    source=str(fundamentals.get("source") or "yfinance"),
                )
        earnings = payload.get("earnings") if isinstance(payload.get("earnings"), dict) else {}
        for key in ("next_earnings_date", "recent_earnings_date"):
            raw = earnings.get(key)
            if not raw:
                continue
            try:
                announcement = date.fromisoformat(str(raw)[:10])
            except ValueError:
                continue
            self.record_earnings(ticker, announcement)

    def persist(self, result: RankResult) -> None:
        as_of = result.as_of
        if not isinstance(as_of, date):
            raise TypeError("RankResult.as_of must be a date")
        with write_transaction() as session:
            session.query(UniverseRanking).filter(UniverseRanking.as_of_date == as_of).delete()
            session.query(IndustryLeaderboard).filter(IndustryLeaderboard.as_of_date == as_of).delete()
            for name in result.names:
                session.add(
                    UniverseRanking(
                        as_of_date=as_of,
                        ticker=name.ticker,
                        rank=name.rank,
                        composite=name.composite,
                        features_json=json.dumps(name.row.features_dict()),
                        excluded_reason=name.excluded_reason,
                    )
                )
            for score in result.industries:
                session.add(
                    IndustryLeaderboard(
                        as_of_date=as_of,
                        industry=score.industry,
                        relative_strength=score.relative_strength,
                        breadth_pct=score.breadth_pct,
                        members_json=json.dumps(list(score.members)),
                    )
                )

    def _load(
        self, as_of: date
    ) -> tuple[
        list[InstrumentInput],
        dict[str, list[Bar]],
        dict[str, FundamentalView],
        dict[str, float],
        set[str],
    ]:
        session = get_session()
        try:
            instrument_rows = (
                session.query(Instrument)
                .filter(Instrument.data_available.isnot(False))
                .all()
            )
            instruments = [
                InstrumentInput(
                    ticker=row.ticker,
                    industry=row.industry,
                    currency=row.currency,
                )
                for row in instrument_rows
            ]
            tickers = [item.ticker for item in instruments]
            bars: dict[str, list[Bar]] = {}
            if tickers:
                cache_rows = (
                    session.query(MarketDataCache)
                    .filter(
                        MarketDataCache.ticker.in_(tickers),
                        MarketDataCache.data_type == DAILY_BARS,
                    )
                    .order_by(MarketDataCache.timestamp.desc())
                    .all()
                )
                seen: set[str] = set()
                now = datetime.now(timezone.utc)
                for cache in cache_rows:
                    if cache.ticker in seen:
                        continue
                    if not cache_is_fresh(cache.expires_at, now):
                        continue
                    seen.add(cache.ticker)
                    bars[cache.ticker] = parse_daily_bars(json.loads(cache.data_json))
            fund_rows = session.query(InstrumentFundamental).all()
            grouped: dict[str, list[tuple[date, float | None, float | None, float | None]]] = {}
            for fund in fund_rows:
                grouped.setdefault(fund.ticker, []).append(
                    (fund.as_of_date, fund.roe, fund.op_margin, fund.debt_equity)
                )
            fundamentals = {
                ticker: view
                for ticker, observations in grouped.items()
                if (view := select_fundamental(observations, as_of)) is not None
            }
            fx_row = (
                session.query(MarketDataCache)
                .filter(
                    MarketDataCache.ticker == FX_TICKER,
                    MarketDataCache.data_type == FX_RATES,
                )
                .order_by(MarketDataCache.timestamp.desc())
                .first()
            )
            fx_rates: dict[str, float] = {}
            if fx_row is not None and cache_is_fresh(fx_row.expires_at, datetime.now(timezone.utc)):
                fx_rates = _rates_from_payload(json.loads(fx_row.data_json))
        finally:
            session.close()
        denied = {row.ticker for row in instrument_denylist.active_halts()}
        return instruments, bars, fundamentals, fx_rates, denied


def observe_refresh(
    ticker: str,
    payload: dict[str, Any] | None,
    as_of: date | None = None,
) -> None:
    """Write one dated fundamental row and any earnings dates from a live refresh.

    Failures are logged. A missing observation must not stop the analysis cycle.
    """
    if not ticker or not isinstance(payload, dict):
        return
    try:
        RankingService()._record_payload(ticker, as_of or datetime.now(_NY).date(), payload)
    except Exception:
        logger.warning("Failed to record ranking observations for %s", ticker, exc_info=True)


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number
