"""Deterministic Rules-arm policy.

The backtest and the live Rules arm both call ``RulesPolicy.decide``. The
Agent arm replaces exactly seven memo fields; everything else stays this
function. Quality is not an input: the frozen weights omit it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Sequence

from src.agents.ledger.sizing import component_weight, confidence_multiplier, target_weight_pct

# Drift smaller than this (percentage points) is left until the next rebalance.
REBALANCE_BAND_PCT = 1.0
EXIT_REASONS = frozenset({"invalidation", "trend_break", "rank_exit", "left_universe"})


@dataclass(frozen=True)
class RulesMemo:
    """Memo-shaped fields the Rules arm fills without an LLM."""

    ticker: str
    size_pct: float
    confidence: float
    invalidation_level: float | None
    invalidation_condition: None = None
    target_price: None = None
    review_date: None = None
    horizon_days: None = None


@dataclass(frozen=True)
class RankView:
    ticker: str
    rank: int | None
    composite: float | None = None
    vol_60: float | None = None


@dataclass
class Holding:
    ticker: str
    quantity: float
    entry_price: float
    entry_date: date
    hold_trading_days: int
    invalidation_level: float | None
    market_value: float


@dataclass
class Book:
    """Holdings plus the facts ``decide`` needs besides the rankings and bars."""

    holdings: dict[str, Holding]
    members: set[str]
    equity: float
    rebalance_due: bool


@dataclass(frozen=True)
class PolicyOrder:
    ticker: str
    action: str
    target_weight_pct: float
    reason: str
    memo: RulesMemo
    atr: float | None = None


def invalidation_level(
    entry: float,
    atr: float | None,
    *,
    atr_mult: float,
    min_stop_distance_pct: float,
    max_stop_distance_pct: float,
) -> float | None:
    """``entry − atr_mult × ATR(14)``, clamped to the configured stop band.

    The band is the live ``[min_stop_distance_pct, max_stop_distance_pct]``.
    A missing ATR uses the widest allowed stop.
    """
    if entry <= 0:
        return None
    if atr is None or atr <= 0:
        distance_pct = max_stop_distance_pct
    else:
        distance_pct = (atr_mult * atr) / entry * 100.0
        distance_pct = min(max(distance_pct, min_stop_distance_pct), max_stop_distance_pct)
    return entry * (1.0 - distance_pct / 100.0)


def average_corr(candidate: Sequence[float], others: Sequence[Sequence[float]]) -> float:
    """Mean 60-day Pearson correlation versus current holdings, floored at 0."""
    if not others or len(candidate) < 20:
        return 0.0
    values: list[float] = []
    for other in others:
        count = min(60, len(candidate), len(other))
        if count < 20:
            continue
        corr = _pearson(list(candidate[-count:]), list(other[-count:]))
        if corr is not None:
            values.append(corr)
    if not values:
        return 0.0
    return max(0.0, sum(values) / len(values))


def _pearson(left: list[float], right: list[float]) -> float | None:
    n = len(left)
    if n < 2 or n != len(right):
        return None
    mean_l = sum(left) / n
    mean_r = sum(right) / n
    var_l = sum((x - mean_l) ** 2 for x in left)
    var_r = sum((y - mean_r) ** 2 for y in right)
    if var_l <= 0 or var_r <= 0:
        return None
    cov = sum((a - mean_l) * (b - mean_r) for a, b in zip(left, right))
    return float(cov / ((var_l ** 0.5) * (var_r ** 0.5)))


class RulesPolicy:
    """Daily entries, cadence-only drift correction, deterministic exits."""

    def __init__(
        self,
        *,
        rank_n: int = 12,
        min_hold: int = 10,
        trend_break_days: int = 200,
        ten_week_low: bool = True,
        rebalance: str = "monthly",
        max_new_per_day: int = 5,
        atr_stop_mult: float = 2.5,
        min_stop_distance_pct: float = 3.0,
        max_stop_distance_pct: float = 15.0,
        vol_target_annual: float = 0.15,
        correlation_penalty: float = 0.5,
        min_position_pct: float = 2.0,
        max_position_pct: float = 15.0,
        cash_floor_pct: float = 10.0,
        exit_rank_mult: float = 2.0,
    ) -> None:
        self.rank_n = rank_n
        self.min_hold = min_hold
        self.trend_break_days = trend_break_days
        self.ten_week_low = ten_week_low
        self.rebalance = rebalance
        self.max_new_per_day = max_new_per_day
        self.atr_stop_mult = atr_stop_mult
        self.min_stop_distance_pct = min_stop_distance_pct
        self.max_stop_distance_pct = max_stop_distance_pct
        self.vol_target_annual = vol_target_annual
        self.correlation_penalty = correlation_penalty
        self.min_position_pct = min_position_pct
        self.max_position_pct = max_position_pct
        self.cash_floor_pct = cash_floor_pct
        self.exit_rank_mult = exit_rank_mult

    @property
    def size_pct(self) -> float:
        return 100.0 / self.rank_n

    def memo_for(self, ticker: str, entry: float | None, atr: float | None) -> RulesMemo:
        level = None
        if entry is not None:
            level = invalidation_level(
                entry,
                atr,
                atr_mult=self.atr_stop_mult,
                min_stop_distance_pct=self.min_stop_distance_pct,
                max_stop_distance_pct=self.max_stop_distance_pct,
            )
        return RulesMemo(
            ticker=ticker,
            size_pct=self.size_pct,
            confidence=1.0,
            invalidation_level=level,
        )

    @property
    def exit_rank(self) -> float:
        """Rank exit only when rank is worse than ``exit_rank_mult × rank_n``."""
        return self.rank_n * self.exit_rank_mult

    def component_for(self, ticker: str, holdings: dict[str, Holding], bars: dict[str, dict]) -> float | None:
        """Unscaled ``w_i``. The book scale happens once the day's names are known."""
        bar = bars.get(ticker) or {}
        vol = bar.get("vol_60")
        if vol is None:
            return None
        others = [
            (bars.get(other) or {}).get("returns_60") or []
            for other in holdings
            if other != ticker
        ]
        corr = average_corr(bar.get("returns_60") or [], others)
        return component_weight(
            size_pct=self.size_pct,
            realised_vol_60d=float(vol),
            avg_corr_to_book=corr,
            vol_target_annual=self.vol_target_annual,
            correlation_penalty=self.correlation_penalty,
        )

    def decide(
        self,
        day: date,
        rankings: Sequence[RankView],
        book: Book,
        bars: dict[str, dict],
    ) -> list[PolicyOrder]:
        """Orders for the next open. Stops that already filled are not re-emitted."""
        del day  # the book and bars are already as-of this date
        by_ticker = {row.ticker: row for row in rankings}
        orders: list[PolicyOrder] = []
        continuing: list[Holding] = []
        for ticker, holding in sorted(book.holdings.items()):
            bar = bars.get(ticker) or {}
            atr = bar.get("atr14")
            if ticker not in book.members:
                orders.append(self._exit(ticker, holding, "left_universe", atr))
                continue
            level = holding.invalidation_level
            close = bar.get("close")
            if level is not None and close is not None and close <= level:
                orders.append(self._exit(ticker, holding, "invalidation", atr))
                continue
            if holding.hold_trading_days >= self.min_hold and close is not None:
                sma = bar.get("sma")
                week_low = bar.get("ten_week_low")
                trend_break = sma is not None and close < sma
                if self.ten_week_low and week_low is not None and close < week_low:
                    trend_break = True
                if trend_break:
                    orders.append(self._exit(ticker, holding, "trend_break", atr))
                    continue
                info = by_ticker.get(ticker)
                rank = None if info is None else info.rank
                if rank is None or rank > self.exit_rank:
                    orders.append(self._exit(ticker, holding, "rank_exit", atr))
                    continue
            continuing.append(holding)

        slots = self.rank_n - len(book.holdings)
        selected: list[RankView] = []
        if slots > 0 and book.equity > 0:
            candidates = [
                row
                for row in rankings
                if row.rank is not None
                and row.rank <= self.rank_n
                and row.ticker not in book.holdings
                and row.ticker in bars
            ]
            candidates.sort(key=lambda row: (row.rank or 10**9, row.ticker))
            for row in candidates:
                if len(selected) >= min(self.max_new_per_day, slots):
                    break
                if self.component_for(row.ticker, book.holdings, bars) is None:
                    continue
                selected.append(row)

        held = {holding.ticker: holding for holding in continuing}
        components: dict[str, float] = {}
        multipliers: dict[str, float] = {}
        for holding in continuing:
            weight = self.component_for(holding.ticker, held, bars)
            if weight is None:
                continue
            components[holding.ticker] = weight
            multipliers[holding.ticker] = confidence_multiplier(1.0)
        for row in selected:
            weight = self.component_for(row.ticker, held, bars)
            if weight is None:
                continue
            components[row.ticker] = weight
            multipliers[row.ticker] = confidence_multiplier(1.0)
        scaled = target_weight_pct(
            components,
            cash_floor_pct=self.cash_floor_pct,
            rank_n=self.rank_n,
            min_position_pct=self.min_position_pct,
            max_position_pct=self.max_position_pct,
            conf_mult=multipliers,
        )

        if book.rebalance_due and book.equity > 0:
            for holding in continuing:
                target = scaled.get(holding.ticker)
                if target is None or holding.quantity <= 0:
                    continue
                bar = bars.get(holding.ticker) or {}
                current = holding.market_value / book.equity * 100.0
                if abs(current - target) >= REBALANCE_BAND_PCT:
                    orders.append(
                        PolicyOrder(
                            ticker=holding.ticker,
                            action="BUY" if target > current else "SELL",
                            target_weight_pct=target,
                            reason="rebalance",
                            memo=self.memo_for(holding.ticker, bar.get("close"), bar.get("atr14")),
                            atr=bar.get("atr14"),
                        )
                    )
        for row in selected:
            target = scaled.get(row.ticker)
            if target is None:
                continue
            bar = bars[row.ticker]
            orders.append(
                PolicyOrder(
                    ticker=row.ticker,
                    action="BUY",
                    target_weight_pct=target,
                    reason="entry",
                    memo=self.memo_for(row.ticker, bar.get("close"), bar.get("atr14")),
                    atr=bar.get("atr14"),
                )
            )
        return orders

    def _exit(self, ticker: str, holding: Holding, reason: str, atr: float | None) -> PolicyOrder:
        return PolicyOrder(
            ticker=ticker,
            action="SELL",
            target_weight_pct=0.0,
            reason=reason,
            memo=self.memo_for(ticker, holding.entry_price, atr),
            atr=atr,
        )
