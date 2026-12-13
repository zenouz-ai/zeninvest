"""Offline tests for scripts/eodhd_leaver_check.py. No network, no token."""

from __future__ import annotations

import hashlib
import importlib.util
from datetime import date
from pathlib import Path

import pytest

from src.backtesting.universe import MembershipSpan

_PATH = Path(__file__).resolve().parent.parent / "scripts" / "eodhd_leaver_check.py"
_SPEC = importlib.util.spec_from_file_location("eodhd_leaver_check", _PATH)
check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check)


def _spans() -> list[MembershipSpan]:
    return [
        MembershipSpan(index="SP500", ticker="FB", joined=date(2013, 12, 23), left=date(2022, 6, 9)),
        MembershipSpan(index="SP500", ticker="META", joined=date(2022, 6, 9)),
        MembershipSpan(index="SP500", ticker="SIVB", joined=date(2018, 3, 19), left=date(2023, 3, 15)),
        MembershipSpan(index="SP500", ticker="BF.B", joined=date(2010, 1, 4), left=date(2024, 1, 2)),
        MembershipSpan(index="SP500", ticker="OLD", joined=date(2010, 1, 4), left=date(2021, 6, 1)),
    ]


def test_leavers_in_window_counts_member_days_and_same_day_joiners():
    rows = check.leavers_in_window(_spans(), date(2022, 1, 1), date(2026, 8, 18))
    tickers = [row["ticker"] for row in rows]
    assert tickers == ["FB", "SIVB", "BF.B"]  # OLD left before the window
    fb = rows[0]
    assert fb["joined_same_day"] == ["META"]
    # Weekdays from 2022-01-03 up to, not including, 2022-06-09.
    assert fb["member_days"] == 113


def test_classify_reports_listing_not_history():
    leavers = check.leavers_in_window(_spans(), date(2022, 1, 1), date(2026, 8, 18))
    active = [{"Code": "FB", "Name": "Some Other Fund"}, {"Code": "BF-B", "Name": "Brown-Forman Corp"}]
    delisted = [{"Code": "SIVB", "Name": "SVB Financial Group"}, {"Code": "FB_OLD", "Name": "Meta legacy"}]
    rows = {row["ticker"]: row for row in check.classify(leavers, active, delisted)}

    assert rows["SIVB"]["status"] == "delisted_list"
    # A reused symbol shows up as active; the name is there for a human to review.
    assert rows["FB"]["status"] == "active_list"
    assert rows["FB"]["name"] == "Some Other Fund"
    assert rows["FB"]["similar_codes"] == ["FB_OLD"]
    assert rows["BF.B"]["eodhd_code"] == "BF-B"
    assert rows["BF.B"]["status"] == "active_list"


def test_summarise_weights_by_member_days():
    rows = [
        {"status": "delisted_list", "member_days": 10},
        {"status": "not_listed", "member_days": 5},
        {"status": "delisted_list", "member_days": 1},
    ]
    summary = check.summarise(rows)
    assert summary["leaver_member_days"] == 16
    assert summary["by_status"]["delisted_list"] == {"names": 2, "member_days": 11}
    assert summary["by_status"]["not_listed"] == {"names": 1, "member_days": 5}


def test_membership_download_is_verified_before_caching(tmp_path, monkeypatch):
    good = b"date,tickers\n2026-08-18,\"AAPL\"\n"
    monkeypatch.setattr(check, "PINNED_SHA256", hashlib.sha256(good).hexdigest())
    monkeypatch.chdir(tmp_path)
    cached = tmp_path / "data" / "backtest" / "sp500_membership.csv"

    # A bad download raises and is not written, so it cannot poison later runs.
    with pytest.raises(SystemExit):
        check._membership_file(None, fetch=lambda url: b"moved upstream")
    assert not cached.exists()

    # A stale cached copy is replaced by a verified fetch.
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"stale")
    seen = []
    path = check._membership_file(None, fetch=lambda url: seen.append(url) or good)
    assert path.read_bytes() == good
    assert seen == [check.PINNED_URL]
    assert check.PINNED_COMMIT in check.PINNED_URL
    assert "/master/" not in check.PINNED_URL

    # A verified cache is used without fetching.
    assert check._membership_file(None, fetch=lambda url: pytest.fail("fetched")) == path
