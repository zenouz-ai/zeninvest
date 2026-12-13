"""S&P 500 leave events. A kind is recorded only with a real https source."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from src.backtesting.universe import MembershipSpan

LEAVERS_PATH = Path(__file__).resolve().parents[2] / "backtests" / "leavers_sp500.csv"
KINDS = frozenset({"rename", "acquired", "demoted", "failed"})
TO_CONFIRM = "to_confirm"


@dataclass(frozen=True)
class LeaverRow:
    ticker: str
    left: date
    joined: date
    kind: str
    source: str


def _registrant_was_acquired(plain: str, registrant: str) -> bool:
    """True when the registrant is what survived as a subsidiary of the buyer.

    A nearby wholly owned subsidiary is required, so a financing subsidiary
    merging into the registrant does not count. The name must end at a word
    boundary, so ``t mobile us`` does not match ``t mobile usa``.
    """
    from src.backtesting.sic import normalise_name

    needles = ["merged with and into the company"]
    label = normalise_name(registrant)
    if label:
        found = re.search(rf"merged with and into {re.escape(label)}(?: |$)", plain)
        if found:
            needles.append(found.group(0).strip())
    for needle in needles:
        start = 0
        while True:
            index = plain.find(needle, start)
            if index < 0:
                break
            window = plain[max(0, index - 250) : index + len(needle) + 250]
            if "wholly owned subsidiary" in window:
                return True
            start = index + len(needle)
    return False


def kind_from_filing_text(text: str, *, registrant: str = "") -> str | None:
    """The one kind a filing's own words support.

    Two kinds in the same document, or none, stay unresolved. Demotion is not
    inferred from a ticker disappearing. An acquisition counts only when the
    registrant, or "the company", is what merged into the buyer.
    """
    from src.backtesting.sic import normalise_name

    cleaned = text.lower().replace("&nbsp;", " ").replace("&#160;", " ").replace("&amp;", " and ")
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    plain = normalise_name(cleaned)
    hits: list[str] = []
    names_fdic = "fdic" in plain or "federal deposit insurance corporation" in plain
    if names_fdic and "receiver" in plain:
        hits.append("failed")
    elif "into receivership" in plain:
        hits.append("failed")
    if any(
        phrase in plain
        for phrase in (
            "changed its name",
            "change its name",
            "changes its name",
            "will change its name",
            "name change to",
        )
    ):
        hits.append("rename")
    if _registrant_was_acquired(plain, registrant):
        hits.append("acquired")
    if len(hits) == 1:
        return hits[0]
    return None


def _add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    last = [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
    return date(year, month, min(day.day, last))


def _is_form_25_or_15(form: str) -> bool:
    text = form.upper()
    return text == "25" or text.startswith("25-") or text == "15" or text.startswith("15-")


def classify_leave_metadata(
    *,
    leave: date,
    filings: list[dict[str, object]],
    span_cik: str | None,
    same_day_joiner_cik: str | None,
    fdic_url: str | None = None,
) -> tuple[str, str]:
    """One leave kind from submissions metadata, or ``to_confirm``.

    A same-CIK same-day joiner is a rename. Continued 10-K filings under that
    CIK are the renamed company, not a second kind. Every other combination
    of two kinds stays unresolved.
    """
    from src.backtesting.sic import submissions_url

    hits: dict[str, str] = {}
    if span_cik and same_day_joiner_cik and str(int(span_cik)) == str(int(same_day_joiner_cik)):
        hits["rename"] = submissions_url(span_cik)
    failed_url = ""
    exit_url = ""
    exit_in_half_year = False
    horizon = _add_months(leave, 6)
    continued_url = ""
    for filing in filings:
        form = str(filing.get("form") or "")
        filed = filing.get("filing_date")
        url = str(filing.get("url") or "")
        if not isinstance(filed, date) or not url.startswith("https://"):
            continue
        gap = (filed - leave).days
        items = {part.strip() for part in str(filing.get("items") or "").split(",")}
        if form in {"8-K", "8-K/A"} and "1.03" in items and abs(gap) <= 90 and not failed_url:
            failed_url = url
        if _is_form_25_or_15(form) and 0 <= gap <= 60 and not exit_url:
            exit_url = url
        if _is_form_25_or_15(form) and 0 <= gap <= (horizon - leave).days:
            exit_in_half_year = True
        if (form.startswith("10-K") or form.startswith("10-Q")) and filed >= horizon and not continued_url:
            continued_url = url
    if failed_url:
        hits["failed"] = failed_url
    elif fdic_url and fdic_url.startswith("https://"):
        hits["failed"] = fdic_url
    if exit_url and "failed" not in hits:
        hits["acquired"] = exit_url
    if continued_url and not exit_in_half_year and "rename" not in hits:
        hits["demoted"] = continued_url
    if len(hits) != 1:
        return TO_CONFIRM, TO_CONFIRM
    kind, source = next(iter(hits.items()))
    return kind, source


def leave_record(span: MembershipSpan, *, kind: str, source: str) -> dict[str, str]:
    """One leave. Without an https source the kind stays ``to_confirm``."""
    text = (source or "").strip()
    label = (kind or "").strip()
    if not text.startswith("https://") or label not in KINDS:
        label = TO_CONFIRM
        text = TO_CONFIRM
    if span.left is None:
        raise ValueError(f"{span.ticker} has no leave date")
    return {
        "ticker": span.ticker,
        "left": span.left.isoformat(),
        "joined": span.joined.isoformat(),
        "kind": label,
        "source": text,
    }


def load_leavers(path: Path | None = None) -> list[LeaverRow]:
    path = path or LEAVERS_PATH
    if not path.exists():
        return []
    rows: list[LeaverRow] = []
    with path.open(newline="") as handle:
        for raw in csv.DictReader(handle):
            rows.append(
                LeaverRow(
                    ticker=(raw.get("ticker") or "").strip(),
                    left=date.fromisoformat((raw.get("left") or "").strip()),
                    joined=date.fromisoformat((raw.get("joined") or "").strip()),
                    kind=(raw.get("kind") or "").strip(),
                    source=(raw.get("source") or "").strip(),
                )
            )
    return rows


def to_confirm_rows(rows: list[LeaverRow]) -> list[dict[str, str]]:
    return [
        {"ticker": row.ticker, "left": row.left.isoformat(), "kind": row.kind, "source": row.source}
        for row in rows
        if row.source == TO_CONFIRM or row.kind == TO_CONFIRM
    ]
