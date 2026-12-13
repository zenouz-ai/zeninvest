"""Backtest engine: daily Rules policy, GBP fills, point-in-time universe."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from src.agents.arms.policy import Book, Holding, PolicyOrder, RankView, RulesPolicy
from src.agents.ranking.features import FeatureRow
from src.agents.ranking.rank import DEFAULT_WEIGHTS, score_feature_rows
from src.backtesting.broker import PaperBroker
from src.backtesting.coverage import assemble_bar_frames
from src.backtesting.decision import matched_index_cagr_pct
from src.backtesting.identity import IdentityMap
from src.backtesting.io import prepare_ohlcv
from src.backtesting.metrics import compute_metrics
from src.backtesting.panel import SymbolSeries, bar_view, feature_row_at, symbol_from_frame
from src.backtesting.universe import (
    PRICE_GAP_DAYS,
    CoverageReport,
    MembershipBook,
    cover_member_days,
    is_rebalance_date,
    weekday_dates,
)
from src.utils.logger import get_logger

logger = get_logger("backtesting.engine")

EXIT_REASONS = frozenset({"invalidation", "trend_break", "rank_exit", "left_universe"})


class BacktestEngine:
    """Replay the Rules policy. The live Rules arm calls the same ``RulesPolicy``."""

    def __init__(self, config: dict[str, Any], *, seed: int | None = None) -> None:
        self.config = config
        self.seed = seed if seed is not None else int(config.get("seed", 42))
        self.initial_cash = float(config.get("initial_cash", 10_000.0))
        self.slippage_bps = float(config.get("slippage_bps", 15.0))
        self.fx_round_trip_pct = float(config.get("fx_round_trip_pct", 0.30))
        self.cash_floor_pct = float(config.get("cash_floor_pct", 10.0))
        self.min_order_value_gbp = float(config.get("min_order_value_gbp", 200.0))
        self.liquidity_floor_gbp = float(config.get("liquidity_floor_gbp", 500_000.0))
        self.weights = _weights(config)
        self.policy = RulesPolicy(
            rank_n=int(config.get("rank_n", 12)),
            min_hold=int(config.get("min_hold", 10)),
            trend_break_days=int(config.get("trend_break_days", 200)),
            ten_week_low=bool(config.get("ten_week_low", True)),
            rebalance=str(config.get("rebalance", "monthly")),
            max_new_per_day=int(config.get("max_new_per_day", 5)),
            atr_stop_mult=float(config.get("atr_stop_mult", 2.5)),
            min_stop_distance_pct=float(config.get("min_stop_distance_pct", 3.0)),
            max_stop_distance_pct=float(config.get("max_stop_distance_pct", 15.0)),
            vol_target_annual=float(config.get("vol_target_annual", 0.15)),
            correlation_penalty=float(config.get("correlation_penalty", 0.5)),
            min_position_pct=float(config.get("min_position_pct", 2.0)),
            max_position_pct=float(config.get("max_position_pct", 15.0)),
            cash_floor_pct=float(config.get("cash_floor_pct", 10.0)),
            exit_rank_mult=float(config.get("exit_rank_mult", 2.0)),
        )
        self.broker = PaperBroker(
            initial_cash=self.initial_cash,
            slippage_bps=self.slippage_bps,
            fx_round_trip_pct=self.fx_round_trip_pct,
        )
        self.equity_curve: list[tuple[pd.Timestamp, float]] = []
        self.benchmark_curve: list[tuple[pd.Timestamp, float]] = []
        self._reasons: list[str] = []
        self._identity: IdentityMap | None = None
        self._zero_marks: set[str] = set()

    def run(
        self,
        bars: dict[str, pd.DataFrame],
        benchmark: pd.Series | None = None,
        *,
        membership: MembershipBook | None = None,
        currencies: dict[str, str] | None = None,
        industries: dict[str, str | None] | None = None,
        fx: dict[date, dict[str, float]] | None = None,
        identity: IdentityMap | None = None,
        industry_on: Any | None = None,
        start: date | None = None,
        end: date | None = None,
    ) -> dict[str, Any]:
        """Replay ``bars``. Prices are native; GBX is normalised to GBP at load."""
        if self.config.get("universe") == "point_in_time" and membership is None:
            return {
                "error": "point_in_time_membership_required",
                "equity_curve": [],
                "trades": [],
                "metrics": {},
            }
        if identity is not None:
            bars = assemble_bar_frames(bars, identity)
        if not bars:
            return {"error": "No bar data", "equity_curve": [], "trades": [], "metrics": {}}
        currencies = currencies or {}
        industries = industries or {}
        fx = fx or {}
        self._industry_on = industry_on
        symbols: dict[str, SymbolSeries] = {}
        for ticker, frame in bars.items():
            if self.config.get("require_currency") and ticker not in currencies:
                continue
            currency = currencies.get(ticker, "GBP")
            prepared, currency = prepare_ohlcv(frame, currency)
            symbols[ticker] = symbol_from_frame(
                ticker,
                prepared,
                currency=currency,
                industry=industries.get(ticker),
                sma_days=self.policy.trend_break_days,
            )
        if not symbols:
            return {"error": "No symbols with a currency", "equity_curve": [], "trades": [], "metrics": {}}
        first = min(series.dates[0] for series in symbols.values() if series.dates)
        last = max(series.dates[-1] for series in symbols.values() if series.dates)
        window_start = start or _as_date(self.config.get("start_date")) or first
        window_end = end or _as_date(self.config.get("end_date")) or last
        decision_dates = [day for day in weekday_dates(window_start, window_end)]
        if len(decision_dates) < 2:
            return {"error": "Insufficient bars", "equity_curve": [], "trades": [], "metrics": {}}

        priced_on = {
            day: {
                ticker
                for ticker, series in symbols.items()
                if series.row_on(day) is not None and _rate(series.currency, day, fx) is not None
            }
            for day in decision_dates
        }
        if membership is None:
            book = MembershipBook([])
            coverage = CoverageReport(
                member_days=sum(len(names) for names in priced_on.values()),
                priced_member_days=sum(len(names) for names in priced_on.values()),
                coverage_ratio=1.0,
                unpriced=(),
            )
            def members_of(day: date) -> set[str]:
                return set(priced_on[day])
        else:
            book = membership
            coverage = cover_member_days(book, decision_dates, priced_on, indexes=None)
            def members_of(day: date) -> set[str]:
                return book.members_on(day)

        self.broker = PaperBroker(
            initial_cash=self.initial_cash,
            slippage_bps=self.slippage_bps,
            fx_round_trip_pct=self.fx_round_trip_pct,
        )
        self._reasons = []
        self._identity = identity
        self._zero_marks: set[str] = set()
        meta: dict[str, dict[str, Any]] = {}
        pending: list[tuple[PolicyOrder, float, bool]] = []
        self.equity_curve = []
        self.benchmark_curve = []
        invested_fractions: list[float] = []
        benchmark_levels: list[float | None] = []
        benchmark_gbp = _benchmark_gbp(benchmark, fx)

        for index, day in enumerate(decision_dates):
            nxt = decision_dates[index + 1] if index + 1 < len(decision_dates) else None
            # Dividend belongs to whoever held through the previous close.
            self._credit_dividends(day, symbols, fx)
            self._fill_pending(day, pending, symbols, fx, meta)
            pending = []
            self._apply_stops(day, symbols, fx, meta)
            self._zero_marks = set()
            self._apply_renames(day, meta)
            self._exit_failures(day, symbols, fx, meta)
            for ticker, info in list(meta.items()):
                if info["entry_date"] != day and ticker in self.broker.positions:
                    info["hold"] = int(info["hold"]) + 1
            prices, bars_today = self._views(day, symbols, fx)
            equity = self._equity(prices)
            members = members_of(day)
            rankings = self._rank(day, members, symbols, fx)
            holdings = self._holdings(day, meta, prices)
            rebalance_due = is_rebalance_date(day, decision_dates, self.policy.rebalance)
            orders = self.policy.decide(
                day,
                rankings,
                Book(holdings=holdings, members=members, equity=equity, rebalance_due=rebalance_due),
                bars_today,
            )
            # A name that left the universe is sold at the last traded close.
            # A failed name waiting for its first post-halt print is not.
            immediate = [
                order
                for order in orders
                if order.reason == "left_universe" and not self._waiting_for_failure_print(order.ticker, day)
            ]
            if immediate:
                self._fill_pending(
                    day,
                    self._queue(immediate, equity, prices, symbols, day),
                    symbols,
                    fx,
                    meta,
                )
                prices, _bars_today = self._views(day, symbols, fx)
                equity = self._equity(prices)
            later = [order for order in orders if order.reason != "left_universe"]
            if nxt is not None:
                pending = self._queue(later, equity, prices, symbols, nxt)
            self.equity_curve.append((pd.Timestamp(day), equity))
            invested = max(0.0, equity - self.broker.cash)
            invested_fractions.append(invested / equity if equity > 0 else 0.0)
            level = benchmark_gbp.get(day) if benchmark_gbp is not None else None
            benchmark_levels.append(level)
            if level is not None:
                self.benchmark_curve.append((pd.Timestamp(day), level))

        trades = []
        for fill, reason in zip(self.broker.fills, self._reasons):
            pnl = (fill.value - fill.fx_fee_gbp - fill.cost_basis) if fill.side == "SELL" and fill.cost_basis is not None else None
            trades.append({
                "timestamp": fill.timestamp.isoformat(),
                "ticker": fill.ticker,
                "side": fill.side,
                "quantity": fill.quantity,
                "price": fill.price,
                "value": fill.value,
                "pnl_gbp": pnl,
                "reason": reason,
                "fx_fee_gbp": fill.fx_fee_gbp,
                "slippage_gbp": fill.slippage_gbp,
            })
        benchmark_returns = None
        if len(self.benchmark_curve) >= 2:
            bench_vals = [value for _, value in self.benchmark_curve]
            benchmark_returns = [
                (bench_vals[i] - bench_vals[i - 1]) / bench_vals[i - 1] if bench_vals[i - 1] else 0.0
                for i in range(1, len(bench_vals))
            ]
        metrics = compute_metrics(self.equity_curve, trades, benchmark_returns=benchmark_returns)
        metrics["matched_index_cagr_pct"] = matched_index_cagr_pct(invested_fractions, benchmark_levels)
        costs = self.broker.fx_fees_gbp + self.broker.slippage_gbp
        metrics["fx_fees_gbp"] = round(self.broker.fx_fees_gbp, 4)
        metrics["slippage_gbp"] = round(self.broker.slippage_gbp, 4)
        metrics["dividend_gbp"] = round(self.broker.dividend_gbp, 4)
        metrics["cost_drag_pct"] = round(costs / self.initial_cash * 100.0, 4) if self.initial_cash else None
        return {
            "equity_curve": [(stamp.date().isoformat(), value) for stamp, value in self.equity_curve],
            "trades": trades,
            "metrics": metrics,
            "benchmark_curve": [(stamp.date().isoformat(), value) for stamp, value in self.benchmark_curve],
            "coverage": {
                "member_days": coverage.member_days,
                "priced_member_days": coverage.priced_member_days,
                "coverage_ratio": coverage.coverage_ratio,
                "unpriced": [{"ticker": ticker, "days": days} for ticker, days in coverage.unpriced],
            },
            "weights": self.weights,
            "quality_factor": "off",
            "seed": self.seed,
        }

    def export_artifacts(self, result: dict[str, Any], output_dir: Path) -> None:
        """Write results.json, trades.csv, equity_curve.csv, run_metadata.json."""
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        with open(output_dir / "results.json", "w") as handle:
            json.dump(
                {
                    "metrics": result.get("metrics", {}),
                    "coverage": result.get("coverage", {}),
                    "gate": result.get("gate"),
                },
                handle,
                indent=2,
            )
        pd.DataFrame(result.get("trades", [])).to_csv(output_dir / "trades.csv", index=False)
        equity = result.get("equity_curve", [])
        if equity:
            pd.DataFrame(equity, columns=["date", "value"]).to_csv(output_dir / "equity_curve.csv", index=False)
        config_hash = hashlib.sha256(json.dumps(self.config, sort_keys=True, default=str).encode()).hexdigest()[:16]
        with open(output_dir / "run_metadata.json", "w") as handle:
            json.dump(
                {
                    "config_hash": config_hash,
                    "seed": self.seed,
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    "quality_factor": "off",
                    "weights": self.weights,
                },
                handle,
                indent=2,
            )

    def _fill_pending(
        self,
        day: date,
        pending: list[tuple[PolicyOrder, float, bool]],
        symbols: dict[str, SymbolSeries],
        fx: dict[date, dict[str, float]],
        meta: dict[str, dict[str, Any]],
    ) -> None:
        pending = sorted(pending, key=lambda item: 0 if item[0].action == "SELL" else 1)
        for order, quantity, charge_fx in pending:
            series = symbols.get(order.ticker)
            if series is None or quantity <= 0:
                continue
            if order.reason == "left_universe":
                row = series.last_row_on(day)
            else:
                row = series.index_by_date.get(day)
            if row is None:
                continue
            rate = _rate(series.currency, day, fx)
            if rate is None and order.reason == "left_universe":
                rate = _rate(series.currency, series.dates[row], fx)
            if rate is None:
                continue
            raw_native = float(series.open[row])
            if order.reason == "left_universe":
                raw_native = float(series.close[row])
            fill = self.broker.execute(
                datetime(day.year, day.month, day.day),
                order.ticker,
                order.action,
                quantity,
                raw_native * rate,
                charge_fx=charge_fx,
            )
            if fill is None:
                continue
            self._reasons.append(order.reason)
            if order.action == "BUY" and order.ticker in self.broker.positions and order.ticker not in meta:
                slip = self.slippage_bps / 10_000
                entry_native = raw_native * (1 + slip)
                meta[order.ticker] = {
                    "entry_native": entry_native,
                    "invalidation": self.policy.memo_for(order.ticker, entry_native, order.atr).invalidation_level,
                    "entry_date": day,
                    "hold": 1,
                }
            elif order.ticker not in self.broker.positions:
                meta.pop(order.ticker, None)

    def _apply_renames(self, day: date, meta: dict[str, dict[str, Any]]) -> None:
        """A rename keeps the position. It does not create a left_universe trade.

        Two share classes that become one ticker on the same day are combined
        into that ticker. Skipping the second class would leave it under the
        old symbol and sell it as a leaver.
        """
        identity = getattr(self, "_identity", None)
        if identity is None:
            return
        groups: dict[str, list[str]] = {}
        for ticker in list(self.broker.positions):
            successor = identity.successor_on(ticker, day)
            if not successor or successor == ticker:
                continue
            groups.setdefault(successor, []).append(ticker)
        for successor, predecessors in groups.items():
            if successor not in meta:
                donor = max(
                    predecessors,
                    key=lambda ticker: (self.broker.positions[ticker].quantity, ticker),
                )
                if donor in meta:
                    meta[successor] = meta[donor]
            for ticker in predecessors:
                meta.pop(ticker, None)
                self.broker.absorb(ticker, successor)

    def _waiting_for_failure_print(self, ticker: str, day: date) -> bool:
        """True after the halt, until the failure exit itself removes the position."""
        identity = getattr(self, "_identity", None)
        if identity is None:
            return False
        row = identity.failure(ticker)
        return row is not None and row.halt_date is not None and day > row.halt_date

    def _exit_failures(
        self,
        day: date,
        symbols: dict[str, SymbolSeries],
        fx: dict[date, dict[str, float]],
        meta: dict[str, dict[str, Any]],
    ) -> None:
        """Exit a halted name at the first post-halt print, or at zero if none exists.

        The print is that bar's open. The last close before the halt is never
        the exit price and is not used to mark the position while the book waits.
        """
        identity = getattr(self, "_identity", None)
        if identity is None:
            return
        when = datetime(day.year, day.month, day.day)
        for ticker in list(self.broker.positions):
            row = identity.failure(ticker)
            if row is None or row.halt_date is None or day <= row.halt_date:
                continue
            series = symbols.get(ticker)
            first_index = None
            if series is not None:
                for index, stamp in enumerate(series.dates):
                    if stamp > row.halt_date:
                        first_index = index
                        break
            if series is None or first_index is None:
                fill = self.broker.write_off(when, ticker)
                if fill is not None:
                    self._reasons.append("failure")
                    meta.pop(ticker, None)
                continue
            first_day = series.dates[first_index]
            if day < first_day:
                self._zero_marks.add(ticker)
                continue
            rate = _rate(series.currency, day, fx)
            if rate is None:
                rate = _rate(series.currency, first_day, fx)
            if rate is None:
                self._zero_marks.add(ticker)
                continue
            pos = self.broker.positions[ticker]
            fill = self.broker.execute(
                when,
                ticker,
                "SELL",
                pos.quantity,
                float(series.open[first_index]) * rate,
                charge_fx=series.currency != "GBP",
            )
            if fill is not None:
                self._reasons.append("failure")
                meta.pop(ticker, None)

    def _credit_dividends(
        self,
        day: date,
        symbols: dict[str, SymbolSeries],
        fx: dict[date, dict[str, float]],
    ) -> None:
        for ticker, pos in list(self.broker.positions.items()):
            series = symbols.get(ticker)
            if series is None:
                continue
            row = series.index_by_date.get(day)
            if row is None or series.dividend[row] == 0:
                continue
            rate = _rate(series.currency, day, fx)
            if rate is None:
                continue
            self.broker.credit_dividend(
                datetime(day.year, day.month, day.day),
                ticker,
                float(pos.quantity) * float(series.dividend[row]) * rate,
            )

    def _apply_stops(
        self,
        day: date,
        symbols: dict[str, SymbolSeries],
        fx: dict[date, dict[str, float]],
        meta: dict[str, dict[str, Any]],
    ) -> None:
        for ticker in list(self.broker.positions):
            info = meta.get(ticker)
            series = symbols.get(ticker)
            if info is None or series is None or info.get("invalidation") is None:
                continue
            row = series.index_by_date.get(day)
            if row is None or float(series.low[row]) > float(info["invalidation"]):
                continue
            level = float(info["invalidation"])
            raw_native = float(series.open[row]) if float(series.open[row]) < level else level
            rate = _rate(series.currency, day, fx)
            if rate is None:
                continue
            pos = self.broker.positions[ticker]
            fill = self.broker.execute(
                datetime(day.year, day.month, day.day),
                ticker,
                "SELL",
                pos.quantity,
                raw_native * rate,
                charge_fx=series.currency != "GBP",
            )
            if fill is not None:
                self._reasons.append("invalidation")
                meta.pop(ticker, None)

    def _views(
        self,
        day: date,
        symbols: dict[str, SymbolSeries],
        fx: dict[date, dict[str, float]],
    ) -> tuple[dict[str, float], dict[str, dict]]:
        prices: dict[str, float] = {}
        views: dict[str, dict] = {}
        for ticker, series in symbols.items():
            row = series.row_on(day)
            rate = _rate(series.currency, day, fx)
            if row is None or rate is None:
                continue
            views[ticker] = bar_view(series, row)
            prices[ticker] = float(series.close[row]) * rate
        return prices, views

    def _equity(self, prices: dict[str, float]) -> float:
        total = self.broker.cash
        for ticker, pos in self.broker.positions.items():
            if pos.quantity <= 0:
                continue
            if ticker in self._zero_marks:
                continue
            if ticker in prices:
                total += pos.quantity * prices[ticker]
            else:
                total += pos.last_price * pos.quantity
        return total

    def _rank(
        self,
        day: date,
        members: set[str],
        symbols: dict[str, SymbolSeries],
        fx: dict[date, dict[str, float]],
    ) -> list[RankView]:
        rows: list[FeatureRow] = []
        vols: dict[str, float | None] = {}
        for ticker in sorted(members):
            series = symbols.get(ticker)
            if series is None:
                continue
            row_index = series.row_on(day)
            rate = _rate(series.currency, day, fx) if series else None
            if row_index is None or rate is None:
                continue
            row = feature_row_at(series, row_index, gbp_per_unit=rate)
            lookup = getattr(self, "_industry_on", None)
            if lookup is not None:
                row.industry = lookup(ticker, day) or None
            rows.append(row)
            vol = series.vol_60[row_index]
            vols[ticker] = None if vol != vol else float(vol)
        if not rows:
            return []
        ranked = score_feature_rows(
            rows,
            as_of=day,
            weights=self.weights,
            liquidity_floor_gbp=self.liquidity_floor_gbp,
        )
        return [
            RankView(ticker=name.ticker, rank=name.rank, composite=name.composite, vol_60=vols.get(name.ticker))
            for name in ranked.names
        ]

    def _holdings(self, day: date, meta: dict[str, dict[str, Any]], prices: dict[str, float]) -> dict[str, Holding]:
        holdings: dict[str, Holding] = {}
        for ticker, pos in self.broker.positions.items():
            if pos.quantity <= 0:
                continue
            info = meta.get(ticker, {})
            holdings[ticker] = Holding(
                ticker=ticker,
                quantity=pos.quantity,
                entry_price=float(info.get("entry_native") or pos.last_price),
                entry_date=info.get("entry_date") or day,
                hold_trading_days=int(info.get("hold") or 1),
                invalidation_level=info.get("invalidation"),
                market_value=pos.quantity * prices.get(ticker, pos.last_price),
            )
        return holdings

    def _queue(
        self,
        orders: list[PolicyOrder],
        equity: float,
        prices: dict[str, float],
        symbols: dict[str, SymbolSeries],
        fill_day: date,
    ) -> list[tuple[PolicyOrder, float, bool]]:
        queued: list[tuple[PolicyOrder, float, bool]] = []
        floor_cash = equity * self.cash_floor_pct / 100.0
        sale_proceeds = 0.0
        for order in orders:
            if order.action != "SELL":
                continue
            price = prices.get(order.ticker)
            pos = self.broker.positions.get(order.ticker)
            if price is None or price <= 0 or pos is None:
                continue
            if order.reason in EXIT_REASONS or order.target_weight_pct <= 0:
                sale_proceeds += pos.quantity * price
            else:
                target_value = equity * order.target_weight_pct / 100.0
                sale_proceeds += max(0.0, pos.quantity * price - target_value)
        available = self.broker.cash + sale_proceeds - floor_cash
        for order in orders:
            price = prices.get(order.ticker)
            pos = self.broker.positions.get(order.ticker)
            series = symbols.get(order.ticker)
            if price is None or price <= 0 or series is None:
                continue
            if series.row_on(fill_day) is None and order.reason != "left_universe":
                continue
            charge_fx = series.currency != "GBP"
            if order.reason in EXIT_REASONS or order.target_weight_pct <= 0:
                if pos is None or pos.quantity <= 0:
                    continue
                queued.append((order, pos.quantity, charge_fx))
                continue
            target_value = equity * order.target_weight_pct / 100.0
            current_value = pos.quantity * price if pos is not None else 0.0
            delta = target_value - current_value
            if order.action == "BUY":
                spend = min(delta, max(0.0, available))
                if spend < self.min_order_value_gbp:
                    continue
                available -= spend
                queued.append((order, spend / price, charge_fx))
            else:
                if pos is None or delta >= 0:
                    continue
                sale = min(current_value, abs(delta))
                if sale < self.min_order_value_gbp:
                    continue
                queued.append((order, sale / price, charge_fx))
        return queued


def _weights(config: dict[str, Any]) -> dict[str, float]:
    raw = config.get("weights") or dict(DEFAULT_WEIGHTS)
    weights = {str(key): float(value) for key, value in raw.items() if str(key) != "quality" and float(value) != 0}
    total = sum(weights.values())
    if total <= 0:
        return dict(DEFAULT_WEIGHTS)
    return {key: value / total for key, value in weights.items()}


def _as_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    return date.fromisoformat(str(value)[:10])


def _rate(currency: str, day: date, fx: dict[date, dict[str, float]]) -> float | None:
    if currency == "GBP":
        return 1.0
    cursor = day
    for _ in range(PRICE_GAP_DAYS + 1):
        bucket = fx.get(cursor)
        if bucket and bucket.get(currency, 0) > 0:
            return float(bucket[currency])
        cursor = cursor.fromordinal(cursor.toordinal() - 1)
    return None


def _benchmark_gbp(
    benchmark: pd.Series | None,
    fx: dict[date, dict[str, float]],
) -> dict[date, float] | None:
    """Convert a USD total-return series into GBP. No extra dividend credit."""
    if benchmark is None or len(benchmark) == 0:
        return None
    converted: dict[date, float] = {}
    for stamp, value in benchmark.items():
        day = pd.Timestamp(stamp).date()
        rate = _rate("USD", day, fx)
        if rate is None:
            continue
        converted[day] = float(value) * rate
    return converted
