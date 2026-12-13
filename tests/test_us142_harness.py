"""US-14.2 harness: warm-up, identity, coverage, P4, sizing, failures, EODHD."""

from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.agents.arms.policy import Book, Holding, RankView, RulesPolicy
from src.backtesting.coverage import (
    FAILURE_CHECK_AFTER,
    SCENARIO_WINDOWS,
    assemble_bar_frames,
    build_coverage_report,
    coverage_ratios,
    failure_bar_status,
    symbols_from_frames,
)
from src.agents.ranking.features import MIN_BARS, FeatureRow
from src.agents.ranking.rank import score_feature_rows
from src.backtesting.decision import (
    REQUIRED_WINDOWS,
    exposure_matched_returns,
    gate_from_run,
    matched_index_cagr_pct,
    rules_arm_decision,
)
from src.backtesting.engine import BacktestEngine
from src.backtesting.eodhd import (
    _assemble,
    _check_eodhd_url,
    clear_name_cache,
    fetch_confirmed_bars,
    load_confirmed_caches,
    request_symbol,
    rows_to_fetch,
)
from src.backtesting.evidence import (
    assert_no_supplied_scenarios,
    continuing_failure_bars,
    evidence_record,
    run_evidence,
)
from src.backtesting.io import prepare_ohlcv
from src.backtesting.leavers import classify_leave_metadata, kind_from_filing_text, leave_record
from src.agents.research.sec_search import parse_browse_atom
from src.backtesting.sic import (
    SIC_PATH,
    SicRow,
    apply_fdic_bank,
    build_sic_rows,
    confirm_member,
    confirm_span,
    industry_labels,
    label_on,
    matching_display_ciks,
    names_match,
    reference_appendix,
    share_rename_cik,
    sic_group,
)
from src.backtesting.identity import IdentityMap, IdentityRow, load_identity
from src.backtesting.io import WARMUP_TRADING_DAYS, load_bars, warmup_origin
from src.backtesting.panel import symbol_from_frame
from src.backtesting.sensitivity import sensitivity_grid
from src.backtesting.store import (
    load_fx_table,
    load_sp500_membership,
    missing_member_industries,
    require_point_in_time,
)
from src.backtesting.walk_forward import run_walk_forward, slice_bars_for_fold
from src.data.models import Base, FxRate, IndexMembership
from src.backtesting.universe import MembershipBook, MembershipSpan


RENAMES = (
    "WLTW", "VIAC", "DISCA", "DISCK", "BLL", "FB", "ANTM", "NLOK", "PKI", "FISV",
    "RE", "ABC", "CDAY", "PEAK", "FLT", "PARA", "FI", "MMC", "BK",
)


def test_identity_csv_seeds_the_nineteen_renames_and_the_confirmed_codes() -> None:
    identity = load_identity()
    renames = [row for row in identity.rows if row.kind == "rename"]
    assert [row.old_ticker for row in renames] == list(RENAMES)
    assert all(row.source == "to_confirm" or row.source.startswith("https://") for row in renames)
    fb = identity.confirmed_on("FB", date(2022, 6, 8))
    assert fb is not None and fb.eodhd_code == "FB_old" and fb.eodhd_name == "Facebook Inc"
    info = identity.confirmed_on("INFO", date(2022, 3, 1))
    assert info is not None and info.eodhd_code == "INFO_old1" and info.eodhd_name == "Ihs Markit Ltd"
    para = identity.confirmed_on("PARA", date(2024, 1, 2))
    assert para is not None and para.eodhd_code == "PARA_old1" and para.eodhd_name == "Paramount Global Class B"
    everest = identity.confirmed_on("RE", date(2023, 7, 7))
    assert everest is not None and everest.eodhd_code == "EG" and everest.eodhd_name == "Everest Group Ltd"
    ceridian = identity.confirmed_on("CDAY", date(2024, 1, 2))
    assert ceridian is not None and ceridian.eodhd_code == "DAY" and ceridian.eodhd_name == "Dayforce Inc."
    assert identity.confirmed_on("FISV", date(2023, 6, 6)).eodhd_code == "FISV_old"  # type: ignore[union-attr]
    assert identity.confirmed_on("FI", date(2024, 6, 3)).eodhd_code == "FI"  # type: ignore[union-attr]
    assert identity.confirmed_on("FISV", date(2026, 1, 2)).eodhd_code == "FISV"  # type: ignore[union-attr]
    assert all(row.eodhd_code not in {"FB_old1", "PARA_old"} for row in identity.rows)
    assert identity.successor_on("FB", date(2022, 6, 9)) == "META"
    assert identity.mapping_on("META", date(2024, 1, 2)) is not None
    assert identity.mapping_on("META", date(2024, 1, 2)).source == "eodhd_symbol_list"  # type: ignore[union-attr]
    assert identity.failure("SBNY") is not None
    sivb = identity.failure("SIVB")
    assert sivb is not None and sivb.halt_date == date(2023, 3, 10)
    assert sivb.source == "to_confirm" or sivb.source.startswith("https://")
    frc = identity.failure("FRC")
    assert frc is not None and frc.halt_date == date(2023, 5, 1)
    assert frc.source == "to_confirm" or "59017" in frc.source
    sbny = identity.failure("SBNY")
    assert sbny is not None and (sbny.source == "to_confirm" or "57053" in sbny.source)


def test_warmup_keeps_history_before_the_decision_date(tmp_path: Path) -> None:
    start = datetime(2024, 6, 3)
    early = start - timedelta(days=10)
    too_old = start - timedelta(days=500)
    frame = pd.DataFrame(
        {
            "date": [too_old, early, start],
            "open": [1, 2, 3],
            "high": [1, 2, 3],
            "low": [1, 2, 3],
            "close": [1, 2, 3],
            "volume": [1, 1, 1],
        }
    )
    frame.to_csv(tmp_path / "AAA.csv", index=False)
    loaded = load_bars(["AAA"], start, start, data_dir=tmp_path)
    assert list(loaded["AAA"]["close"]) == [2, 3]
    assert warmup_origin(start, 0) == start


def test_fold_slice_includes_warmup_but_decisions_can_start_later() -> None:
    start = pd.Timestamp("2024-06-03")
    dates = pd.bdate_range(start - pd.Timedelta(days=400), periods=300)
    frame = pd.DataFrame({"date": dates, "close": range(len(dates))})
    origin = warmup_origin(datetime(2024, 6, 3), WARMUP_TRADING_DAYS)
    sliced = slice_bars_for_fold({"AAA": frame}, ["AAA"], "2024-06-03", "2024-06-28")
    assert sliced["AAA"]["date"].min() <= pd.Timestamp(origin)
    assert sliced["AAA"]["date"].min() < pd.Timestamp("2024-06-03")
    config = {"universe": "point_in_time", "seed": 1}
    with pytest.raises(SystemExit, match="SP500 membership"):
        run_walk_forward(config, ["AAA"], [])


def test_point_in_time_refuses_priced_names() -> None:
    result = BacktestEngine({"universe": "point_in_time", "initial_cash": 1000}).run({"AAA": _frame("2024-01-02", 5)})
    assert result["error"] == "point_in_time_membership_required"
    with pytest.raises(SystemExit, match="priced names"):
        require_point_in_time(MembershipBook([]), {}, benchmark_present=False, coverage_only=False)


def test_membership_and_fx_come_from_the_tables() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(IndexMembership(index_name="SP500", ticker="AAA", joined=date(2020, 1, 2), left=None))
    session.add(IndexMembership(index_name="FTSE350", ticker="BBB", joined=date(2020, 1, 2), left=None))
    session.add(FxRate(rate_date=date(2020, 1, 2), pair="USD", rate=0.8))
    session.commit()
    book = load_sp500_membership(session)
    assert book.members_on(date(2020, 1, 2)) == {"AAA"}
    assert load_fx_table(session)[date(2020, 1, 2)]["USD"] == 0.8
    session.close()


def test_rename_does_not_trade_and_failure_exits_at_the_post_halt_print() -> None:
    identity = IdentityMap(
        [
            IdentityRow("FB", date(2020, 1, 2), date(2022, 6, 9), "FB_old", "Facebook Inc", "confirmed", "to_confirm", "FB", "META", date(2022, 6, 9), "rename", None),
            IdentityRow("META", date(2022, 6, 9), None, "META", "Meta Platforms Inc.", "confirmed", "eodhd_symbol_list", "", "", None, "", None),
            IdentityRow("SIVB", date(2020, 1, 2), date(2023, 3, 15), "SIVB", "SVB Financial Group", "confirmed", "to_confirm", "", "", None, "failed", date(2023, 3, 10)),
        ]
    )
    engine = BacktestEngine({"initial_cash": 10_000, "slippage_bps": 0, "fx_round_trip_pct": 0})
    engine.broker.execute(datetime(2022, 6, 1), "FB", "BUY", 10, 20.0, charge_fx=False)
    engine._identity = identity
    meta = {"FB": {"entry_native": 20.0, "invalidation": 10.0, "entry_date": date(2022, 6, 1), "hold": 20}}
    engine._apply_renames(date(2022, 6, 9), meta)
    assert "META" in engine.broker.positions
    assert "FB" not in engine.broker.positions
    assert len(engine.broker.fills) == 1
    assert meta["META"]["hold"] == 20

    many = IdentityMap(
        [
            IdentityRow("DISCA", date(2020, 1, 2), date(2022, 4, 11), "DISCA", "Discovery A", "confirmed", "x", "DISCA", "WBD", date(2022, 4, 11), "rename", None),
            IdentityRow("DISCK", date(2020, 1, 2), date(2022, 4, 11), "DISCK", "Discovery C", "confirmed", "x", "DISCK", "WBD", date(2022, 4, 11), "rename", None),
        ]
    )
    both = BacktestEngine({"initial_cash": 10_000, "slippage_bps": 0, "fx_round_trip_pct": 0})
    both.broker.execute(datetime(2022, 4, 1), "DISCA", "BUY", 10, 20.0, charge_fx=False)
    both.broker.execute(datetime(2022, 4, 1), "DISCK", "BUY", 4, 25.0, charge_fx=False)
    both._identity = many
    classes = {
        "DISCA": {"entry_native": 20.0, "invalidation": 10.0, "entry_date": date(2022, 4, 1), "hold": 8},
        "DISCK": {"entry_native": 25.0, "invalidation": 12.0, "entry_date": date(2022, 4, 1), "hold": 8},
    }
    both._apply_renames(date(2022, 4, 11), classes)
    assert set(both.broker.positions) == {"WBD"}
    assert both.broker.positions["WBD"].quantity == pytest.approx(14)
    assert both.broker.positions["WBD"].cost_basis == pytest.approx(300)
    assert len(both.broker.fills) == 2
    assert classes["WBD"]["entry_native"] == 20.0

    halt_before = date(2023, 3, 9)
    halt_after = date(2023, 3, 13)
    series = symbol_from_frame(
        "SIVB",
        pd.DataFrame(
            {
                "date": [pd.Timestamp(halt_before), pd.Timestamp(halt_after)],
                "open": [40.0, 3.0],
                "high": [40.0, 9.0],
                "low": [40.0, 3.0],
                "close": [40.0, 9.0],
                "volume": [1_000_000, 1_000_000],
            }
        ),
        currency="GBP",
        industry=None,
        sma_days=2,
    )
    engine.broker.execute(datetime(2023, 3, 1), "SIVB", "BUY", 5, 40.0, charge_fx=False)
    cash_after_buy = engine.broker.cash
    engine._exit_failures(date(2023, 3, 13), {"SIVB": series}, {}, {})
    assert "SIVB" not in engine.broker.positions
    assert engine.broker.fills[-1].price == pytest.approx(3.0)
    assert engine._reasons[-1] == "failure"

    engine.broker.execute(datetime(2023, 3, 1), "SIVB", "BUY", 5, 40.0, charge_fx=False)
    cash = engine.broker.cash
    only_before = symbol_from_frame(
        "SIVB",
        pd.DataFrame(
            {
                "date": [pd.Timestamp(halt_before)],
                "open": [40.0],
                "high": [40.0],
                "low": [40.0],
                "close": [40.0],
                "volume": [1_000_000],
            }
        ),
        currency="GBP",
        industry=None,
        sma_days=1,
    )
    engine._exit_failures(date(2023, 3, 13), {"SIVB": only_before}, {}, {})
    assert "SIVB" not in engine.broker.positions
    assert engine.broker.fills[-1].price == 0.0
    assert engine.broker.cash == pytest.approx(cash)
    assert cash_after_buy > 0


def test_rank_exit_uses_the_buffer_and_the_grid_uses_2n() -> None:
    policy = RulesPolicy(rank_n=12, min_hold=10, exit_rank_mult=2, min_position_pct=1, max_position_pct=50, cash_floor_pct=10)
    bars = {"AAA": {"close": 20.0, "sma": 10.0, "ten_week_low": 10.0, "vol_60": 0.2, "atr14": 1.0, "returns_60": [0.01] * 60}}
    holding = Holding("AAA", 1, 20, date(2024, 1, 2), 20, 10.0, 20.0)
    book = Book(holdings={"AAA": holding}, members={"AAA"}, equity=1000, rebalance_due=False)
    inside = [order.reason for order in policy.decide(date(2024, 6, 3), [RankView("AAA", 13)], book, bars)]
    assert "rank_exit" not in inside
    outside = [order.reason for order in policy.decide(date(2024, 6, 3), [RankView("AAA", 25)], book, bars)]
    assert outside == ["rank_exit"]
    cells = sensitivity_grid(exit_rank_mult=2)
    assert {cell["rank_n"]: cell["exit_rank"] for cell in cells} == {8: 16, 12: 24, 15: 30}
    assert all(cell["exit_rank"] == 2 * cell["rank_n"] for cell in cells)


def test_fisv_rename_cycle_does_not_recurse() -> None:
    identity = load_identity()
    chain = identity.history_chain("FISV")
    assert [row.ticker for row in chain].count("FISV") == 2
    assert any(row.ticker == "FI" for row in chain)
    assert len(chain) == 3
    assert assemble_bar_frames({}, identity) == {}


def test_warmup_leaves_the_first_decision_rankable() -> None:
    start = datetime(2024, 6, 3)
    origin = warmup_origin(start)
    weekdays = pd.bdate_range(origin, start, inclusive="left")
    # A complete cache still has a rankable row after a year of exchange holidays.
    assert len(weekdays) - 12 >= MIN_BARS - 1
    assert WARMUP_TRADING_DAYS > 252


def test_failure_wait_is_not_sold_as_a_leaver() -> None:
    identity = IdentityMap(
        [IdentityRow("SIVB", date(2023, 3, 1), date(2023, 3, 11), "SIVB", "SVB Financial Group", "confirmed", "to_confirm", "", "", None, "failed", date(2023, 3, 10))]
    )
    engine = BacktestEngine({"initial_cash": 10_000, "slippage_bps": 0, "fx_round_trip_pct": 0})
    engine._identity = identity
    engine.broker.execute(datetime(2023, 3, 1), "SIVB", "BUY", 5, 40.0, charge_fx=False)
    assert engine._waiting_for_failure_print("SIVB", date(2023, 3, 11))
    assert not engine._waiting_for_failure_print("SIVB", date(2023, 3, 10))


def test_matched_index_cagr_uses_the_previous_close_fraction() -> None:
    # The first move is scaled by the opening cash weight, which is zero.
    assert matched_index_cagr_pct([0.0, 1.0], [100.0, 110.0]) == 0.0
    assert matched_index_cagr_pct([1.0], [100.0]) is None
    # A holiday with no index print is skipped. It does not void the series.
    assert matched_index_cagr_pct([0.0, 0.5, 1.0], [100.0, None, 110.0]) == 0.0
    windows = {"bull": 0.99, "bear": 0.99, "sideways": 0.99}
    folds = {"2024": 0.99}
    waiting = gate_from_run(
        coverage_ratio=0.99,
        window_coverage=windows,
        fold_coverage=folds,
        cagr_pct=5.0,
        max_drawdown_pct=10.0,
        scenario_returns_pct=None,
        matched_index_cagr_pct=1.0,
    )
    assert waiting["decision"] == "defer"
    assert waiting["reasons"] == ["scenario_returns_missing"]
    ready = gate_from_run(
        coverage_ratio=0.99,
        window_coverage=windows,
        fold_coverage=folds,
        cagr_pct=5.0,
        max_drawdown_pct=10.0,
        scenario_returns_pct=[1.0, -1.0, 2.0],
        matched_index_cagr_pct=4.0,
    )
    assert ready["decision"] == "go"


def test_industry_is_required_only_inside_the_warmup_window() -> None:
    book = MembershipBook([
        MembershipSpan("SP500", "AAPL", date(2020, 1, 2), None),
        MembershipSpan("SP500", "SIVB", date(2010, 1, 4), date(2010, 6, 1)),
    ])
    labels = {"AAPL": "357"}
    # SIVB left before the warm-up origin, so it is not in scope.
    assert missing_member_industries(book, labels, start=date(2010, 12, 7), end=date(2012, 1, 31)) == []
    assert missing_member_industries(book, labels, start=date(2010, 1, 4), end=date(2010, 6, 30)) == ["SIVB"]


def test_config_cannot_supply_scenario_returns() -> None:
    with pytest.raises(ValueError, match="scenario_returns_pct"):
        assert_no_supplied_scenarios({"scenario_returns_pct": [1.0, 2.0, 3.0]})
    calls: list[str] = []

    def run_window(window: dict) -> dict:
        calls.append(str(window.get("start_date")))
        return {"metrics": {"cagr_pct": 5.0, "max_drawdown_pct": 10.0, "matched_index_cagr_pct": 4.0}}

    outcome = run_evidence(
        {"start_date": "2012-01-01", "end_date": "2012-12-31", "exit_rank_mult": 2},
        [
            ("bull", {"start_date": "bull"}),
            ("bear", {"start_date": "bear"}),
            ("sideways", {"start_date": "sideways"}),
        ],
        run_window=run_window,
        run_folds=lambda _window: [],
        coverage_ratio=0.99,
        window_coverage={"bull": 0.99, "bear": 0.99, "sideways": 0.99},
        fold_coverage={"2012": 0.99},
        failure_bars=continuing_failure_bars(),
    )
    assert outcome["gate"]["decision"] == "go"
    assert calls[0] == "2012-01-01"
    assert calls[1:4] == ["bull", "bear", "sideways"]
    assert len(calls) == 1 + 3 + 18


def test_sic_label_is_the_three_digit_group_and_renames_share_a_cik() -> None:
    assert sic_group("7372") == "737"
    assert names_match("Meta Platforms, Inc.", "Meta Platforms Inc")
    assert names_match("Ball Corporation", "BALL Corp")
    assert names_match("DTE Energy Co", "DTE Energy Company")
    assert not names_match("Signature Bank", "Signature Bank Corp")
    assert not names_match("Signature Bank", "Signature Bank Corp of Colorado")
    resolved = {
        "META": {"status": "confirmed", "cik": "1326801", "sic": "7370", "sic_description": "Services-Computer Programming, Data Processing, Etc.", "entity_name": "Meta Platforms, Inc."},
    }
    share_rename_cik(resolved, [("FB", "META")])
    assert resolved["FB"]["cik"] == "1326801"
    spans = [
        MembershipSpan("SP500", "FB", date(2013, 12, 23), date(2022, 6, 9)),
        MembershipSpan("SP500", "ZZZ", date(2012, 1, 3), date(2014, 1, 2)),
    ]
    rows = build_sic_rows(spans, resolved=resolved, retrieved_at="2026-09-29")
    labels = industry_labels(
        [
            SicRow(
                row["ticker"],
                date.fromisoformat(row["valid_from"]),
                date.fromisoformat(row["valid_to"]) if row["valid_to"] else None,
                row["cik"],
                row["sic"],
                row["sic_description"],
                row["entity_name"],
                row["source_url"],
                row["retrieved_at"],
                row["status"],
            )
            for row in rows
        ]
    )
    assert labels == {"FB": "737"}
    assert rows[1]["status"] == "to_confirm"
    assert rows[1]["sic"] == ""


def test_filing_text_classifies_one_kind_or_none() -> None:
    assert kind_from_filing_text("The company changed its name to Example plc.") == "rename"
    assert kind_from_filing_text("The FDIC was appointed as receiver.") == "failed"
    assert kind_from_filing_text(
        "The Federal Deposit Insurance Corporation was appointed as receiver."
    ) == "failed"
    assert kind_from_filing_text(
        "Merger Sub merged with and into the Company, with the Company surviving as a wholly owned subsidiary of Parent."
    ) == "acquired"
    assert kind_from_filing_text(
        "Merger Sub merged with and into IHS Markit, a wholly owned subsidiary of S&P Global.",
        registrant="IHS Markit Ltd.",
    ) == "acquired"
    assert kind_from_filing_text(
        "Wireless merged with and into T-Mobile USA.",
        registrant="T-Mobile US, Inc.",
    ) is None
    assert kind_from_filing_text(
        "The escrow issuer merged with and into the Company. " + ("other " * 80) + "a wholly owned subsidiary of the buyer."
    ) is None
    assert kind_from_filing_text("The ticker was removed from the index.") is None


def test_leave_without_an_https_source_stays_unconfirmed() -> None:
    span = MembershipSpan("SP500", "SIVB", date(2012, 1, 3), date(2023, 3, 15))
    assert leave_record(span, kind="failed", source="to_confirm")["kind"] == "to_confirm"
    filed = leave_record(span, kind="failed", source="https://www.sec.gov/Archives/edgar/data/719739/example.htm")
    assert filed["kind"] == "failed"
    assert filed["source"].startswith("https://")


def test_sic_confirmation_uses_a_fake_submissions_record() -> None:
    current = confirm_member(
        in_company_tickers=True,
        cik="320193",
        submissions={"name": "Apple Inc.", "sic": "3571", "sicDescription": "Electronic Computers"},
        candidate_name="",
    )
    assert current["status"] == "confirmed" and sic_group(current["sic"]) == "357"
    leaver = confirm_member(
        in_company_tickers=False,
        cik="719739",
        submissions={"name": "SVB FINANCIAL GROUP", "sic": "6022", "sicDescription": "State Commercial Banks"},
        candidate_name="SVB Financial Group",
    )
    assert leaver["status"] == "confirmed"
    no_code = confirm_member(
        in_company_tickers=False,
        cik="1132979",
        submissions={"name": "FIRST REPUBLIC BANK", "sic": "", "sicDescription": ""},
        candidate_name="First Republic Bank",
    )
    assert no_code["status"] == "to_confirm" and no_code.get("cik") == "1132979"
    assert "sic" not in no_code
    wrong_bank = confirm_member(
        in_company_tickers=False,
        cik="1288784",
        submissions={"name": "Signature Bank Corp", "sic": "6022", "sicDescription": "State Commercial Banks"},
        candidate_name="Signature Bank",
    )
    assert wrong_bank == {"status": "to_confirm"}
    mismatch = confirm_member(
        in_company_tickers=False,
        cik="1",
        submissions={"name": "Other Holdings Inc", "sic": "6770", "sicDescription": "Blank Checks"},
        candidate_name="Signature Bank",
    )
    assert mismatch == {"status": "to_confirm"}
    assert "sic" not in mismatch


def test_edgar_name_hits_are_parsed_without_a_network_call() -> None:
    atom = """<?xml version="1.0"?>
      <feed xmlns="http://www.w3.org/2005/Atom">
        <company-info>
          <cik>0000320193</cik>
          <conformed-name>Apple Inc.</conformed-name>
        </company-info>
      </feed>"""
    assert parse_browse_atom(atom) == [{"cik": "320193", "name": "Apple Inc."}]
    hits = [
        ("9389", "BALL Corp  (BALL)  (CIK 0000009389)"),
        ("1137138", "FIRST REPUBLIC BANK MORT PAS THR CER SER 2000-FRB2 TRUST  (CIK 0001137138)"),
    ]
    assert matching_display_ciks(hits, "Ball Corporation") == {"9389"}
    assert matching_display_ciks(hits, "First Republic Bank") == set()


def test_flagged_sic_is_listed_and_not_replaced() -> None:
    flagged = SicRow(
        "AAA", date(2012, 1, 3), None, "1", "6770", "Blank Checks", "Aaa Inc",
        "https://data.sec.gov/submissions/CIK0000000001.json", "2026-09-29", "confirmed",
    )
    missing = SicRow("BBB", date(2012, 1, 3), None, "", "", "", "", "", "2026-09-29", "to_confirm")
    report = reference_appendix(
        identity_rows=[],
        leaver_rows=[{"ticker": "BBB", "left": "2014-01-02", "kind": "to_confirm", "source": "to_confirm"}],
        sic_rows=[flagged, missing],
        in_scope={"AAA", "BBB"},
        digest="abc",
    )
    assert report["sic_sha256"] == "abc"
    assert report["sic_flagged"] == [{"ticker": "AAA", "sic": "6770", "entity_name": "Aaa Inc", "status": "confirmed"}]
    assert report["sic_unconfirmed"] == ["BBB"]
    assert report["leavers_to_confirm"][0]["ticker"] == "BBB"


def test_eodhd_opener_rejects_a_non_https_host() -> None:
    assert _check_eodhd_url("https://eodhd.com/api/eod/AAPL.US").startswith("https://eodhd.com/")
    with pytest.raises(ValueError):
        _check_eodhd_url("http://eodhd.com/api/eod/AAPL.US")
    with pytest.raises(ValueError):
        _check_eodhd_url("https://example.com/api/eod/AAPL.US")


def test_exposure_matched_return_uses_previous_close_and_no_costs() -> None:
    # Fractions at each close. The first move is scaled by 0 because the book starts in cash.
    matched = exposure_matched_returns([0.5, 0.25], [0.0, 0.10])
    assert matched == pytest.approx([0.0, 0.05])


def test_unconfirmed_mapping_is_unpriced_and_a_wrong_code_is_not_covered() -> None:
    day = date(2024, 6, 3)
    bars = {"FB": _frame("2024-06-03", 3), "FB_old": _frame("2024-06-03", 3)}
    unconfirmed = IdentityMap(
        [IdentityRow("FB", date(2024, 1, 1), None, "FB_old", "Facebook Inc", "to_confirm", "to_confirm", "", "", None, "", None)]
    )
    assembled = assemble_bar_frames(bars, unconfirmed)
    assert assembled == {}
    confirmed_wrong = IdentityMap(
        [IdentityRow("FB", date(2024, 1, 1), None, "FB_old", "Facebook Inc", "confirmed", "to_confirm", "", "", None, "", None)]
    )
    assembled = assemble_bar_frames({"FB": bars["FB"]}, confirmed_wrong)
    assert "FB" not in assembled
    book = MembershipBook([MembershipSpan("SP500", "FB", date(2024, 6, 3), None)])
    symbols = symbols_from_frames({"FB": bars["FB"]}, sma_days=2)
    report = build_coverage_report(
        membership=book,
        symbols=symbols,
        identity=unconfirmed,
        start=day,
        end=day,
        fx={day: {"USD": 0.8}},
    )
    assert report["overall"]["rankable_member_days"] == 0
    assert report["overall"]["unranked"][0]["name"] == "Facebook Inc"
    assert report["overall"]["unranked"][0]["reasons"]["mapping_unconfirmed"] == 1
    assert "cagr" not in json.dumps(report)
    assert report["failures"]["SBNY"]["bars"] == "no_bars"
    assert report["failures"]["SBNY"]["check_after"] == FAILURE_CHECK_AFTER.isoformat()


def test_spin_off_needs_an_explicit_first_trade_date() -> None:
    start = date(2024, 6, 3)
    end = date(2024, 6, 7)
    frame = _frame("2024-06-03", 5)
    symbols = {"AAA": symbol_from_frame("AAA", frame, currency="GBP", industry=None, sma_days=2)}
    book = MembershipBook([MembershipSpan("SP500", "AAA", start, None)])
    short_cache = IdentityMap(
        [IdentityRow("AAA", start, None, "AAA", "Old Name", "confirmed", "eodhd_symbol_list", "", "", None, "", None)]
    )
    missed = build_coverage_report(membership=book, symbols=symbols, identity=short_cache, start=start, end=end)
    assert missed["overall"]["coverage_ratio"] == 0.0
    assert missed["overall"]["spin_offs"] == []
    assert missed["overall"]["unranked"][0]["reasons"]["insufficient_history"] == 5
    listed = IdentityMap(
        [IdentityRow("AAA", start, None, "AAA", "New Spin Co", "confirmed", "eodhd_symbol_list", "", "", None, "", None, start)]
    )
    report = build_coverage_report(membership=book, symbols=symbols, identity=listed, start=start, end=end)
    assert report["overall"]["coverage_ratio"] == 1.0
    assert report["overall"]["spin_offs"][0]["ticker"] == "AAA"
    assert report["overall"]["unranked"] == []
    continuing = symbol_from_frame("SBNY", _frame("2023-03-01", 20), currency="GBP", industry=None, sma_days=2)
    stopped = symbol_from_frame("SIVB", _frame("2023-01-02", 10), currency="GBP", industry=None, sma_days=2)
    assert failure_bar_status(continuing)["bars"] == "continues"
    assert failure_bar_status(stopped)["bars"] == "stops"
    assert "close" not in failure_bar_status(continuing)


def test_eodhd_loader_fetches_only_a_confirmed_code_and_checks_the_name(tmp_path: Path) -> None:
    clear_name_cache()
    calls: list[str] = []

    class _Body:
        def __init__(self, payload: object) -> None:
            self.payload = payload

        def read(self) -> bytes:
            return json.dumps(self.payload).encode()

        def __enter__(self) -> "_Body":
            return self

        def __exit__(self, *exc: object) -> bool:
            return False

    def opener(url: str) -> _Body:
        calls.append(url)
        if "/eod/" in url:
            return _Body([{"date": "2024-01-02", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 10, "adjusted_close": 99}])
        if "/div/" in url:
            return _Body([{"date": "2024-01-02", "value": 0.25}])
        if "/splits/" in url:
            return _Body([{"date": "2024-01-02", "split": 2}])
        raise AssertionError(url)

    confirmed = IdentityRow("FB", date(2020, 1, 1), date(2022, 6, 9), "FB_old", "Facebook Inc", "confirmed", "to_confirm", "FB", "META", date(2022, 6, 9), "rename", None)
    path = fetch_confirmed_bars(
        confirmed,
        token="test-token",
        start=date(2024, 1, 1),
        end=date(2024, 1, 5),
        cache_dir=tmp_path,
        opener=opener,
        names={"FB_old": "Facebook Inc"},
    )
    assert path.name == "FB_old.csv"
    assert request_symbol("FB_old") == "FB_old.US"
    assert any("FB_old.US" in url for url in calls)
    assert not any("/eod/FB.US" in url for url in calls)
    cached = pd.read_csv(path)
    assert "adjusted_close" not in cached.columns
    assert cached.loc[0, "dividend"] == pytest.approx(0.25)
    assert (tmp_path / "FB_old.name").read_text().strip() == "Facebook Inc"
    loaded = load_confirmed_caches(IdentityMap([confirmed]), tmp_path, datetime(2024, 1, 1), datetime(2024, 1, 5))
    assert "FB_old" in loaded
    (tmp_path / "FB_old.name").write_text("Some Other Company\n")
    assert load_confirmed_caches(IdentityMap([confirmed]), tmp_path, datetime(2024, 1, 1), datetime(2024, 1, 5)) == {}

    calls.clear()
    pending = IdentityRow("FB", date(2020, 1, 1), None, "FB_old", "Facebook Inc", "to_confirm", "to_confirm", "", "", None, "", None)
    with pytest.raises(ValueError, match="not confirmed"):
        fetch_confirmed_bars(pending, token="test-token", start=date(2024, 1, 1), end=date(2024, 1, 5), cache_dir=tmp_path, opener=opener, names={"FB_old": "Facebook Inc"})
    assert calls == []
    assert rows_to_fetch(IdentityMap([pending])) == []
    with pytest.raises(ValueError, match="does not match"):
        fetch_confirmed_bars(confirmed, token="test-token", start=date(2024, 1, 1), end=date(2024, 1, 5), cache_dir=tmp_path, opener=opener, names={"FB_old": "ProShares Trust"})
    clear_name_cache()


def test_warmup_run_starts_in_cash_on_the_window_start() -> None:
    frame = _frame("2023-01-02", 40)
    start = frame["date"].iloc[20].date()
    end = frame["date"].iloc[-1].date()
    result = BacktestEngine({"initial_cash": 10_000, "slippage_bps": 0, "fx_round_trip_pct": 0, "rank_n": 1, "min_order_value_gbp": 1, "liquidity_floor_gbp": 1}).run(
        {"AAA": frame},
        industries={"AAA": "Widgets"},
        start=start,
        end=end,
    )
    assert result["equity_curve"][0][0] == start.isoformat()
    assert result["equity_curve"][0][1] == pytest.approx(10_000)


def _filing(form: str, period: date, name: str = "") -> dict[str, object]:
    return {"form": form, "report_date": period, "filing_date": period, "url": "https://www.sec.gov/example", "items": ""}


def test_closed_span_uses_the_historical_filer_not_todays_ticker() -> None:
    qwest = {
        "entity_name": "Qwest Communications International Inc",
        "former": [],
        "filings": [_filing("10-K", date(2005, 12, 31))],
        "sic": "4813",
        "sic_description": "Telephone Communications",
    }
    qnity = {
        "entity_name": "Qnity Electronics, Inc.",
        "former": [],
        "filings": [_filing("10-K", date(2025, 12, 31))],
        "sic": "3674",
        "sic_description": "Semiconductors",
    }
    closed = confirm_span(
        open_on_snapshot=False,
        index_names=["Qwest Communications International Inc"],
        ticker_cik="2058873",
        valid_from=date(2000, 7, 6),
        valid_to=date(2011, 4, 1),
        candidates={"1044200": qwest, "2058873": qnity},
    )
    assert closed["status"] == "confirmed"
    assert closed["cik"] == "1044200"
    assert closed["cik"] != "2058873"
    unnamed = confirm_span(
        open_on_snapshot=False,
        index_names=[],
        ticker_cik="2058873",
        valid_from=date(2000, 7, 6),
        valid_to=date(2011, 4, 1),
        candidates={"2058873": qnity},
    )
    assert unnamed == {"status": "to_confirm"}
    assert names_match("Paramount Global Class B", "Paramount Global")
    assert not names_match("Paramount Global Class B", "Paramount Skydance Corp")
    paramount = confirm_span(
        open_on_snapshot=False,
        index_names=["Paramount Global Class B"],
        ticker_cik="2041610",
        valid_from=date(2022, 2, 17),
        valid_to=date(2025, 8, 8),
        candidates={
            "813828": {
                "entity_name": "Paramount Global",
                "former": [],
                "filings": [_filing("10-K", date(2023, 12, 31))],
                "sic": "4833",
                "sic_description": "Television Broadcasting Stations",
            },
            "2041610": {
                "entity_name": "Paramount Skydance Corp",
                "former": [],
                "filings": [_filing("10-K", date(2025, 12, 31))],
                "sic": "4833",
                "sic_description": "Television Broadcasting Stations",
            },
        },
    )
    assert paramount["cik"] == "813828"
    assert paramount["cik"] != "2041610"
    assert names_match("The Walt Disney Company", "Walt Disney Co")
    assert names_match("The Bank of New York Mellon Corporation", "Bank of New York Mellon Corp")
    assert names_match("Gap Inc", "The Gap, Inc.")
    assert not names_match("Signature Bank", "Signature Bank Corp")
    disney_old = {
        "entity_name": "Walt Disney Co",
        "former": [],
        "filings": [_filing("10-K", date(2010, 10, 2))],
        "sic": "7990",
        "sic_description": "Services-Miscellaneous Amusement & Recreation",
    }
    disney_new = {
        "entity_name": "Walt Disney Co",
        "former": [],
        "filings": [_filing("10-K", date(2024, 9, 28))],
        "sic": "7990",
        "sic_description": "Services-Miscellaneous Amusement & Recreation",
    }
    opened = confirm_span(
        open_on_snapshot=True,
        index_names=["The Walt Disney Company"],
        ticker_cik="1744489",
        valid_from=date(1996, 1, 2),
        valid_to=None,
        candidates={"1001039": disney_old, "1744489": disney_new},
    )
    assert opened["status"] == "to_confirm"


def test_fdic_bank_applies_only_when_sec_did_not_confirm() -> None:
    record = {
        "name": "Signature Bank",
        "url": "https://banks.data.fdic.gov/bankfind-suite/bankfind/details/57053",
    }
    applied = apply_fdic_bank({"status": "to_confirm"}, record)
    assert applied["sic"] == "602"
    assert "57053" in applied["source_url"]
    kept = apply_fdic_bank(
        {"status": "confirmed", "cik": "1", "sic": "6022", "source_url": "https://data.sec.gov/submissions/CIK0000000001.json"},
        record,
    )
    assert kept["sic"] == "6022"
    assert apply_fdic_bank({"status": "to_confirm"}, None)["status"] == "to_confirm"


def test_leave_metadata_picks_one_kind() -> None:
    leave = date(2023, 3, 15)
    failed = classify_leave_metadata(
        leave=leave,
        filings=[{"form": "8-K", "filing_date": date(2023, 3, 10), "items": "1.03,5.02", "url": "https://www.sec.gov/Archives/edgar/data/1/eightk.htm"}],
        span_cik="1",
        same_day_joiner_cik=None,
    )
    assert failed == ("failed", "https://www.sec.gov/Archives/edgar/data/1/eightk.htm")
    rename = classify_leave_metadata(
        leave=leave,
        filings=[{"form": "10-K", "filing_date": date(2024, 2, 1), "items": "", "url": "https://www.sec.gov/Archives/edgar/data/1/tenk.htm"}],
        span_cik="9",
        same_day_joiner_cik="9",
    )
    assert rename[0] == "rename"
    ticker_change = classify_leave_metadata(
        leave=date(2026, 1, 14),
        filings=[{"form": "10-Q", "filing_date": date(2026, 8, 1), "items": "", "url": "https://www.sec.gov/Archives/edgar/data/1/tenq.htm"}],
        span_cik="62709",
        same_day_joiner_cik="62709",
    )
    assert ticker_change[0] == "rename"
    assert rename[1].startswith("https://data.sec.gov/submissions/")
    ambiguous = classify_leave_metadata(
        leave=leave,
        filings=[
            {"form": "8-K", "filing_date": date(2023, 3, 10), "items": "11.03", "url": "https://www.sec.gov/Archives/edgar/data/1/not.htm"},
            {"form": "10-Q", "filing_date": date(2023, 11, 1), "items": "", "url": "https://www.sec.gov/Archives/edgar/data/1/tenq.htm"},
        ],
        span_cik="1",
        same_day_joiner_cik=None,
    )
    assert ambiguous == ("demoted", "https://www.sec.gov/Archives/edgar/data/1/tenq.htm")
    both = classify_leave_metadata(
        leave=leave,
        filings=[
            {"form": "8-K", "filing_date": date(2023, 3, 10), "items": "1.03", "url": "https://www.sec.gov/Archives/edgar/data/1/eightk.htm"},
            {"form": "10-Q", "filing_date": date(2023, 11, 1), "items": "", "url": "https://www.sec.gov/Archives/edgar/data/1/tenq.htm"},
        ],
        span_cik="1",
        same_day_joiner_cik=None,
    )
    assert both == ("to_confirm", "to_confirm")


def test_missing_industry_is_unrankable_and_ranking_skips_it() -> None:
    day = date(2024, 6, 3)
    book = MembershipBook([MembershipSpan("SP500", "AAA", day, None)])
    symbols = symbols_from_frames({"AAA": _frame("2024-06-03", 3)}, sma_days=2)
    identity = IdentityMap(
        [IdentityRow("AAA", day, None, "AAA", "Aaa Inc", "confirmed", "eodhd_symbol_list", "", "", None, "", None)]
    )
    fx = {day: {"USD": 0.8}}
    missing = build_coverage_report(
        membership=book, symbols=symbols, identity=identity, start=day, end=day, fx=fx, industry_on=lambda _ticker, _day: ""
    )
    assert missing["overall"]["rankable_member_days"] == 0
    assert missing["overall"]["unranked"][0]["reasons"]["missing_industry"] == 1
    labelled = build_coverage_report(
        membership=book, symbols=symbols, identity=identity, start=day, end=day, fx=fx, industry_on=lambda _ticker, _day: "737"
    )
    reasons = labelled["overall"]["unranked"][0]["reasons"] if labelled["overall"]["unranked"] else {}
    assert "missing_industry" not in reasons
    blank = FeatureRow("AAA", None, mom_12_1=0.1, mom_6=0.1, trend=True, vol_60=0.2, liquidity_gbp=1_000_000)
    named = FeatureRow("BBB", "737", mom_12_1=0.2, mom_6=0.1, trend=True, vol_60=0.2, liquidity_gbp=1_000_000)
    scored = score_feature_rows([blank, named], as_of=day, liquidity_floor_gbp=1)
    assert blank.excluded_reason == "missing_industry"
    assert [item.ticker for item in scored.names if item.rank == 1] == ["BBB"]


def test_evidence_defers_when_a_scenario_has_no_return() -> None:
    def run_window(window: dict) -> dict:
        if window.get("start_date") == "bear":
            return {"metrics": {}}
        return {"metrics": {"cagr_pct": 5.0, "max_drawdown_pct": 10.0, "matched_index_cagr_pct": 4.0}}

    outcome = run_evidence(
        {"start_date": "2012-01-01", "end_date": "2012-12-31", "exit_rank_mult": 2},
        [("bull", {"start_date": "bull"}), ("bear", {"start_date": "bear"}), ("sideways", {"start_date": "sideways"})],
        run_window=run_window,
        run_folds=lambda _window: [],
        coverage_ratio=0.99,
        window_coverage={"bull": 0.99, "bear": 0.99, "sideways": 0.99},
        fold_coverage={"2012": 0.99},
        failure_bars=continuing_failure_bars(),
    )
    assert outcome["gate"]["decision"] == "defer"
    assert outcome["gate"]["reasons"] == ["scenario_return_missing"]


def test_eodhd_split_ratio_adjusts_the_earlier_close() -> None:
    frame = _assemble(
        [
            {"date": "2024-06-03", "open": 400, "high": 400, "low": 400, "close": 400, "volume": 100},
            {"date": "2024-06-04", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 400},
        ],
        [{"date": "2024-06-03", "value": "1.5"}],
        [{"date": "2024-06-04", "split": "4.000000/1.000000"}],
    )
    assert frame.loc[1, "stock_splits"] == pytest.approx(4.0)
    assert frame.loc[0, "dividend"] == pytest.approx(1.5)
    prepared, _currency = prepare_ohlcv(frame, "USD")
    assert prepared.loc[0, "close"] == pytest.approx(100.0)
    assert prepared.loc[1, "close"] == pytest.approx(100.0)


def test_empty_coverage_window_stays_in_the_gate() -> None:
    assert REQUIRED_WINDOWS == tuple(SCENARIO_WINDOWS)
    report = {
        "windows": {
            "bull": {"member_days": 0, "coverage_ratio": None},
            "bear": {"member_days": 10, "coverage_ratio": 0.99},
            "sideways": {"member_days": 10, "coverage_ratio": 0.99},
        },
        "folds": [
            {"year": 2022, "member_days": 0, "coverage_ratio": None},
            {"year": 2023, "member_days": 10, "coverage_ratio": 0.99},
        ],
    }
    windows, folds = coverage_ratios(report)
    assert windows["bull"] is None
    assert folds["2022"] is None
    deferred = rules_arm_decision(
        indexes_present={"SP500"},
        coverage_ratio=0.99,
        window_coverage=windows,
        fold_coverage=folds,
        cagr_pct=12.0,
        max_drawdown_pct=10.0,
        scenario_returns_pct=[5.0, 5.0, 5.0],
        matched_index_cagr_pct=1.0,
    )
    assert deferred["decision"] == "defer"
    assert "coverage_below_98" in deferred["reasons"]
    dropped = rules_arm_decision(
        indexes_present={"SP500"},
        coverage_ratio=0.99,
        window_coverage={"bear": 0.99, "sideways": 0.99},
        fold_coverage={"2023": 0.99},
        cagr_pct=12.0,
        max_drawdown_pct=10.0,
        scenario_returns_pct=[5.0, 5.0, 5.0],
        matched_index_cagr_pct=1.0,
    )
    assert dropped["decision"] == "defer"
    assert "coverage_windows_missing" in dropped["reasons"]


def test_failed_name_bars_block_a_go_and_the_record_keeps_every_leg() -> None:
    def run_window(window: dict) -> dict:
        return {
            "metrics": {"cagr_pct": 5.0, "max_drawdown_pct": 10.0, "matched_index_cagr_pct": 4.0},
            "coverage": {"coverage_ratio": 0.99},
        }

    stopped = dict(continuing_failure_bars())
    stopped["SIVB"] = "stops"
    outcome = run_evidence(
        {"start_date": "2012-01-01", "end_date": "2012-12-31", "exit_rank_mult": 2},
        [("bull", {"start_date": "bull"}), ("bear", {"start_date": "bear"}), ("sideways", {"start_date": "sideways"})],
        run_window=run_window,
        run_folds=lambda _window: [{"fold_id": 0, "test_start": "2012-01-01", "test_end": "2012-12-31", "metrics": {"cagr_pct": 5.0}}],
        coverage_ratio=0.99,
        window_coverage={"bull": 0.99, "bear": 0.99, "sideways": 0.99},
        fold_coverage={"2012": 0.99},
        failure_bars=stopped,
    )
    assert outcome["gate"]["decision"] == "defer"
    assert "failed_name_bars_incomplete" in outcome["gate"]["reasons"]
    record = evidence_record(outcome)
    encoded = json.dumps(record)
    assert record["folds"][0]["metrics"]["cagr_pct"] == 5.0
    assert record["grid"]
    assert record["scenarios"]["bear"]["metrics"]["cagr_pct"] == 5.0
    assert "gate" in encoded and "folds" in encoded


def test_snapshot_rows_keep_the_historical_registrant() -> None:
    with SIC_PATH.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    q = next(row for row in rows if row["ticker"] == "Q" and row["valid_from"] == "2000-07-06")
    assert q["sic"] != "3674"
    assert "Qnity" not in q["entity_name"]
    para = next(row for row in rows if row["ticker"] == "PARA" and row["valid_from"] == "2022-02-17")
    assert para["cik"] != "2041610"
    assert "Skydance" not in para["entity_name"]
    for ticker, cert in (("SBNY", "57053"), ("FRC", "59017")):
        row = next(item for item in rows if item["ticker"] == ticker)
        assert row["sic"].startswith("602")
        assert cert in row["source_url"]
    rows_by_key = {(row["ticker"], row["valid_from"]): row for row in rows}
    q_open = rows_by_key.get(("Q", "2025-11-03"))
    if q_open and q_open["status"] == "confirmed":
        assert label_on(
            [
                SicRow(
                    row["ticker"],
                    date.fromisoformat(row["valid_from"]),
                    date.fromisoformat(row["valid_to"]) if row["valid_to"] else None,
                    row["cik"],
                    row["sic"],
                    row["sic_description"],
                    row["entity_name"],
                    row["source_url"],
                    row["retrieved_at"],
                    row["status"],
                )
                for row in rows
                if row["ticker"] == "Q"
            ],
            "Q",
            date(2005, 1, 3),
        ) != "367"


def _frame(start: str, periods: int, close: float = 10.0) -> pd.DataFrame:
    dates = pd.bdate_range(start, periods=periods)
    return pd.DataFrame(
        {
            "date": dates,
            "open": close,
            "high": close,
            "low": close * 0.99,
            "close": close,
            "volume": 1_000_000.0,
            "dividend": 0.0,
        }
    )
