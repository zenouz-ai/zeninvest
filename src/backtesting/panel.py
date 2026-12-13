"""Price features for the rules backtest, checked against ``rank_universe``.

Momentum, volatility, and the trend flag are scale-free, so they are computed
on native closes. Liquidity stays in native currency until the rank step
multiplies by that day's GBP rate.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from src.agents.ranking.features import (
    ANN_FACTOR,
    LIQUIDITY_DAYS,
    MIN_BARS,
    MOM_12_LOOKBACK,
    MOM_12_SKIP,
    MOM_6_LOOKBACK,
    RET_3M_DAYS,
    SMA_DAYS,
    VOL_20_DAYS,
    VOL_60_DAYS,
    FeatureRow,
)
from src.backtesting.universe import PRICE_GAP_DAYS

ATR_DAYS = 14
TEN_WEEK_DAYS = 50


@dataclass
class SymbolSeries:
    ticker: str
    currency: str
    industry: str | None
    dates: list[date]
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    dividend: np.ndarray
    mom_12_1: np.ndarray
    mom_6: np.ndarray
    ret_3m: np.ndarray
    trend: np.ndarray
    vol_20: np.ndarray
    vol_60: np.ndarray
    liquidity_native: np.ndarray
    atr14: np.ndarray
    sma: np.ndarray
    ten_week_low: np.ndarray
    returns: np.ndarray
    index_by_date: dict[date, int]

    def row_on(self, day: date, *, gap_days: int = PRICE_GAP_DAYS) -> int | None:
        """Last bar on or before ``day``, if it is within ``gap_days``."""
        found = self.index_by_date.get(day)
        if found is not None:
            return found
        # Walk back. Decision dates are weekdays; a short scan is enough.
        cursor = day
        for _ in range(gap_days):
            cursor = cursor - timedelta(days=1)
            found = self.index_by_date.get(cursor)
            if found is not None:
                return found
        return None

    def last_row_on(self, day: date) -> int | None:
        """Latest bar on or before ``day``, with no holiday gap limit. Used when a name leaves."""
        found = self.index_by_date.get(day)
        if found is not None:
            return found
        earlier = [stamp for stamp in self.index_by_date if stamp <= day]
        if not earlier:
            return None
        return self.index_by_date[max(earlier)]


def _finite(value: float) -> float:
    if value != value:  # NaN
        return float("nan")
    return float(value)


def compute_features(frame: pd.DataFrame, *, sma_days: int = SMA_DAYS) -> pd.DataFrame:
    """Vectorised copy of ``build_feature_row``. Rows before ``MIN_BARS`` are NaN."""
    close = frame["close"].astype(float)
    high = frame["high"].astype(float)
    low = frame["low"].astype(float)
    volume = frame["volume"].astype(float)
    returns = close.pct_change()
    vol_60 = returns.rolling(VOL_60_DAYS, min_periods=VOL_60_DAYS).std(ddof=0) * np.sqrt(ANN_FACTOR)
    vol_20 = returns.rolling(VOL_20_DAYS, min_periods=VOL_20_DAYS).std(ddof=0) * np.sqrt(ANN_FACTOR)
    vol_60 = vol_60.mask(vol_60 < 1e-8, 0.0)
    vol_20 = vol_20.mask(vol_20 < 1e-8, 0.0)
    sma = close.rolling(sma_days, min_periods=sma_days).mean()
    prev = close.shift(1)
    true_range = pd.concat([(high - low), (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
    out = pd.DataFrame(
        {
            "date": pd.to_datetime(frame["date"]).dt.normalize(),
            "open": frame["open"].astype(float),
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "dividend": frame["dividend"].astype(float) if "dividend" in frame.columns else 0.0,
            "mom_12_1": close.shift(MOM_12_SKIP - 1) / close.shift(MOM_12_LOOKBACK - 1) - 1.0,
            "mom_6": close / close.shift(MOM_6_LOOKBACK - 1) - 1.0,
            "ret_3m": close / close.shift(RET_3M_DAYS - 1) - 1.0,
            "sma": sma,
            "trend": (close > sma).astype(float),
            "vol_20": vol_20,
            "vol_60": vol_60,
            "liquidity_native": (close * volume).rolling(LIQUIDITY_DAYS, min_periods=LIQUIDITY_DAYS).median(),
            "atr14": true_range.rolling(ATR_DAYS, min_periods=ATR_DAYS).mean(),
            # Prior window, so today's close can break the low. Including today makes close < low impossible.
            "ten_week_low": low.rolling(TEN_WEEK_DAYS, min_periods=TEN_WEEK_DAYS).min().shift(1),
            "ret": returns,
        }
    )
    # build_feature_row refuses a series shorter than max(MIN_BARS, sma, 252).
    required = max(MIN_BARS, sma_days, MOM_12_LOOKBACK)
    out.loc[out.index < required - 1, ["mom_12_1", "mom_6", "ret_3m", "vol_20", "vol_60", "liquidity_native", "trend"]] = np.nan
    return out


def symbol_from_frame(
    ticker: str,
    frame: pd.DataFrame,
    *,
    currency: str,
    industry: str | None,
    sma_days: int = SMA_DAYS,
) -> SymbolSeries:
    featured = compute_features(frame, sma_days=sma_days)
    dates = [value.date() for value in featured["date"]]
    returns = featured["ret"].to_numpy(dtype=float)

    def column(name: str) -> np.ndarray:
        values = featured[name].to_numpy(dtype=float)
        return np.asarray(values, dtype=float)

    return SymbolSeries(
        ticker=ticker,
        currency=currency,
        industry=industry,
        dates=dates,
        open=column("open"),
        high=column("high"),
        low=column("low"),
        close=column("close"),
        volume=column("volume"),
        dividend=column("dividend"),
        mom_12_1=column("mom_12_1"),
        mom_6=column("mom_6"),
        ret_3m=column("ret_3m"),
        trend=featured["trend"].to_numpy(),
        vol_20=column("vol_20"),
        vol_60=column("vol_60"),
        liquidity_native=column("liquidity_native"),
        atr14=column("atr14"),
        sma=column("sma"),
        ten_week_low=column("ten_week_low"),
        returns=returns,
        index_by_date={day: index for index, day in enumerate(dates)},
    )


def feature_row_at(series: SymbolSeries, index: int, *, gbp_per_unit: float | None) -> FeatureRow:
    """One ``FeatureRow`` from precomputed arrays. Missing FX excludes the name."""
    row = FeatureRow(ticker=series.ticker, industry=series.industry)
    mom = series.mom_12_1[index]
    if mom != mom:
        row.excluded_reason = "insufficient_history"
        return row
    row.mom_12_1 = float(mom)
    row.mom_6 = _finite(series.mom_6[index])
    row.ret_3m = _finite(series.ret_3m[index])
    trend = series.trend[index]
    row.trend = bool(trend) if trend == trend else None
    row.vol_20 = None if series.vol_20[index] != series.vol_20[index] else float(series.vol_20[index])
    row.vol_60 = None if series.vol_60[index] != series.vol_60[index] else float(series.vol_60[index])
    native = series.liquidity_native[index]
    if gbp_per_unit is None or gbp_per_unit <= 0 or native != native:
        row.excluded_reason = "fx_rate_missing"
        return row
    row.liquidity_gbp = float(native) * float(gbp_per_unit)
    if row.vol_20 is None or row.vol_60 is None:
        row.excluded_reason = "insufficient_history"
    return row


def returns_window(series: SymbolSeries, index: int, window: int = 60) -> list[float]:
    start = max(1, index - window + 1)
    values = series.returns[start : index + 1]
    return [float(value) for value in values if value == value]


def bar_view(series: SymbolSeries, index: int) -> dict[str, object]:
    """Native-price bar the policy reads. GBP conversion happens at the fill."""
    return {
        "open": float(series.open[index]),
        "high": float(series.high[index]),
        "low": float(series.low[index]),
        "close": float(series.close[index]),
        "atr14": None if series.atr14[index] != series.atr14[index] else float(series.atr14[index]),
        "sma": None if series.sma[index] != series.sma[index] else float(series.sma[index]),
        "ten_week_low": None
        if series.ten_week_low[index] != series.ten_week_low[index]
        else float(series.ten_week_low[index]),
        "vol_60": None if series.vol_60[index] != series.vol_60[index] else float(series.vol_60[index]),
        "returns_60": returns_window(series, index),
        "dividend": float(series.dividend[index]),
    }
