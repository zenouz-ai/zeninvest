"""US-14.1 golden ranking: a 20-name geometric universe plus the exclusion rules."""

from __future__ import annotations

import json
import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from src.agents.ranking.features import Bar, InstrumentInput, gbp_per_unit
from src.agents.ranking.rank import rank_universe, zscores
from src.agents.ranking.service import (
    RankingService,
    merge_daily_bars,
    previous_session,
    _cached_daily_bars,
    refresh_fx_rates,
    refresh_stale_daily_bars,
    select_fundamental,
    series_covers_session,
)
from src.data.database import engine
from src.data.models import (
    Base,
    EarningsEvent,
    IndustryLeaderboard,
    Instrument,
    InstrumentFundamental,
    MarketDataCache,
    UniverseRanking,
)

FIXTURE = Path(__file__).parent / "fixtures" / "ranking_synthetic.json"
AS_OF = date(2026, 9, 21)


def _geometric(growth: float, n_bars: int, start: float, volume: float, as_of: date) -> list[Bar]:
    start_date = as_of - timedelta(days=n_bars - 1)
    return [
        Bar(
            date=start_date + timedelta(days=index),
            close=start * ((1.0 + growth) ** index),
            volume=volume,
        )
        for index in range(n_bars)
    ]


def _zscores(values: list[float]) -> list[float]:
    mean = statistics.fmean(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    std = variance ** 0.5
    if std == 0:
        return [0.0 for _ in values]
    return [(value - mean) / std for value in values]


def _load_fixture() -> dict:
    return json.loads(FIXTURE.read_text())


def _universe(spec: dict) -> tuple[list[InstrumentInput], dict[str, list[Bar]]]:
    instruments = []
    bars: dict[str, list[Bar]] = {}
    for index, growth in enumerate(spec["growth_rates"]):
        ticker = f"T{index:02d}_US_EQ"
        instruments.append(
            InstrumentInput(ticker=ticker, industry=spec["industry"], currency=spec["currency"])
        )
        bars[ticker] = _geometric(
            growth,
            spec["n_bars"],
            spec["start_close"],
            spec["volume"],
            date.fromisoformat(spec["as_of"]),
        )
    return instruments, bars


def test_twenty_name_rank_matches_hand_computed_momentum() -> None:
    spec = _load_fixture()
    as_of = date.fromisoformat(spec["as_of"])
    instruments, bars = _universe(spec)
    result = rank_universe(
        instruments,
        bars,
        as_of=as_of,
        liquidity_floor_gbp=spec["liquidity_floor_gbp"],
        weights=spec["weights"],
    )

    assert result.ranked_count == 20
    assert result.excluded_count == 0
    # Highest growth is the strongest 12-1 and 6-month momentum, so it is rank 1.
    assert [name.ticker for name in result.ranked] == [f"T{index:02d}_US_EQ" for index in range(19, -1, -1)]

    mom_12 = []
    mom_6 = []
    for index, growth in enumerate(spec["growth_rates"]):
        closes = [bar.close for bar in bars[f"T{index:02d}_US_EQ"]]
        # Guide formulas, counted from the as-of close: close[-1] / close[-126] - 1.
        expected_12 = closes[-21] / closes[-252] - 1.0
        expected_6 = closes[-1] / closes[-126] - 1.0
        expected_3m = closes[-1] / closes[-63] - 1.0
        name = next(item for item in result.names if item.ticker == f"T{index:02d}_US_EQ")
        assert name.row.mom_12_1 == pytest.approx(expected_12)
        assert name.row.mom_6 == pytest.approx(expected_6)
        assert name.row.ret_3m == pytest.approx(expected_3m)
        assert name.row.trend is True
        assert name.row.vol_20 == pytest.approx(0.0, abs=1e-12)
        assert name.row.vol_60 == pytest.approx(0.0, abs=1e-12)
        assert name.row.quality_missing is True
        assert name.row.quality is None
        mom_12.append(expected_12)
        mom_6.append(expected_6)

    # One industry: relative strength is 0 and drops out of the composite.
    # Constant returns: low-vol z-score is 0. Composite is the momentum mix only.
    z12 = _zscores(mom_12)
    z6 = _zscores(mom_6)
    for index, name in enumerate(sorted(result.names, key=lambda item: item.ticker)):
        expected = spec["weights"]["mom_12_1"] * z12[index] + spec["weights"]["mom_6"] * z6[index]
        assert name.composite == pytest.approx(expected)
        assert name.row.industry_rs == pytest.approx(0.0)


def test_future_bar_does_not_change_the_rank() -> None:
    spec = _load_fixture()
    as_of = date.fromisoformat(spec["as_of"])
    instruments, bars = _universe(spec)
    baseline = rank_universe(instruments, bars, as_of=as_of, weights=spec["weights"])
    spiked = {
        ticker: series
        + [Bar(date=as_of + timedelta(days=1), close=series[-1].close * 10, volume=series[-1].volume)]
        for ticker, series in bars.items()
    }
    after = rank_universe(instruments, spiked, as_of=as_of, weights=spec["weights"])
    assert [name.composite for name in after.ranked] == pytest.approx(
        [name.composite for name in baseline.ranked]
    )


def test_exclusions_and_ignored_earnings() -> None:
    spec = _load_fixture()
    as_of = date.fromisoformat(spec["as_of"])
    growth = spec["growth_rates"][0]
    good = _geometric(growth, spec["n_bars"], spec["start_close"], spec["volume"], as_of)
    instruments = [
        InstrumentInput("GOOD_US_EQ", "Industrials", "GBP"),
        InstrumentInput("SHORT_US_EQ", "Industrials", "GBP"),
        InstrumentInput("DOWN_US_EQ", "Industrials", "GBP"),
        InstrumentInput("THIN_US_EQ", "Industrials", "GBP"),
        InstrumentInput("HALT_US_EQ", "Industrials", "GBP"),
        InstrumentInput("NOIND_US_EQ", None, "GBP"),
        InstrumentInput("USD_US_EQ", "Industrials", "USD"),
        InstrumentInput("GBX_US_EQ", "Industrials", "GBX"),
        InstrumentInput("EARN_US_EQ", "Industrials", "GBP"),
    ]
    bars = {
        "GOOD_US_EQ": good,
        "SHORT_US_EQ": good[:10],
        "DOWN_US_EQ": _geometric(-0.002, spec["n_bars"], spec["start_close"], spec["volume"], as_of),
        "THIN_US_EQ": _geometric(growth, spec["n_bars"], spec["start_close"], 1.0, as_of),
        "HALT_US_EQ": good,
        "NOIND_US_EQ": good,
        "USD_US_EQ": good,
        "GBX_US_EQ": good,
        "EARN_US_EQ": good,
    }
    result = rank_universe(
        instruments,
        bars,
        as_of=as_of,
        denied={"HALT_US_EQ"},
        liquidity_floor_gbp=spec["liquidity_floor_gbp"],
        earnings_announcements={"EARN_US_EQ": as_of},
    )
    reasons = {name.ticker: name.excluded_reason for name in result.names}
    assert reasons["SHORT_US_EQ"] == "insufficient_history"
    assert reasons["DOWN_US_EQ"] == "below_trend"
    assert reasons["THIN_US_EQ"] == "below_liquidity"
    assert reasons["HALT_US_EQ"] == "denylisted"
    assert reasons["NOIND_US_EQ"] == "missing_industry"
    assert reasons["USD_US_EQ"] == "fx_rate_missing"
    assert reasons["GBX_US_EQ"] is None
    assert reasons["EARN_US_EQ"] is None
    assert reasons["GOOD_US_EQ"] is None
    gbx = next(name for name in result.names if name.ticker == "GBX_US_EQ")
    gbp = next(name for name in result.names if name.ticker == "GOOD_US_EQ")
    assert gbx.row.liquidity_gbp == pytest.approx((gbp.row.liquidity_gbp or 0) * 0.01)


def test_quality_is_stored_and_does_not_change_the_composite() -> None:
    spec = _load_fixture()
    as_of = date.fromisoformat(spec["as_of"])
    growth = 0.001
    bars = {
        "A_US_EQ": _geometric(growth, spec["n_bars"], 100, spec["volume"], as_of),
        "B_US_EQ": _geometric(growth, spec["n_bars"], 100, spec["volume"], as_of),
    }
    instruments = [
        InstrumentInput("A_US_EQ", "Industrials", "GBP"),
        InstrumentInput("B_US_EQ", "Industrials", "GBP"),
    ]
    plain = rank_universe(instruments, bars, as_of=as_of, weights=spec["weights"])
    with_quality = rank_universe(
        instruments,
        bars,
        as_of=as_of,
        weights=spec["weights"],
        fundamentals={
            "A_US_EQ": (0.40, 0.30, 0.10),
            "B_US_EQ": (0.05, 0.02, 2.00),
        },
    )
    assert plain.ranked[0].composite == pytest.approx(with_quality.ranked[0].composite)
    qualities = {name.ticker: name.row.quality for name in with_quality.names}
    assert qualities["A_US_EQ"] is not None
    assert qualities["B_US_EQ"] is not None
    assert qualities["A_US_EQ"] != pytest.approx(qualities["B_US_EQ"])
    assert all(name.row.quality_missing is False for name in with_quality.names)


def test_fundamental_after_as_of_is_ignored() -> None:
    as_of = date(2026, 9, 21)
    assert select_fundamental(
        [
            (date(2026, 9, 22), 0.9, 0.9, 0.1),
            (date(2026, 9, 1), 0.2, 0.3, 0.4),
        ],
        as_of,
    ).roe == pytest.approx(0.2)  # type: ignore[union-attr]
    assert select_fundamental([(date(2026, 9, 22), 0.9, 0.9, 0.1)], as_of) is None


def test_persist_roundtrip() -> None:
    Base.metadata.create_all(engine)
    spec = _load_fixture()
    as_of = date.fromisoformat(spec["as_of"])
    instruments, bars = _universe(spec)
    result = rank_universe(instruments, bars, as_of=as_of, weights=spec["weights"])
    RankingService().persist(result)
    session = Session(bind=engine)
    try:
        stored = session.query(UniverseRanking).filter(UniverseRanking.as_of_date == as_of).all()
        assert len(stored) == 20
        assert {row.rank for row in stored} == set(range(1, 21))
        board = session.query(IndustryLeaderboard).filter(IndustryLeaderboard.as_of_date == as_of).all()
        assert len(board) == 1
        assert board[0].industry == "Industrials"
        assert board[0].relative_strength == pytest.approx(0.0)
    finally:
        session.close()


def test_blank_currency_is_not_treated_as_pounds() -> None:
    assert gbp_per_unit(None, {"USD": 0.74}) is None
    assert gbp_per_unit("  ", {"USD": 0.74}) is None
    assert gbp_per_unit("GBP", {}) == 1.0
    spec = _load_fixture()
    as_of = date.fromisoformat(spec["as_of"])
    bars = {"BLANK_US_EQ": _geometric(0.001, spec["n_bars"], 100, spec["volume"], as_of)}
    result = rank_universe(
        [InstrumentInput("BLANK_US_EQ", "Industrials", None)],
        bars,
        as_of=as_of,
    )
    assert result.names[0].excluded_reason == "fx_rate_missing"


def test_fx_refresh_replaces_an_expired_cache() -> None:
    Base.metadata.create_all(engine)
    session = Session(bind=engine)
    try:
        session.add(Instrument(ticker="FXTEST_US_EQ", currency="USD", data_available=True))
        session.add(
            MarketDataCache(
                ticker="FX",
                data_type="fx_rates",
                timestamp=datetime.now(timezone.utc) - timedelta(days=3),
                data_json=json.dumps({"rates": {"USD": 0.5, "EUR": 0.85}}),
                expires_at=datetime.now(timezone.utc) - timedelta(days=2),
            )
        )
        session.commit()
    finally:
        session.close()
    stored = refresh_fx_rates(fetch_rate=lambda code: 0.74 if code == "USD" else None)
    assert stored["USD"] == pytest.approx(0.74)
    assert stored["EUR"] == pytest.approx(0.85)
    _, _, _, rates, _ = RankingService()._load(date(2026, 9, 22))
    assert rates["USD"] == pytest.approx(0.74)
    assert rates["EUR"] == pytest.approx(0.85)


def test_cached_analysis_starts_fundamental_and_earnings_history() -> None:
    Base.metadata.create_all(engine)
    session = Session(bind=engine)
    try:
        session.add(
            Instrument(
                ticker="MSFT_US_EQ",
                currency="USD",
                industry="Software",
                data_available=True,
            )
        )
        session.add(
            MarketDataCache(
                ticker="MSFT",
                data_type="full_analysis",
                timestamp=datetime(2026, 9, 22, 14, 0, tzinfo=timezone.utc),
                data_json=json.dumps(
                    {
                        "fundamentals": {
                            "roe": 0.4,
                            "operating_margin": 0.3,
                            "debt_equity": 0.2,
                        },
                        "earnings": {
                            "next_earnings_date": "2026-10-28",
                            "recent_earnings_date": "2026-07-30",
                        },
                    }
                ),
                expires_at=datetime(2026, 9, 23, tzinfo=timezone.utc),
            )
        )
        session.commit()
    finally:
        session.close()
    written = RankingService().snapshot_cached_observations(date(2026, 9, 22))
    assert written >= 1
    session = Session(bind=engine)
    try:
        row = session.query(InstrumentFundamental).filter_by(ticker="MSFT_US_EQ").one()
        assert row.as_of_date == date(2026, 9, 22)
        assert row.roe == pytest.approx(0.4)
        assert row.op_margin == pytest.approx(0.3)
        dates = {
            event.announcement_date
            for event in session.query(EarningsEvent).filter_by(ticker="MSFT_US_EQ")
        }
        assert dates == {date(2026, 10, 28), date(2026, 7, 30)}
    finally:
        session.close()


def test_stale_daily_bars_are_extended_through_the_previous_session() -> None:
    as_of = date(2026, 9, 23)
    assert previous_session(as_of) == date(2026, 9, 22)
    assert previous_session(date(2026, 9, 21)) == date(2026, 9, 18)
    old = _geometric(0.001, 260, 100, 1_000_000, date(2026, 9, 1))
    assert series_covers_session(old, as_of) is False
    extended = merge_daily_bars(old, [Bar(date=date(2026, 9, 22), close=120.0, volume=1_000_000)])
    assert series_covers_session(extended, as_of) is True
    assert extended[0].date == old[0].date
    assert extended[-1].date == date(2026, 9, 22)

    Base.metadata.create_all(engine)
    session = Session(bind=engine)
    try:
        session.add(Instrument(ticker="BARTEST_US_EQ", currency="USD", data_available=True))
        session.commit()
    finally:
        session.close()
    from src.agents.ranking.service import store_market_payload

    store_market_payload(
        "BARTEST_US_EQ",
        "daily_bars",
        {
            "bars": [
                {"date": bar.date.isoformat(), "close": bar.close, "volume": bar.volume}
                for bar in old
            ]
        },
        9600,
    )
    calls: list[tuple[str, str]] = []

    def fetch(yf_ticker: str, period: str) -> list[Bar]:
        calls.append((yf_ticker, period))
        if yf_ticker != "BARTEST":
            return []
        return [
            Bar(date=date(2026, 9, 2), close=110.0, volume=1_000_000),
            Bar(date=date(2026, 9, 22), close=120.0, volume=1_000_000),
        ]

    first = refresh_stale_daily_bars(fetch_ohlcv=fetch, sleep_s=0, as_of=as_of, include_missing=False)
    assert ("BARTEST", "1mo") in calls
    assert first["updated"] >= 1
    cached, fresh = _cached_daily_bars("BARTEST_US_EQ")
    assert fresh is True
    assert max(bar.date for bar in cached) == date(2026, 9, 22)
    calls.clear()
    second = refresh_stale_daily_bars(fetch_ohlcv=fetch, sleep_s=0, as_of=as_of, include_missing=False)
    assert ("BARTEST", "1mo") not in calls
    assert second["skipped"] >= 1

    session = Session(bind=engine)
    try:
        session.add(Instrument(ticker="GAPTEST_US_EQ", currency="USD", data_available=True))
        session.add(Instrument(ticker="MISSTEST_US_EQ", currency="USD", data_available=True))
        session.commit()
    finally:
        session.close()
    stale = _geometric(0.001, 260, 100, 1_000_000, date(2026, 6, 1))
    store_market_payload(
        "GAPTEST_US_EQ",
        "daily_bars",
        {
            "bars": [
                {"date": bar.date.isoformat(), "close": bar.close, "volume": bar.volume}
                for bar in stale
            ]
        },
        9600,
    )
    store_market_payload(
        "MISSTEST_US_EQ",
        "daily_bars",
        {
            "bars": [
                {"date": bar.date.isoformat(), "close": bar.close, "volume": bar.volume}
                for bar in old
            ]
        },
        9600,
    )
    before = _cached_daily_bars("MISSTEST_US_EQ")[0]
    calls.clear()

    def fetch_gap(yf_ticker: str, period: str) -> list[Bar]:
        calls.append((yf_ticker, period))
        return []

    missed = refresh_stale_daily_bars(
        fetch_ohlcv=fetch_gap, sleep_s=0, as_of=as_of, include_missing=False
    )
    assert ("GAPTEST", "2y") in calls
    assert ("MISSTEST", "1mo") in calls
    assert missed["updated"] == 0
    assert max(bar.date for bar in _cached_daily_bars("MISSTEST_US_EQ")[0]) == max(
        bar.date for bar in before
    )


def test_zscore_of_a_flat_cross_section_is_zero() -> None:
    assert zscores([1.0, 1.0, 1.0]) == [0.0, 0.0, 0.0]
    assert statistics.fmean(zscores([1.0, 2.0, 3.0])) == pytest.approx(0.0)
