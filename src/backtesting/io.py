"""Data loading for backtesting: daily bars and benchmark with integrity checks."""

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from src.agents.ranking.features import MIN_BARS
from src.utils.logger import get_logger

logger = get_logger("backtesting.io")

# The first rankable row is index MIN_BARS - 1, so that many sessions must
# already be loaded. Weekday counts are not sessions: a year has about ten
# exchange holidays. The pad keeps a complete cache rankable on day one.
# The protocol asks for at least 252 trading days. This is more than that.
HOLIDAY_PAD_WEEKDAYS = 20
WARMUP_TRADING_DAYS = (MIN_BARS - 1) + HOLIDAY_PAD_WEEKDAYS


def warmup_origin(start: datetime, trading_days: int = WARMUP_TRADING_DAYS) -> datetime:
    """The calendar instant ``trading_days`` weekdays before ``start``.

    Decision dates still begin at ``start``. The earlier bars are history only.
    """
    cursor = start.replace(tzinfo=None) if getattr(start, "tzinfo", None) else start
    remaining = max(0, int(trading_days))
    while remaining > 0:
        cursor -= timedelta(days=1)
        if cursor.weekday() < 5:
            remaining -= 1
    return cursor


def load_bars(
    tickers: list[str],
    start: datetime,
    end: datetime,
    *,
    data_dir: Path | None = None,
    warmup_trading_days: int = WARMUP_TRADING_DAYS,
) -> dict[str, pd.DataFrame]:
    """Load daily OHLCV from ``warmup_origin(start)`` through ``end``.

    ``start`` is the first decision date. Bars before it are the warm-up.
    Pass ``warmup_trading_days=0`` to keep the closed interval ``[start, end]``.

    Returns:
        Dict ticker -> DataFrame with columns: date, open, high, low, close, volume.
    """
    if data_dir is None:
        data_dir = Path(__file__).resolve().parent.parent.parent / "data" / "backtest"
    data_dir = Path(data_dir)
    origin = warmup_origin(start, warmup_trading_days)
    result: dict[str, pd.DataFrame] = {}
    for ticker in tickers:
        path = data_dir / f"{ticker.replace(' ', '_')}.csv"
        if path.exists():
            df = pd.read_csv(path)
            df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
            start_ts = pd.Timestamp(origin)
            end_ts = pd.Timestamp(end.replace(tzinfo=None) if getattr(end, "tzinfo", None) else end)
            df = df[(df["date"] >= start_ts) & (df["date"] <= end_ts)]
            df = df.sort_values("date").reset_index(drop=True)
            result[ticker] = df
        else:
            logger.warning(f"No bar data for {ticker} at {path}; skipping")
    return result


def load_benchmark(
    symbol: str,
    start: datetime,
    end: datetime,
    *,
    data_dir: Path | None = None,
) -> pd.Series | None:
    """Load benchmark (e.g. SPY) daily close for return comparison."""
    bars = load_bars([symbol], start, end, data_dir=data_dir)
    if symbol not in bars or bars[symbol].empty:
        return None
    return bars[symbol].set_index("date")["close"].sort_index()


def check_no_lookahead(
    df: pd.DataFrame,
    as_of_date: pd.Timestamp,
    observation_dates: list | None = None,
) -> bool:
    """True when every bar date and every observation date is on or before ``as_of``.

    ``observation_dates`` covers fundamentals and any other dated input. A row
    whose observation date is after the as-of date fails the check even if the
    prices themselves are clean.
    """
    as_of = pd.Timestamp(as_of_date)
    if observation_dates:
        for observed in observation_dates:
            if pd.Timestamp(observed) > as_of:
                return False
    if df is None or df.empty or "date" not in df.columns:
        return True
    return bool((pd.to_datetime(df["date"]) <= as_of).all())


def prepare_ohlcv(df: pd.DataFrame, currency: str) -> tuple[pd.DataFrame, str]:
    """Split-adjust OHLC and dividends, then convert GBX to GBP.

    Dividend adjustment is not applied. A later cash credit uses the dividend
    column, so adjusted closes and a credit are never combined. GBX prices and
    dividends are divided by 100; the returned currency is then GBP.
    """
    frame = df.copy()
    rename = {
        "Date": "date",
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Volume": "volume",
        "Dividends": "dividend",
        "Stock Splits": "stock_splits",
    }
    frame = frame.rename(columns={key: value for key, value in rename.items() if key in frame.columns})
    if "dividend" not in frame.columns:
        frame["dividend"] = 0.0
    if "stock_splits" not in frame.columns:
        frame["stock_splits"] = 0.0
    dates = pd.to_datetime(frame["date"])
    if getattr(dates.dt, "tz", None) is not None:
        dates = dates.dt.tz_convert(None)
    frame["date"] = dates.dt.normalize()
    splits = frame["stock_splits"].fillna(0).astype(float)
    splits = splits.where(splits > 0, 1.0)
    # Prices on the split date are already post-split. Earlier rows divide by later factors.
    future = splits.iloc[::-1].cumprod().iloc[::-1].shift(-1).fillna(1.0)
    for column in ("open", "high", "low", "close", "dividend"):
        frame[column] = frame[column].astype(float) / future
    frame["volume"] = frame["volume"].astype(float) * future
    code = (currency or "GBP").strip().upper()
    if code == "GBX":
        for column in ("open", "high", "low", "close", "dividend"):
            frame[column] = frame[column] / 100.0
        code = "GBP"
    keep = ["date", "open", "high", "low", "close", "volume", "dividend"]
    return frame[keep].sort_values("date").reset_index(drop=True), code


def fetch_bars_yfinance(
    tickers: list[str],
    start: datetime,
    end: datetime,
    *,
    auto_adjust: bool = False,
    actions: bool = True,
) -> dict[str, pd.DataFrame]:
    """Fetch daily OHLCV from yfinance when CSV data is not available.

    Defaults are unadjusted prices plus dividend and split actions, which is
    what the Rules ledger credits. Pass ``auto_adjust=True`` only for a caller
    that does not also credit dividends.

    Returns:
        Dict ticker -> DataFrame with columns: date, open, high, low, close, volume,
        and dividend / stock_splits when ``actions`` is set.
    """
    import yfinance as yf

    result: dict[str, pd.DataFrame] = {}
    for ticker in tickers:
        try:
            # yfinance treats end as exclusive; +1 day so end.date() is included when available.
            download_end = (end + timedelta(days=1)).strftime("%Y-%m-%d")
            df = yf.Ticker(ticker).history(
                start=start.strftime("%Y-%m-%d"),
                end=download_end,
                interval="1d",
                auto_adjust=auto_adjust,
                actions=actions,
            )
            if df.empty or len(df) < 2:
                logger.warning(f"Insufficient yfinance data for {ticker}; skipping")
                continue
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df.reset_index()
            df = df.rename(columns={
                "Date": "date",
                "Datetime": "date",
                "index": "date",
                "Open": "open",
                "High": "high",
                "Low": "low",
                "Close": "close",
                "Volume": "volume",
                "Dividends": "dividend",
                "Stock Splits": "stock_splits",
            })
            df["date"] = pd.to_datetime(df["date"], utc=True).dt.tz_convert(None).dt.normalize()
            start_d = pd.Timestamp(start)
            end_d = pd.Timestamp(end)
            if start_d.tzinfo is not None:
                start_d = start_d.tz_convert(None) if hasattr(start_d, "tz_convert") else start_d.tz_localize(None)
            if end_d.tzinfo is not None:
                end_d = end_d.tz_convert(None) if hasattr(end_d, "tz_convert") else end_d.tz_localize(None)
            df = df[(df["date"].dt.date >= start_d.date()) & (df["date"].dt.date <= end_d.date())]
            df = df.sort_values("date").reset_index(drop=True)
            columns = ["date", "open", "high", "low", "close", "volume"]
            if actions:
                if "dividend" not in df.columns:
                    df["dividend"] = 0.0
                if "stock_splits" not in df.columns:
                    df["stock_splits"] = 0.0
                columns.extend(["dividend", "stock_splits"])
            result[ticker] = df[columns]
        except Exception as e:
            logger.warning(f"Failed to fetch {ticker} from yfinance: {e}")
    return result


def generate_synthetic_bars(
    ticker: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
    seed: int = 42,
) -> pd.DataFrame:
    """Generate synthetic daily bars for testing (no external data)."""
    import numpy as np
    rng = np.random.default_rng(seed)
    dates = pd.date_range(start=start, end=end, freq="B")
    n = len(dates)
    returns = rng.standard_normal(n) * 0.01
    close = 100.0 * np.exp(np.cumsum(returns))
    open_ = np.roll(close, 1)
    open_[0] = 100.0
    high = np.maximum(open_, close) * (1 + np.abs(rng.standard_normal(n)) * 0.005)
    low = np.minimum(open_, close) * (1 - np.abs(rng.standard_normal(n)) * 0.005)
    volume = (rng.integers(1_000_000, 10_000_000, size=n)).astype(float)
    return pd.DataFrame({
        "date": dates,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    })
