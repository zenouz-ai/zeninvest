"""Per-trade benchmark-relative alpha for closed trade outcomes (US-11.1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from src.agents.reporting.realized_trades import realized_trade_outcomes_query
from src.data.models import MarketDataCache, TradeOutcome
from src.utils.config import Settings, get_settings
from src.utils.datetime_utils import ensure_utc_datetime
from src.utils.logger import get_logger

logger = get_logger("learning.evaluation.alpha_calculator")

_BENCHMARK_CACHE_TYPE = "benchmark_window_return"


def benchmark_return_pct(
    benchmark_ticker: str,
    start: datetime,
    end: datetime,
    *,
    session: Session | None = None,
) -> float | None:
    """Total benchmark return (percent) between start and end inclusive."""
    start_utc = ensure_utc_datetime(start)
    end_utc = ensure_utc_datetime(end)
    if start_utc is None or end_utc is None:
        return None
    if end_utc <= start_utc:
        return 0.0

    cache_key_start = start_utc.strftime("%Y-%m-%d")
    cache_key_end = end_utc.strftime("%Y-%m-%d")
    if session is not None:
        cached = _read_benchmark_cache(session, benchmark_ticker, cache_key_start, cache_key_end)
        if cached is not None:
            return cached

    try:
        import yfinance as yf

        # Pad by one calendar day so yfinance returns both boundary closes.
        hist = yf.Ticker(benchmark_ticker).history(
            start=(start_utc - timedelta(days=1)).strftime("%Y-%m-%d"),
            end=(end_utc + timedelta(days=1)).strftime("%Y-%m-%d"),
            auto_adjust=True,
        )
    except Exception as exc:
        logger.debug("Benchmark fetch failed for %s: %s", benchmark_ticker, exc)
        return None

    if hist is None or hist.empty or "Close" not in hist.columns:
        return None

    closes = hist["Close"].dropna()
    if closes.empty:
        return None

    start_close = _nearest_close(closes, start_utc)
    end_close = _nearest_close(closes, end_utc)
    if start_close is None or end_close is None or start_close == 0:
        return None

    ret_pct = (end_close / start_close - 1.0) * 100.0
    if session is not None:
        _write_benchmark_cache(session, benchmark_ticker, cache_key_start, cache_key_end, ret_pct)
    return round(ret_pct, 4)


def compute_trade_alpha(
    outcome: TradeOutcome,
    *,
    benchmark_ticker: str,
    session: Session | None = None,
) -> tuple[float | None, float | None]:
    """Return (alpha_pct, benchmark_return_pct) for one closed trade."""
    buy_ts = ensure_utc_datetime(outcome.buy_timestamp)
    sell_ts = ensure_utc_datetime(outcome.sell_timestamp)
    if buy_ts is None or sell_ts is None:
        return None, None

    bench_ret = benchmark_return_pct(benchmark_ticker, buy_ts, sell_ts, session=session)
    if bench_ret is None:
        return None, None

    trade_pnl_pct = float(outcome.pnl_pct or 0.0)
    alpha = round(trade_pnl_pct - bench_ret, 4)
    return alpha, bench_ret


def populate_outcome_alpha(
    outcome: TradeOutcome,
    *,
    settings: Settings | None = None,
    session: Session | None = None,
    commit: bool = False,
) -> bool:
    """Compute and persist alpha fields on a TradeOutcome row."""
    settings = settings or get_settings()
    if not settings.learning_compute_alpha_enabled:
        return False
    if outcome.alpha_pct is not None and outcome.benchmark_return_pct is not None:
        return False

    alpha, bench = compute_trade_alpha(
        outcome,
        benchmark_ticker=settings.benchmark_ticker,
        session=session,
    )
    if alpha is None or bench is None:
        return False

    outcome.alpha_pct = alpha
    outcome.benchmark_return_pct = bench
    if commit and session is not None:
        session.commit()
    return True


def backfill_trade_outcome_alpha(
    session: Session,
    *,
    settings: Settings | None = None,
    dry_run: bool = False,
    limit: int | None = None,
) -> dict[str, Any]:
    """Backfill alpha_pct for closed trades missing benchmark-relative alpha."""
    settings = settings or get_settings()
    if not settings.learning_compute_alpha_enabled:
        return {"updated": 0, "skipped": 0, "errors": 0, "dry_run": dry_run}

    query = (
        realized_trade_outcomes_query(session)
        .filter(
            (TradeOutcome.alpha_pct.is_(None)) | (TradeOutcome.benchmark_return_pct.is_(None))
        )
        .order_by(TradeOutcome.sell_timestamp.asc())
    )
    if limit is not None:
        query = query.limit(limit)

    updated = 0
    skipped = 0
    errors = 0
    for outcome in query.all():
        try:
            if populate_outcome_alpha(outcome, settings=settings, session=session, commit=False):
                updated += 1
            else:
                skipped += 1
        except Exception as exc:
            logger.warning("Alpha backfill failed for outcome %s: %s", outcome.id, exc)
            errors += 1

    if not dry_run and updated:
        session.commit()
    elif dry_run:
        session.rollback()
    else:
        session.commit()

    return {"updated": updated, "skipped": skipped, "errors": errors, "dry_run": dry_run}


def _nearest_close(closes: pd.Series, target: datetime) -> float | None:
    if closes.empty:
        return None
    target_utc = ensure_utc_datetime(target)
    if target_utc is None:
        return None
    target_ts = pd.Timestamp(target_utc).tz_convert("UTC").tz_localize(None)
    normalized = closes.copy()
    index = normalized.index
    if getattr(index, "tz", None) is not None:
        normalized.index = index.tz_convert("UTC").tz_localize(None)
    eligible = normalized[normalized.index <= target_ts]
    if eligible.empty:
        eligible = normalized.head(1)
    return float(eligible.iloc[-1])


def _read_benchmark_cache(
    session: Session,
    ticker: str,
    start_key: str,
    end_key: str,
) -> float | None:
    import json

    cache_id = f"{start_key}:{end_key}"
    row = (
        session.query(MarketDataCache)
        .filter(
            MarketDataCache.ticker == ticker,
            MarketDataCache.data_type == _BENCHMARK_CACHE_TYPE,
            MarketDataCache.data_json.contains(cache_id),
        )
        .order_by(MarketDataCache.timestamp.desc())
        .first()
    )
    if not row:
        return None
    try:
        payload = json.loads(row.data_json)
        if payload.get("window") != cache_id:
            return None
        val = payload.get("return_pct")
        return float(val) if val is not None else None
    except (json.JSONDecodeError, TypeError, ValueError):
        return None


def _write_benchmark_cache(
    session: Session,
    ticker: str,
    start_key: str,
    end_key: str,
    return_pct: float,
) -> None:
    import json

    cache_id = f"{start_key}:{end_key}"
    session.add(
        MarketDataCache(
            ticker=ticker,
            data_type=_BENCHMARK_CACHE_TYPE,
            timestamp=datetime.now(timezone.utc),
            data_json=json.dumps({"window": cache_id, "return_pct": return_pct}),
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        )
    )
