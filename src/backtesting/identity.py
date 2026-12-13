"""Point-in-time identity map: renames, EODHD codes, and failed names.

A membership ticker is priced only from the row that covers that date. The
loader fetches ``eodhd_code`` and only when ``status`` is ``confirmed``.
A rename is one series: the held name changes ticker and does not trade.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

CONFIRMED = "confirmed"
TO_CONFIRM = "to_confirm"
KIND_RENAME = "rename"
KIND_FAILED = "failed"


def default_identity_path() -> Path:
    return Path(__file__).resolve().parents[2] / "backtests" / "identity_map_sp500.csv"


@dataclass(frozen=True)
class IdentityRow:
    ticker: str
    valid_from: date
    valid_to: date | None
    eodhd_code: str
    eodhd_name: str
    status: str
    source: str
    old_ticker: str
    new_ticker: str
    effective_date: date | None
    kind: str
    halt_date: date | None
    first_trade: date | None = None

    def covers(self, day: date) -> bool:
        """True on a day the membership ticker was in the index."""
        if day < self.valid_from:
            return False
        return self.valid_to is None or day < self.valid_to

    @property
    def confirmed(self) -> bool:
        return self.status == CONFIRMED and bool(self.eodhd_code)


def _parse_date(value: str) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    return date.fromisoformat(text)


def load_identity(path: Path | None = None) -> IdentityMap:
    path = path or default_identity_path()
    rows: list[IdentityRow] = []
    with path.open(newline="") as handle:
        for raw in csv.DictReader(handle):
            status = (raw.get("status") or "").strip()
            if status not in {CONFIRMED, TO_CONFIRM}:
                raise ValueError(f"Identity status {status!r} is not confirmed or to_confirm")
            rows.append(
                IdentityRow(
                    ticker=(raw.get("ticker") or "").strip(),
                    valid_from=date.fromisoformat((raw.get("valid_from") or "").strip()),
                    valid_to=_parse_date(raw.get("valid_to") or ""),
                    eodhd_code=(raw.get("eodhd_code") or "").strip(),
                    eodhd_name=(raw.get("eodhd_name") or "").strip(),
                    status=status,
                    source=(raw.get("source") or "").strip(),
                    old_ticker=(raw.get("old_ticker") or "").strip(),
                    new_ticker=(raw.get("new_ticker") or "").strip(),
                    effective_date=_parse_date(raw.get("effective_date") or ""),
                    kind=(raw.get("kind") or "").strip(),
                    halt_date=_parse_date(raw.get("halt_date") or ""),
                    first_trade=_parse_date(raw.get("first_trade") or ""),
                )
            )
    return IdentityMap(rows)


class IdentityMap:
    def __init__(self, rows: list[IdentityRow]) -> None:
        self.rows = list(rows)

    def mapping_on(self, ticker: str, day: date) -> IdentityRow | None:
        """The row for this membership ticker on this day, confirmed or not."""
        matches = [row for row in self.rows if row.ticker == ticker and row.covers(day)]
        if not matches:
            return None
        return sorted(matches, key=lambda row: row.valid_from)[-1]

    def confirmed_on(self, ticker: str, day: date) -> IdentityRow | None:
        row = self.mapping_on(ticker, day)
        if row is None or not row.confirmed:
            return None
        return row

    def successor_on(self, ticker: str, day: date) -> str | None:
        """New ticker when ``day`` is the rename's effective date. One predecessor only."""
        found = [
            row.new_ticker
            for row in self.rows
            if row.kind == KIND_RENAME
            and row.old_ticker == ticker
            and row.effective_date == day
            and row.new_ticker
        ]
        if len(found) != 1:
            return None
        return found[0]

    def failure(self, ticker: str) -> IdentityRow | None:
        found = [row for row in self.rows if row.ticker == ticker and row.kind == KIND_FAILED and row.halt_date]
        if not found:
            return None
        return sorted(found, key=lambda row: row.halt_date or date.min)[-1]

    def history_chain(self, ticker: str, _seen: frozenset[str] | None = None) -> list[IdentityRow]:
        """Predecessor rename segments, then this ticker's own rows, oldest first.

        Two predecessors (DISCA and DISCK both become WBD) are not merged.
        Guessing which class is the price history would build the wrong series.
        A cycle (FISV to FI and back to FISV) stops instead of recursing.
        """
        seen = _seen or frozenset()
        if ticker in seen:
            return []
        seen = seen | {ticker}
        predecessors = [
            row
            for row in self.rows
            if row.kind == KIND_RENAME and row.new_ticker == ticker and row.old_ticker
        ]
        own = sorted((row for row in self.rows if row.ticker == ticker), key=lambda row: row.valid_from)
        if len(predecessors) != 1 or predecessors[0].old_ticker in seen:
            return own
        return self.history_chain(predecessors[0].old_ticker, seen) + own

    def display_name(self, ticker: str, day: date) -> str:
        row = self.mapping_on(ticker, day)
        if row is not None and row.eodhd_name:
            return row.eodhd_name
        return ticker
