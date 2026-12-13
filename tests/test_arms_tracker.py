"""US-14.3: paper arms share the Rules policy and do not place broker orders."""

from datetime import date

import pandas as pd

from src.agents.arms.index_arm import entry_cost_gbp, index_equity_gbp
from src.agents.arms.policy import Book, Holding, RankView
from src.agents.arms.rules_arm import MEMO_FIELDS, decide, memo_values, rules_policy
from src.agents.arms.tracker import (
    agent_equity_gbp,
    arm_report,
    build_snapshots,
    missing_dates,
    persist_snapshots,
    snapshot_status,
)
from src.backtesting.engine import BacktestEngine
from src.data.models import ArmSnapshot


def _config() -> dict:
    return {
        "initial_cash": 10_000.0,
        "rank_n": 12,
        "min_hold": 10,
        "trend_break_days": 200,
        "ten_week_low": True,
        "rebalance": "monthly",
        "max_new_per_day": 5,
        "atr_stop_mult": 2.5,
        "min_stop_distance_pct": 3.0,
        "max_stop_distance_pct": 15.0,
        "vol_target_annual": 0.15,
        "correlation_penalty": 0.5,
        "min_position_pct": 2.0,
        "max_position_pct": 15.0,
        "slippage_bps": 15.0,
        "fx_round_trip_pct": 0.30,
    }


def _bars() -> dict:
    return {
        "AAA": {
            "close": 20.0,
            "sma": 18.0,
            "ten_week_low": 17.0,
            "atr14": 0.4,
            "vol_60": 0.20,
            "returns_60": [0.01, -0.01, 0.02],
        }
    }


def test_rules_arm_and_backtest_call_the_same_policy() -> None:
    config = _config()
    day = date(2024, 6, 3)
    rankings = [RankView("AAA", 1, vol_60=0.2)]
    book = Book(holdings={}, members={"AAA"}, equity=10_000.0, rebalance_due=False)
    bars = _bars()
    engine = BacktestEngine(config)
    engine.policy = rules_policy(config)
    left = [(order.ticker, order.action, order.reason, order.target_weight_pct) for order in decide(day, rankings, book, bars, config)]
    right = [
        (order.ticker, order.action, order.reason, order.target_weight_pct)
        for order in engine.policy.decide(day, rankings, book, bars)
    ]
    assert left == right
    assert type(engine.policy) is type(rules_policy(config))


def test_rules_memo_fills_only_the_seven_registered_fields() -> None:
    orders = decide(
        date(2024, 6, 3),
        [RankView("AAA", 1)],
        Book(holdings={}, members={"AAA"}, equity=10_000.0, rebalance_due=False),
        _bars(),
        _config(),
    )
    assert len(orders) == 1
    values = memo_values(orders[0])
    assert list(values) == list(MEMO_FIELDS)
    assert values["confidence"] == 1.0
    assert values["size_pct"] == 100.0 / 12
    assert values["invalidation_condition"] is None
    assert values["target_price"] is None
    assert values["review_date"] is None
    assert values["horizon_days"] is None
    held = Holding("AAA", 1.0, 20.0, date(2024, 1, 2), 30, 18.0, 20.0)
    exit_order = decide(
        date(2024, 6, 3),
        [RankView("AAA", 1)],
        Book(holdings={"AAA": held}, members=set(), equity=10_000.0, rebalance_due=False),
        _bars(),
        _config(),
    )[0]
    assert exit_order.reason == "left_universe"
    assert exit_order.action == "SELL"


def test_index_charges_entry_once_and_does_not_take_a_dividend() -> None:
    cost = entry_cost_gbp(10_000, slippage_bps=15, fx_round_trip_pct=0.30, currency="USD")
    assert cost == 10_000 * 15 / 10_000 + 10_000 * 0.003 / 2
    marked = index_equity_gbp(10_000, entry_price_gbp=100, mark_price_gbp=110, entry_cost_gbp_value=cost)
    gbp_cost = entry_cost_gbp(10_000, slippage_bps=15, fx_round_trip_pct=0.30, currency="GBP")
    assert gbp_cost == 10_000 * 15 / 10_000
    assert marked == (10_000 - cost) / 100 * 110


def test_agent_equity_ignores_legacy_holdings() -> None:
    assert agent_equity_gbp(50_000, 0) == 50_000
    assert agent_equity_gbp(50_000, -25) == 49_975


def test_missing_days_are_filled_in_order() -> None:
    start, end = date(2024, 6, 3), date(2024, 6, 7)
    # Mon 3, Tue 4, Wed 5, Thu 6, Fri 7. Tue and Thu are absent.
    missing = missing_dates(start, end, {date(2024, 6, 3), date(2024, 6, 5), date(2024, 6, 7)})
    assert missing == [date(2024, 6, 4), date(2024, 6, 6)]


def test_three_arms_share_start_capital_and_rules_matches_the_engine() -> None:
    start, end = date(2024, 6, 3), date(2024, 6, 5)
    dates = pd.bdate_range(start, end)
    frame = pd.DataFrame(
        {
            "date": dates,
            "open": [10.0, 10.0, 10.0],
            "high": [10.2, 10.2, 10.2],
            "low": [9.8, 9.8, 9.8],
            "close": [10.0, 10.1, 10.2],
            "volume": [1_000_000, 1_000_000, 1_000_000],
        }
    )
    config = _config()
    config["initial_cash"] = 10_000.0
    rows = build_snapshots(
        start=start,
        end=end,
        capital=10_000.0,
        index_prices_gbp={date(2024, 6, 3): 100.0, date(2024, 6, 5): 102.0},
        index_currency="GBP",
        slippage_bps=15,
        fx_round_trip_pct=0.30,
        rules_config=config,
        rules_bars={"AAA": frame},
        rules_currencies={"AAA": "GBP"},
    )
    by_arm: dict[str, list] = {}
    for row in rows:
        by_arm.setdefault(row["arm"], []).append(row)
    assert set(by_arm) == {"index", "rules", "agent"}
    assert {row["start_capital_gbp"] for row in rows} == {10_000.0}
    engine = BacktestEngine(config).run(
        {"AAA": frame},
        currencies={"AAA": "GBP"},
        start=start,
        end=end,
    )
    rules_last = by_arm["rules"][-1]["equity_gbp"]
    assert rules_last == engine["equity_curve"][-1][1]
    # Tuesday has no index print; the previous close is carried across one weekday.
    index_days = [row["as_of_date"] for row in by_arm["index"]]
    assert date(2024, 6, 4) in index_days
    assert all(row["equity_gbp"] == 10_000.0 for row in by_arm["agent"])
    report = arm_report(rows)
    assert report["agent"]["net_return_pct"] == 0
    assert report["rules"]["max_drawdown_pct"] is not None


def test_long_index_gap_is_not_invented() -> None:
    rows = build_snapshots(
        start=date(2024, 6, 3),
        end=date(2024, 6, 14),
        capital=1_000.0,
        index_prices_gbp={date(2024, 6, 3): 50.0},
        index_currency="GBP",
        slippage_bps=0,
        fx_round_trip_pct=0,
        rules_config=_config(),
        rules_bars={},
    )
    index_days = [row["as_of_date"] for row in rows if row["arm"] == "index"]
    assert date(2024, 6, 14) not in index_days


def test_job_stays_off_without_a_start_date_and_refuses_a_split_benchmark() -> None:
    class Off:
        arms_enabled = False

    assert snapshot_status(Off())["status"] == "disabled"

    class Unstarted:
        arms_enabled = True
        arms_start_date = None
        arms_initial_capital_gbp = None

    assert snapshot_status(Unstarted())["status"] == "not_started"

    class Split:
        arms_enabled = True
        arms_start_date = date(2026, 9, 28)
        arms_initial_capital_gbp = 50_000.0
        benchmark_ticker = "^GSPC"
        arms_index_ticker = "^SP500TR"

    assert snapshot_status(Split())["status"] == "benchmark_mismatch"


def test_snapshots_persist_once(orchestrator_db_session) -> None:
    rows = build_snapshots(
        start=date(2024, 6, 3),
        end=date(2024, 6, 4),
        capital=1_000.0,
        index_prices_gbp={date(2024, 6, 3): 10.0, date(2024, 6, 4): 11.0},
        index_currency="GBP",
        slippage_bps=0,
        fx_round_trip_pct=0,
        rules_config=_config(),
        rules_bars={},
    )
    session = orchestrator_db_session
    assert persist_snapshots(session, rows) == len(rows)
    assert persist_snapshots(session, rows) == 0
    assert session.query(ArmSnapshot).count() == len(rows)


def test_one_weekday_window_still_emits_rules() -> None:
    day = date(2024, 6, 3)
    frame = pd.DataFrame(
        {
            "date": pd.bdate_range(day, periods=3),
            "open": [10.0, 10.0, 10.0],
            "high": [10.2, 10.2, 10.2],
            "low": [9.8, 9.8, 9.8],
            "close": [10.0, 10.1, 10.2],
            "volume": [1_000_000, 1_000_000, 1_000_000],
        }
    )
    rows = build_snapshots(
        start=day,
        end=day,
        capital=10_000.0,
        index_prices_gbp={day: 100.0},
        index_currency="GBP",
        slippage_bps=15,
        fx_round_trip_pct=0.30,
        rules_config=_config(),
        rules_bars={"AAA": frame},
        rules_currencies={"AAA": "GBP"},
    )
    arms = {row["arm"] for row in rows if row["as_of_date"] == day}
    assert arms == {"index", "rules", "agent"}


def test_rules_costs_are_to_date_not_the_whole_window(monkeypatch) -> None:
    from src.agents.arms import tracker as tracker_mod

    class _FakeEngine:
        def run(self, *_args, **_kwargs):
            return {
                "equity_curve": [
                    ("2024-06-03", 10_000.0),
                    ("2024-06-04", 9_980.0),
                    ("2024-06-05", 9_950.0),
                ],
                "trades": [
                    {
                        "timestamp": "2024-06-04T00:00:00",
                        "side": "BUY",
                        "pnl_gbp": None,
                        "fx_fee_gbp": 1.0,
                        "slippage_gbp": 1.0,
                    },
                    {
                        "timestamp": "2024-06-05T00:00:00",
                        "side": "SELL",
                        "pnl_gbp": -20.0,
                        "fx_fee_gbp": 2.0,
                        "slippage_gbp": 2.0,
                    },
                ],
            }

    monkeypatch.setattr(tracker_mod, "rules_engine", lambda _config: _FakeEngine())
    rows = build_snapshots(
        start=date(2024, 6, 3),
        end=date(2024, 6, 5),
        capital=10_000.0,
        index_prices_gbp={
            date(2024, 6, 3): 100.0,
            date(2024, 6, 4): 101.0,
            date(2024, 6, 5): 102.0,
        },
        index_currency="GBP",
        slippage_bps=0,
        fx_round_trip_pct=0,
        rules_config=_config(),
        rules_bars={"AAA": object()},
    )
    rules = {row["as_of_date"]: row for row in rows if row["arm"] == "rules"}
    assert rules[date(2024, 6, 3)]["modelled_cost_gbp"] == 0.0
    assert rules[date(2024, 6, 4)]["modelled_cost_gbp"] == 2.0
    assert rules[date(2024, 6, 5)]["closed_pnl_gbp"] == [-20.0]
