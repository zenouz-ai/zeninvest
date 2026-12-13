"""Free-plan pre-check: does EODHD list the S&P 500 leavers?

US-14.2 protocol, docs/reviews/2026-09-29-rules-arm-gate-adoption.md. Makes two
API calls (the US active and delisted symbol lists). It downloads no prices, so
it cannot show that a history is complete. The paid coverage report decides that.

The token is read from ``EODHD_API_TOKEN`` and never printed.

    EODHD_API_TOKEN=... poetry run python scripts/eodhd_leaver_check.py \
        --membership-csv sp500.csv --out leaver_check.json
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

# The upstream file is updated in place on master; this commit holds the registered bytes.
PINNED_COMMIT = "a2430f2af0c79ddf0748e91de11bdeb1616ab5a7"
PINNED_URL = (
    f"https://raw.githubusercontent.com/fja05680/sp500/{PINNED_COMMIT}/"
    "S%26P%20500%20Historical%20Components%20%26%20Changes%20(Updated).csv"
)
PINNED_SHA256 = "36326709d46d6cd25834de5df457b16f5f96fad3a06b9beac28f7b88aa0b0d54"
SYMBOL_LIST_URL = "https://eodhd.com/api/exchange-symbol-list/US"


def read_snapshots(path: Path) -> list[tuple[date, set[str]]]:
    rows: list[tuple[date, set[str]]] = []
    with open(path, newline="") as handle:
        for row in csv.DictReader(handle):
            tickers = {ticker for ticker in row["tickers"].split(",") if ticker}
            rows.append((date.fromisoformat(row["date"]), tickers))
    return rows


def leavers_in_window(spans: list[Any], start: date, end: date) -> list[dict[str, Any]]:
    """Names whose span closes inside ``(start, end]``, with member-days in the window."""
    from src.backtesting.universe import weekday_dates

    days = weekday_dates(start, end)
    joined_on: dict[date, list[str]] = {}
    for span in spans:
        joined_on.setdefault(span.joined, []).append(span.ticker)
    out: list[dict[str, Any]] = []
    for span in spans:
        if span.left is None or not (start < span.left <= end):
            continue
        member_days = sum(1 for day in days if span.joined <= day < span.left)
        out.append(
            {
                "ticker": span.ticker,
                "left": span.left.isoformat(),
                "member_days": member_days,
                "joined_same_day": sorted(joined_on.get(span.left, [])),
            }
        )
    return sorted(out, key=lambda row: (row["left"], row["ticker"]))


def _index(symbols: list[dict[str, Any]]) -> dict[str, str]:
    return {str(item.get("Code", "")).upper(): str(item.get("Name", "")) for item in symbols if item.get("Code")}


def classify(
    leavers: list[dict[str, Any]],
    active: list[dict[str, Any]],
    delisted: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Where each leaver's ticker appears. A hit is a listing, not a complete history.

    A ticker on the active list may be the same company (demoted, still trading)
    or a different security that reused the symbol; the name is shown for review.
    """
    active_ix = _index(active)
    delisted_ix = _index(delisted)
    rows: list[dict[str, Any]] = []
    for leaver in leavers:
        code = leaver["ticker"].upper().replace(".", "-")
        similar = sorted(
            key
            for ix in (active_ix, delisted_ix)
            for key in ix
            if key != code and (key.startswith(code + "_") or key.startswith(code + "-"))
        )
        if code in delisted_ix:
            status, name = "delisted_list", delisted_ix[code]
        elif code in active_ix:
            status, name = "active_list", active_ix[code]
        else:
            status, name = "not_listed", ""
        rows.append({**leaver, "eodhd_code": code, "status": status, "name": name, "similar_codes": similar})
    return rows


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = sum(row["member_days"] for row in rows)
    by_status: dict[str, dict[str, int]] = {}
    for row in rows:
        bucket = by_status.setdefault(row["status"], {"names": 0, "member_days": 0})
        bucket["names"] += 1
        bucket["member_days"] += row["member_days"]
    return {"leavers": len(rows), "leaver_member_days": total, "by_status": by_status}


def _fetch_symbols(token: str, *, delisted: bool) -> list[dict[str, Any]]:
    params = {"api_token": token, "fmt": "json"}
    if delisted:
        params["delisted"] = "1"
    url = f"{SYMBOL_LIST_URL}?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(url, timeout=120) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # The URL carries the token; report the status only.
        raise SystemExit(f"EODHD symbol list failed (delisted={delisted}): HTTP {exc.code}") from None


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _membership_file(path: Path | None, *, fetch: Any = None) -> Path:
    """The pinned membership file. A cached copy that fails the hash is fetched again.

    Downloaded bytes are checked before they are written, so a bad download never
    becomes the cache.
    """
    if path is not None:
        digest = _sha256(path.read_bytes())
        if digest != PINNED_SHA256:
            raise SystemExit(f"Membership file sha256 {digest} does not match the pinned {PINNED_SHA256}")
        return path
    path = Path("data") / "backtest" / "sp500_membership.csv"
    if path.exists() and _sha256(path.read_bytes()) == PINNED_SHA256:
        return path
    fetch = fetch or (lambda url: urllib.request.urlopen(url, timeout=120).read())
    data = fetch(PINNED_URL)
    digest = _sha256(data)
    if digest != PINNED_SHA256:
        raise SystemExit(f"Downloaded membership sha256 {digest} does not match the pinned {PINNED_SHA256}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="List S&P 500 leavers against EODHD's US symbol lists")
    parser.add_argument("--membership-csv", type=Path, default=None, help="Pinned fja05680 file (downloaded if absent)")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2022, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 8, 18))
    parser.add_argument("--out", type=Path, default=None, help="Write the per-name JSON here")
    args = parser.parse_args()

    token = os.environ.get("EODHD_API_TOKEN", "").strip()
    if not token:
        raise SystemExit("Set EODHD_API_TOKEN in the environment. Do not pass it on the command line.")

    from src.backtesting.universe import intervals_from_snapshots

    spans = intervals_from_snapshots(read_snapshots(_membership_file(args.membership_csv)), index="SP500")
    leavers = leavers_in_window(spans, args.start, args.end)
    rows = classify(leavers, _fetch_symbols(token, delisted=False), _fetch_symbols(token, delisted=True))
    summary = summarise(rows)

    for row in rows:
        extra = f" similar={','.join(row['similar_codes'])}" if row["similar_codes"] else ""
        print(f"{row['left']} {row['ticker']:6s} {row['status']:13s} md={row['member_days']:5d} {row['name']}{extra}")
    print(json.dumps(summary, indent=2))
    print("A listing is not a complete history. The paid coverage report (D3/D4) decides.", file=sys.stderr)
    if args.out is not None:
        args.out.write_text(json.dumps({"window": [args.start.isoformat(), args.end.isoformat()], "summary": summary, "rows": rows}, indent=2))


if __name__ == "__main__":
    main()
