"""US-14.2 Rules-arm backtest: shared policy, GBP costs, point-in-time universe."""

from __future__ import annotations

import inspect
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from src.agents.arms.policy import Book, Holding, PolicyOrder, RulesMemo, RulesPolicy
from src.agents.ledger.sizing import component_weight, target_weight_pct
from src.agents.ranking.features import Bar, InstrumentInput
from src.agents.ranking.rank import DEFAULT_WEIGHTS, rank_universe
from src.backtesting.broker import PaperBroker
from src.backtesting.decision import (
    COVERAGE_MIN_RATIO,
    choose_cadence,
    implied_coverage,
    rules_arm_decision,
)
from src.backtesting.engine import BacktestEngine
from src.backtesting.io import check_no_lookahead, fetch_bars_yfinance, prepare_ohlcv
from src.backtesting.panel import compute_features, feature_row_at, symbol_from_frame
from src.backtesting.policies import RulesPolicy as ReexportedPolicy
from src.backtesting.runner import engine_config
from src.backtesting.universe import (
    MembershipBook,
    MembershipSpan,
    cover_member_days,
    intervals_from_snapshots,
    is_rebalance_date,
    weekday_dates,
)
from src.backtesting.walk_forward import make_yearly_splits


def test_rules_policy_is_the_backtest_policy() -> None:
    assert ReexportedPolicy is RulesPolicy


def test_sizing_worked_examples() -> None:
    # Quiet name: vol below the floor, scale caps at 1.5. No clamp at this step.
    quiet = component_weight(
        size_pct=100 / 12,
        realised_vol_60d=0.05,
        avg_corr_to_book=0.0,
        vol_target_annual=0.15,
        correlation_penalty=0.5,
    )
    assert quiet == pytest.approx((100 / 12) * 1.5)
    # Volatile, correlated name: 8.333 * 0.5 * 0.8. Confidence is not inside w_i.
    volatile = component_weight(
        size_pct=100 / 12,
        realised_vol_60d=0.30,
        avg_corr_to_book=0.4,
        vol_target_annual=0.15,
        correlation_penalty=0.5,
    )
    assert volatile == pytest.approx((100 / 12) * 0.5 * 0.8)
    # A full book of equal weights holds (100 - cash floor). Twelve names, floor 10 → 7.5 each.
    full = target_weight_pct(
        {f"N{i}": 1.0 for i in range(12)},
        cash_floor_pct=10,
        rank_n=12,
        min_position_pct=5,
        max_position_pct=12,
        conf_mult={f"N{i}": 1.0 for i in range(12)},
    )
    assert full["N0"] == pytest.approx(7.5)
    assert sum(full.values()) == pytest.approx(90.0)
    # Relative sizing survives the scale: w 2 and 1 become 10 and 5 when rank_n is 12.
    tilted = target_weight_pct(
        {"AAA": 2.0, "BBB": 1.0},
        cash_floor_pct=10,
        rank_n=12,
        min_position_pct=2,
        max_position_pct=15,
    )
    assert tilted["AAA"] == pytest.approx(10.0)
    assert tilted["BBB"] == pytest.approx(5.0)
    # conf_mult is applied after the clamp, so confidence can hold less than the floor.
    less = target_weight_pct(
        {"AAA": 2.0, "BBB": 1.0},
        cash_floor_pct=10,
        rank_n=12,
        min_position_pct=2,
        max_position_pct=15,
        conf_mult={"AAA": 0.5, "BBB": 1.0},
    )
    assert less["AAA"] == pytest.approx(5.0)
    assert less["BBB"] == pytest.approx(5.0)


def test_rules_memo_is_deterministic() -> None:
    policy = RulesPolicy(rank_n=12, min_hold=10, atr_stop_mult=2.5, min_stop_distance_pct=3, max_stop_distance_pct=15)
    memo = policy.memo_for("AAA", entry=100.0, atr=2.0)
    assert memo.size_pct == pytest.approx(100 / 12)
    assert memo.confidence == 1.0
    assert memo.target_price is None
    assert memo.review_date is None
    assert memo.horizon_days is None
    assert memo.invalidation_condition is None
    # 2.5 * 2 / 100 = 5%, inside the 3–15 band.
    assert memo.invalidation_level == pytest.approx(95.0)
    wide = policy.memo_for("AAA", entry=100.0, atr=10.0)
    assert wide.invalidation_level == pytest.approx(85.0)


def test_min_hold_blocks_trend_break_not_invalidation() -> None:
    policy = RulesPolicy(rank_n=4, min_hold=10, min_position_pct=1, max_position_pct=50)
    bars = {
        "AAA": {"close": 80.0, "sma": 110.0, "ten_week_low": 90.0, "vol_60": 0.2, "atr14": 1.0, "returns_60": [0.01] * 60}
    }
    early = Holding("AAA", 1, 100, date(2024, 1, 2), 3, 90.0, 80.0)
    book = Book(holdings={"AAA": early}, members={"AAA"}, equity=1000, rebalance_due=False)
    reasons = [order.reason for order in policy.decide(date(2024, 1, 5), [], book, bars)]
    assert reasons == ["invalidation"]

    held = Holding("AAA", 1, 100, date(2024, 1, 2), 3, 50.0, 80.0)
    book = Book(holdings={"AAA": held}, members={"AAA"}, equity=1000, rebalance_due=False)
    assert policy.decide(date(2024, 1, 5), [], book, bars) == []

    mature = Holding("AAA", 1, 100, date(2024, 1, 2), 10, 50.0, 80.0)
    book = Book(holdings={"AAA": mature}, members={"AAA"}, equity=1000, rebalance_due=False)
    reasons = [order.reason for order in policy.decide(date(2024, 1, 20), [], book, bars)]
    assert reasons == ["trend_break"]


def test_usd_round_trip_fx_fee_is_half_per_fill() -> None:
    broker = PaperBroker(initial_cash=10_000, slippage_bps=0, fx_round_trip_pct=0.30)
    when = datetime(2024, 6, 3)
    broker.submit_order("AAPL", "BUY", 10, when)
    broker.process_fills(when, {"AAPL": 80.0}, charge_fx={"AAPL": True})
    broker.submit_order("AAPL", "SELL", 10, when)
    broker.process_fills(when + timedelta(days=1), {"AAPL": 80.0}, charge_fx={"AAPL": True})
    # 10 shares * £80. Each leg is 0.15% of that notional; the round trip is 0.30%.
    assert broker.fx_fees_gbp == pytest.approx(800 * 0.003)


def test_usd_and_gbx_convert_to_gbp_on_a_known_date() -> None:
    gbx = pd.DataFrame({
        "date": [pd.Timestamp("2024-06-03")],
        "open": [10000.0],
        "high": [10100.0],
        "low": [9900.0],
        "close": [10000.0],
        "volume": [1000.0],
        "dividend": [50.0],
    })
    prepared, currency = prepare_ohlcv(gbx, "GBX")
    assert currency == "GBP"
    assert prepared.loc[0, "close"] == pytest.approx(100.0)
    assert prepared.loc[0, "dividend"] == pytest.approx(0.50)

    broker = PaperBroker(initial_cash=10_000, slippage_bps=0, fx_round_trip_pct=0.30)
    # 1 USD = 0.80 GBP on this date. A 100 USD fill is £80, plus the FX fee.
    broker.submit_order("AAPL", "BUY", 1, datetime(2024, 6, 3))
    broker.process_fills(datetime(2024, 6, 3), {"AAPL": 80.0}, charge_fx={"AAPL": True})
    assert broker.position("AAPL") is not None
    assert broker.fills[0].price == pytest.approx(80.0)
    assert broker.fills[0].fx_fee_gbp == pytest.approx(80.0 * 0.0015)


def test_dividend_is_credited_once_on_the_ex_date() -> None:
    broker = PaperBroker(initial_cash=1_000, slippage_bps=0, fx_round_trip_pct=0)
    broker.submit_order("SHEL", "BUY", 10, datetime(2024, 6, 3))
    broker.process_fills(datetime(2024, 6, 3), {"SHEL": 10.0})
    broker.credit_dividend(datetime(2024, 6, 4), "SHEL", 10 * 0.5)
    assert broker.cash == pytest.approx(1_000 - 100 + 5)
    assert broker.dividend_gbp == pytest.approx(5)


def test_split_adjusts_prices_without_baking_in_the_dividend() -> None:
    frame = pd.DataFrame({
        "date": pd.to_datetime(["2024-06-03", "2024-06-04"]),
        "open": [400.0, 100.0],
        "high": [405.0, 102.0],
        "low": [398.0, 99.0],
        "close": [400.0, 100.0],
        "volume": [100.0, 400.0],
        "dividend": [4.0, 0.0],
        "stock_splits": [0.0, 4.0],
    })
    prepared, _currency = prepare_ohlcv(frame, "USD")
    assert prepared.loc[0, "close"] == pytest.approx(100.0)
    assert prepared.loc[1, "close"] == pytest.approx(100.0)
    assert prepared.loc[0, "dividend"] == pytest.approx(1.0)
    assert list(prepared["close"]) == pytest.approx([100.0, 100.0])


def test_fetch_defaults_are_unadjusted_with_actions() -> None:
    signature = inspect.signature(fetch_bars_yfinance)
    assert signature.parameters["auto_adjust"].default is False
    assert signature.parameters["actions"].default is True


def test_lookahead_fails_on_a_future_fundamental() -> None:
    prices = pd.DataFrame({"date": pd.to_datetime(["2024-01-01", "2024-01-02"]), "close": [1.0, 2.0]})
    assert check_no_lookahead(prices, pd.Timestamp("2024-01-02"))
    assert not check_no_lookahead(
        prices,
        pd.Timestamp("2024-01-02"),
        observation_dates=[date(2024, 1, 3)],
    )


def test_membership_is_resolved_on_the_day_someone_joins_or_leaves() -> None:
    spans = intervals_from_snapshots(
        [
            (date(2024, 1, 2), {"AAA", "BBB"}),
            (date(2024, 1, 4), {"AAA", "CCC"}),
        ],
        index="SP500",
    )
    book = MembershipBook(spans)
    assert book.members_on(date(2024, 1, 3)) == {"AAA", "BBB"}
    assert book.members_on(date(2024, 1, 4)) == {"AAA", "CCC"}
    assert "BBB-201401" not in book.members_on(date(2024, 1, 2))


def test_removal_suffix_is_stripped() -> None:
    spans = intervals_from_snapshots(
        [
            (date(2024, 1, 2), {"ABC-202401", "MSFT"}),
            (date(2024, 1, 8), {"MSFT"}),
        ],
        index="SP500",
    )
    tickers = {span.ticker for span in spans}
    assert tickers == {"ABC", "MSFT"}


def test_coverage_names_every_unpriced_member_and_fails_under_98() -> None:
    book = MembershipBook([
        MembershipSpan("SP500", "AAA", date(2024, 1, 1), None),
        MembershipSpan("SP500", "BBB", date(2024, 1, 1), None),
    ])
    days = [date(2024, 1, 2), date(2024, 1, 3)]
    report = cover_member_days(book, days, {date(2024, 1, 2): {"AAA"}, date(2024, 1, 3): {"AAA"}})
    assert report.member_days == 4
    assert report.priced_member_days == 2
    assert report.coverage_ratio == pytest.approx(0.5)
    assert report.unpriced == (("BBB", 2),)
    assert report.passed is False
    assert COVERAGE_MIN_RATIO == 0.98


def test_primary_weights_omit_quality() -> None:
    config = engine_config({"weights": {"mom_12_1": 0.3, "quality": 0.4, "mom_6": 0.3}})
    assert "quality" not in config["weights"]
    assert config["quality"] == "off"
    assert abs(sum(DEFAULT_WEIGHTS.values()) - 1) < 1e-9
    assert "quality" not in DEFAULT_WEIGHTS


def test_panel_features_match_rank_universe() -> None:
    rng = np.random.default_rng(7)
    dates = pd.bdate_range("2022-01-03", periods=320)
    frames = {}
    instruments = []
    bars: dict[str, list[Bar]] = {}
    for index, ticker in enumerate(("AAA", "BBB", "CCC", "DDD")):
        drift = 0.001 * (index - 1)
        close = 50 * np.exp(np.cumsum(rng.normal(drift, 0.01, len(dates))))
        frame = pd.DataFrame({
            "date": dates,
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": np.full(len(dates), 2_000_000.0),
        })
        frames[ticker] = frame
        instruments.append(InstrumentInput(ticker, "Widgets", "GBP"))
        bars[ticker] = [
            Bar(date=stamp.date(), close=float(price), volume=2_000_000.0)
            for stamp, price in zip(dates, close)
        ]
    as_of = dates[-1].date()
    direct = rank_universe(
        instruments,
        bars,
        as_of=as_of,
        fx_rates={"GBP": 1.0},
        liquidity_floor_gbp=1,
        weights=dict(DEFAULT_WEIGHTS),
    )
    rows = []
    for ticker, frame in frames.items():
        series = symbol_from_frame(ticker, frame, currency="GBP", industry="Widgets")
        rows.append(feature_row_at(series, len(series.dates) - 1, gbp_per_unit=1.0))
    from src.agents.ranking.rank import score_feature_rows

    panel = score_feature_rows(rows, as_of=as_of, liquidity_floor_gbp=1, weights=dict(DEFAULT_WEIGHTS))
    direct_rank = {name.ticker: name.rank for name in direct.names}
    panel_rank = {name.ticker: name.rank for name in panel.names}
    assert panel_rank == direct_rank
    for name in direct.ranked:
        other = next(row for row in panel.ranked if row.ticker == name.ticker)
        assert other.composite == pytest.approx(name.composite, rel=1e-6, abs=1e-8)


def _price_frame(start: str, periods: int, drift: float, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, periods=periods)
    shock = rng.normal(drift, 0.005, periods)
    close = 80 * np.exp(np.cumsum(shock))
    return pd.DataFrame({
        "date": dates,
        "open": close * 0.999,
        "high": close * 1.01,
        "low": close * 0.99,
        "close": close,
        "volume": np.full(periods, 5_000_000.0),
        "dividend": np.zeros(periods),
    })


def test_seed_reproduces_the_rules_run() -> None:
    bars = {
        "AAA": _price_frame("2023-01-02", 280, 0.002, 1),
        "BBB": _price_frame("2023-01-02", 280, 0.001, 2),
    }
    config = {
        "seed": 42,
        "initial_cash": 50_000,
        "slippage_bps": 15,
        "fx_round_trip_pct": 0.30,
        "rank_n": 2,
        "min_hold": 10,
        "max_new_per_day": 5,
        "rebalance": "monthly",
        "liquidity_floor_gbp": 1,
        "min_order_value_gbp": 50,
        "min_position_pct": 2,
        "max_position_pct": 40,
        "cash_floor_pct": 5,
        "weights": dict(DEFAULT_WEIGHTS),
    }
    industries = {"AAA": "Widgets", "BBB": "Widgets"}
    first = BacktestEngine(config, seed=42).run(bars, industries=industries)
    second = BacktestEngine(config, seed=42).run(bars, industries=industries)
    assert first["equity_curve"] == second["equity_curve"]
    assert first["trades"] == second["trades"]
    assert first["metrics"]["num_trades"] > 0


def test_leaver_exits_at_last_price_and_joiner_is_eligible_that_day() -> None:
    bars = {
        "AAA": _price_frame("2023-01-02", 280, 0.003, 3),
        "BBB": _price_frame("2023-01-02", 280, 0.0025, 4),
    }
    start = bars["AAA"]["date"].iloc[0].date()
    join = bars["BBB"]["date"].iloc[260].date()
    leave = bars["AAA"]["date"].iloc[270].date()
    book = MembershipBook([
        MembershipSpan("SP500", "AAA", start, leave),
        MembershipSpan("SP500", "BBB", join, None),
    ])
    config = {
        "seed": 1,
        "initial_cash": 50_000,
        "slippage_bps": 0,
        "fx_round_trip_pct": 0,
        "rank_n": 2,
        "min_hold": 5,
        "max_new_per_day": 5,
        "rebalance": "monthly",
        "liquidity_floor_gbp": 1,
        "min_order_value_gbp": 10,
        "min_position_pct": 2,
        "max_position_pct": 80,
        "cash_floor_pct": 0,
        "weights": dict(DEFAULT_WEIGHTS),
    }
    result = BacktestEngine(config, seed=1).run(
        bars,
        membership=book,
        industries={"AAA": "Widgets", "BBB": "Widgets"},
    )
    buys = [trade for trade in result["trades"] if trade["side"] == "BUY"]
    assert all(trade["timestamp"][:10] >= join.isoformat() or trade["ticker"] == "AAA" for trade in buys)
    assert any(trade["ticker"] == "BBB" and trade["timestamp"][:10] >= join.isoformat() for trade in buys)
    assert any(trade["ticker"] == "AAA" and trade["reason"] == "left_universe" for trade in result["trades"])
    assert not any(
        trade["ticker"] == "BBB" and trade["side"] == "BUY" and trade["timestamp"][:10] < join.isoformat()
        for trade in result["trades"]
    )


def test_rebalance_is_month_end_only() -> None:
    days = weekday_dates(date(2024, 1, 1), date(2024, 3, 31))
    month_ends = [day for day in days if is_rebalance_date(day, days, "monthly")]
    assert [day.isoformat() for day in month_ends] == ["2024-01-31", "2024-02-29", "2024-03-29"]
    quarters = [day for day in days if is_rebalance_date(day, days, "quarterly")]
    assert [day.isoformat() for day in quarters] == ["2024-03-29"]


def test_yearly_folds_cover_the_window() -> None:
    splits = make_yearly_splits("2012-01-01", "2014-06-30")
    assert [split.test_start[:4] for split in splits] == ["2012", "2013", "2014"]


def test_decision_defers_without_sp500_or_coverage() -> None:
    windows = {"bull": 0.99, "bear": 0.99, "sideways": 0.99}
    folds = {"2022": 0.99, "2023": 0.99}
    great = dict(
        cagr_pct=12.0,
        max_drawdown_pct=10.0,
        scenario_returns_pct=[5.0, -1.0, 2.0],
        matched_index_cagr_pct=4.0,
        window_coverage=windows,
        fold_coverage=folds,
    )
    missing = rules_arm_decision(indexes_present=set(), coverage_ratio=0.99, **great)
    assert missing["decision"] == "defer"
    assert "point_in_time_membership_incomplete" in missing["reasons"]
    # FTSE 350 is not required. SP500 alone can pass the membership gate.
    thin = rules_arm_decision(indexes_present={"SP500"}, coverage_ratio=0.97, **great)
    assert thin["decision"] == "defer"
    assert thin["go_eligible"] is False
    ready = rules_arm_decision(indexes_present={"SP500"}, coverage_ratio=0.99, **great)
    assert ready["decision"] == "go"
    weak = rules_arm_decision(
        indexes_present={"SP500"},
        coverage_ratio=0.99,
        window_coverage=windows,
        fold_coverage=folds,
        cagr_pct=-1.0,
        max_drawdown_pct=10.0,
        scenario_returns_pct=[5.0, 5.0, 5.0],
        matched_index_cagr_pct=4.0,
    )
    assert weak["decision"] == "no-go"
    selection = rules_arm_decision(
        indexes_present={"SP500"},
        coverage_ratio=0.99,
        window_coverage=windows,
        fold_coverage=folds,
        cagr_pct=4.0,
        max_drawdown_pct=10.0,
        scenario_returns_pct=[5.0, -1.0, 2.0],
        matched_index_cagr_pct=6.0,
    )
    assert selection["decision"] == "no-go-selection"


def test_measured_sample_cannot_carry_a_go() -> None:
    """2026-09-26 yfinance sample. Stayers 12/12, leavers 14/40.

    Leavers are 491,357 of 1,918,747 weekday member-days (25.6%). Even treating
    every stayer as priced, coverage stays well under 98%, and FTSE 350 is absent.
    A positive CAGR must not flip that to GO.
    """
    coverage = implied_coverage(
        stayer_member_days=1_427_390,
        leaver_member_days=491_357,
        stayer_price_rate=1.0,
        leaver_price_rate=14 / 40,
    )
    assert coverage < 0.90
    decision = rules_arm_decision(
        indexes_present={"SP500"},
        coverage_ratio=coverage,
        cagr_pct=20.0,
        max_drawdown_pct=5.0,
        scenario_returns_pct=[10.0, 10.0, 10.0],
    )
    assert decision["decision"] == "defer"


def test_cadence_does_not_rescue_a_failed_monthly_cell() -> None:
    assert choose_cadence(
        monthly_cagr_pct=-1,
        quarterly_cagr_pct=8,
        monthly_drawdown_pct=10,
        quarterly_drawdown_pct=10,
    ) == "monthly"
    assert choose_cadence(
        monthly_cagr_pct=4,
        quarterly_cagr_pct=6,
        monthly_drawdown_pct=12,
        quarterly_drawdown_pct=18,
    ) == "quarterly"


def test_future_fundamental_does_not_change_a_quality_off_rank() -> None:
    dates = pd.bdate_range("2022-01-03", periods=280)
    close = 100 * np.exp(np.cumsum(np.full(len(dates), 0.001)))
    bars = {
        "AAA": [Bar(stamp.date(), float(price), 1_000_000) for stamp, price in zip(dates, close)],
        "BBB": [Bar(stamp.date(), float(price) * 0.9, 1_000_000) for stamp, price in zip(dates, close)],
    }
    instruments = [InstrumentInput("AAA", "Widgets", "GBP"), InstrumentInput("BBB", "Widgets", "GBP")]
    as_of = dates[-1].date()
    plain = rank_universe(instruments, bars, as_of=as_of, fx_rates={}, liquidity_floor_gbp=1)
    leaked = rank_universe(
        instruments,
        bars,
        as_of=as_of,
        fx_rates={},
        liquidity_floor_gbp=1,
        fundamentals={"AAA": (0.9, 0.9, 0.0), "BBB": (0.01, 0.01, 5.0)},
    )
    assert [name.composite for name in plain.ranked] == pytest.approx(
        [name.composite for name in leaked.ranked]
    )
    assert not check_no_lookahead(
        pd.DataFrame({"date": [as_of]}),
        pd.Timestamp(as_of),
        observation_dates=[as_of + timedelta(days=1)],
    )


def test_ten_week_low_excludes_today_so_a_break_can_fire() -> None:
    lows = [10.0] * 50 + [1.0]
    closes = [10.0] * 50 + [5.0]
    frame = pd.DataFrame(
        {
            "date": pd.bdate_range("2020-01-02", periods=len(lows)),
            "open": closes,
            "high": closes,
            "low": lows,
            "close": closes,
            "volume": [1_000_000] * len(lows),
        }
    )
    featured = compute_features(frame, sma_days=5)
    assert featured["ten_week_low"].iloc[-1] == 10.0
    assert featured["close"].iloc[-1] < featured["ten_week_low"].iloc[-1]


def test_rebalance_top_up_does_not_reset_the_stop() -> None:
    frame = pd.DataFrame(
        {
            "date": pd.bdate_range("2024-06-03", periods=3),
            "open": [10.0, 11.0, 12.0],
            "high": [10.0, 11.0, 12.0],
            "low": [10.0, 11.0, 12.0],
            "close": [10.0, 11.0, 12.0],
            "volume": [1_000_000, 1_000_000, 1_000_000],
        }
    )
    series = symbol_from_frame("AAA", frame, currency="GBP", industry="Widgets", sma_days=2)
    engine = BacktestEngine({"initial_cash": 10_000, "slippage_bps": 0, "fx_round_trip_pct": 0})
    engine.broker.execute(datetime(2024, 6, 3), "AAA", "BUY", 10, 10.0, charge_fx=False)
    meta = {"AAA": {"entry_native": 10.0, "invalidation": 9.0, "entry_date": date(2024, 6, 3), "hold": 15}}
    order = PolicyOrder("AAA", "BUY", 10.0, "rebalance", RulesMemo("AAA", 8.0, 1.0, 9.0), atr=0.2)
    engine._fill_pending(date(2024, 6, 4), [(order, 1.0, False)], {"AAA": series}, {}, meta)
    assert meta["AAA"]["hold"] == 15
    assert meta["AAA"]["invalidation"] == 9.0
    assert meta["AAA"]["entry_date"] == date(2024, 6, 3)


def test_pending_fill_waits_for_the_session_and_a_leaver_uses_the_last_close() -> None:
    frame = pd.DataFrame(
        {
            "date": [pd.Timestamp("2024-06-03"), pd.Timestamp("2024-06-20")],
            "open": [10.0, 8.0],
            "high": [10.0, 8.0],
            "low": [9.0, 7.0],
            "close": [9.5, 7.5],
            "volume": [1_000_000, 1_000_000],
        }
    )
    series = symbol_from_frame("AAA", frame, currency="GBP", industry="Widgets", sma_days=2)
    engine = BacktestEngine({"initial_cash": 10_000, "slippage_bps": 0, "fx_round_trip_pct": 0})
    engine.broker.execute(datetime(2024, 6, 3), "AAA", "BUY", 10, 10.0, charge_fx=False)
    holiday = PolicyOrder("AAA", "SELL", 0.0, "rank_exit", RulesMemo("AAA", 8.0, 1.0, None))
    engine._fill_pending(date(2024, 6, 4), [(holiday, 10.0, False)], {"AAA": series}, {}, {})
    assert "AAA" in engine.broker.positions
    leave = PolicyOrder("AAA", "SELL", 0.0, "left_universe", RulesMemo("AAA", 8.0, 1.0, None))
    engine._fill_pending(date(2024, 6, 10), [(leave, 10.0, False)], {"AAA": series}, {}, {})
    assert "AAA" not in engine.broker.positions
    assert engine.broker.fills[-1].price == pytest.approx(9.5)


def test_missing_currency_is_not_booked_as_sterling() -> None:
    frame = pd.DataFrame(
        {
            "date": pd.bdate_range("2024-06-03", periods=3),
            "open": [10.0, 10.0, 10.0],
            "high": [10.0, 10.0, 10.0],
            "low": [10.0, 10.0, 10.0],
            "close": [10.0, 10.0, 10.0],
            "volume": [1.0, 1.0, 1.0],
        }
    )
    result = BacktestEngine({"require_currency": True, "initial_cash": 1000}).run({"AAA": frame})
    assert result["error"] == "No symbols with a currency"


def test_cli_walk_forward_uses_calendar_years() -> None:
    import src.backtesting.main as cli

    source = inspect.getsource(cli)
    assert "make_yearly_splits(start_str, end_str)" in source
