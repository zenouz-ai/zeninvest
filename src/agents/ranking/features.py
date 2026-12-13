"""Point-in-time price and liquidity features for one instrument.

Every price feature reads bars with ``date <= as_of``. Fundamentals are not
read here; the ranker attaches the latest observation dated on or before
``as_of`` and never zero-fills a missing quality input.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import date

MIN_BARS = 260
MOM_12_SKIP = 21
MOM_12_LOOKBACK = 252
MOM_6_LOOKBACK = 126
RET_3M_DAYS = 63
VOL_20_DAYS = 20
VOL_60_DAYS = 60
SMA_DAYS = 200
LIQUIDITY_DAYS = 20
ANN_FACTOR = 252


@dataclass(frozen=True)
class Bar:
    date: date
    close: float
    volume: float


@dataclass(frozen=True)
class InstrumentInput:
    ticker: str
    industry: str | None
    currency: str | None = None


@dataclass
class FeatureRow:
    ticker: str
    industry: str | None
    mom_12_1: float | None = None
    mom_6: float | None = None
    ret_3m: float | None = None
    trend: bool | None = None
    vol_20: float | None = None
    vol_60: float | None = None
    liquidity_gbp: float | None = None
    roe: float | None = None
    op_margin: float | None = None
    debt_equity: float | None = None
    quality: float | None = None
    quality_missing: bool = True
    industry_rs: float | None = None
    excluded_reason: str | None = None

    def features_dict(self) -> dict[str, object]:
        return {
            "mom_12_1": self.mom_12_1,
            "mom_6": self.mom_6,
            "ret_3m": self.ret_3m,
            "trend": self.trend,
            "vol_20": self.vol_20,
            "vol_60": self.vol_60,
            "liquidity_gbp": self.liquidity_gbp,
            "industry_rs": self.industry_rs,
            "roe": self.roe,
            "op_margin": self.op_margin,
            "debt_equity": self.debt_equity,
            "quality": self.quality,
            "quality_missing": self.quality_missing,
            "industry": self.industry,
        }


def gbp_per_unit(currency: str | None, fx_rates: dict[str, float]) -> float | None:
    """GBP value of one unit of ``currency``.

    ``fx_rates`` values are GBP per 1 unit of that currency. GBP is 1 and GBX
    is 0.01. A missing currency or a missing rate is ``None`` so a USD price,
    or a name whose currency was never stored, is never treated as GBP.
    """
    if currency is None or not str(currency).strip():
        return None
    code = str(currency).strip().upper()
    if code == "GBP":
        return 1.0
    if code == "GBX":
        return 0.01
    rate = fx_rates.get(code)
    if rate is None or rate <= 0:
        return None
    return float(rate)


def bars_as_of(bars: list[Bar], as_of: date) -> list[Bar]:
    """Bars on or before ``as_of``, one row per date, ascending."""
    chosen: dict[date, Bar] = {}
    for bar in bars:
        if bar.date <= as_of and bar.close > 0 and bar.volume >= 0:
            chosen[bar.date] = bar
    return [chosen[key] for key in sorted(chosen)]


def _returns(closes: list[float]) -> list[float]:
    out: list[float] = []
    for prev, close in zip(closes, closes[1:]):
        if prev <= 0:
            return []
        out.append(close / prev - 1.0)
    return out


def _ann_vol(returns: list[float], window: int) -> float | None:
    if len(returns) < window:
        return None
    sample = returns[-window:]
    if len(sample) < 2:
        return None
    vol = statistics.pstdev(sample) * math.sqrt(ANN_FACTOR)
    # Float dust on a constant series is not a low-vol signal. 1e-8 is far
    # below any traded annualised volatility.
    if vol < 1e-8:
        return 0.0
    return vol


def build_feature_row(
    instrument: InstrumentInput,
    bars: list[Bar],
    *,
    as_of: date,
    fx_rates: dict[str, float],
    sma_days: int = SMA_DAYS,
) -> FeatureRow:
    """Compute price features. Sets ``excluded_reason`` when the series is unusable."""
    row = FeatureRow(ticker=instrument.ticker, industry=instrument.industry)
    history = bars_as_of(bars, as_of)
    required = max(MIN_BARS, sma_days, MOM_12_LOOKBACK)
    if len(history) < required:
        row.excluded_reason = "insufficient_history"
        return row

    closes = [bar.close for bar in history]
    volumes = [bar.volume for bar in history]
    # Indexes are from the end of the as-of series: close[-1] is the as-of close.
    row.mom_12_1 = closes[-MOM_12_SKIP] / closes[-MOM_12_LOOKBACK] - 1.0
    row.mom_6 = closes[-1] / closes[-MOM_6_LOOKBACK] - 1.0
    row.ret_3m = closes[-1] / closes[-RET_3M_DAYS] - 1.0
    sma = statistics.fmean(closes[-sma_days:])
    row.trend = closes[-1] > sma
    rets = _returns(closes)
    row.vol_20 = _ann_vol(rets, VOL_20_DAYS)
    row.vol_60 = _ann_vol(rets, VOL_60_DAYS)
    traded = [closes[i] * volumes[i] for i in range(-LIQUIDITY_DAYS, 0)]
    rate = gbp_per_unit(instrument.currency, fx_rates)
    if rate is None:
        row.excluded_reason = "fx_rate_missing"
        return row
    row.liquidity_gbp = statistics.median(traded) * rate
    if row.vol_20 is None or row.vol_60 is None:
        row.excluded_reason = "insufficient_history"
    return row
