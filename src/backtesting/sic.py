"""SEC SIC labels for the Rules-arm backtest.

The industry key is the first three digits of SEC's ``sic``. The live ranking
is not changed here. A row that was not confirmed by entity name stays
``to_confirm`` and is not a label.
"""

from __future__ import annotations

import csv
import hashlib
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from src.backtesting.universe import MembershipSpan

SIC_PATH = Path(__file__).resolve().parents[2] / "backtests" / "sic_sp500.csv"
FLAGGED_SIC = frozenset({"6770", "9995"})
CONFIRMED = "confirmed"
TO_CONFIRM = "to_confirm"

_LIGHT_SUFFIXES = (
    " incorporated",
    " company",
    " inc.",
    " inc",
    " ltd.",
    " ltd",
    " plc",
    " co.",
    " co",
    " limited",
    " llc",
)
_CORP_SUFFIXES = (" corporation", " corp.", " corp")


def sic_group(sic: str) -> str:
    """The 3-digit SIC industry group. Empty when ``sic`` has no three digits."""
    digits = "".join(character for character in str(sic) if character.isdigit())
    if len(digits) < 3:
        return ""
    return digits[:3]


def normalise_name(name: str, *, strip_leading_the: bool = True) -> str:
    """Lower case, no punctuation, light suffixes removed. ``corp`` stays.

    ``Corporation`` is only ignored when both names carry it. Stripping it from
    one side would treat ``Signature Bank`` and ``Signature Bank Corp`` as one
    company.
    """
    text = name.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    changed = True
    while changed:
        changed = False
        for suffix in _LIGHT_SUFFIXES:
            if text.endswith(suffix):
                text = text[: -len(suffix)].strip()
                changed = True
        if strip_leading_the and text.startswith("the "):
            text = text[4:].strip()
            changed = True
    text = re.sub(r" class [a-z0-9]+$", "", text).strip()
    return text


def _without_corp(name: str) -> str | None:
    for suffix in _CORP_SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)].strip()
    return None


def names_match(left: str, right: str) -> bool:
    """True when two entity names are the same company, not a shared substring."""
    a = normalise_name(left)
    b = normalise_name(right)
    if not a or not b:
        return False
    if a == b:
        return True
    a_corp = _without_corp(a)
    b_corp = _without_corp(b)
    if a_corp is None or b_corp is None:
        return False
    return bool(a_corp) and a_corp == b_corp


@dataclass(frozen=True)
class SicRow:
    ticker: str
    valid_from: date
    valid_to: date | None
    cik: str
    sic: str
    sic_description: str
    entity_name: str
    source_url: str
    retrieved_at: str
    status: str

    @property
    def confirmed(self) -> bool:
        return self.status == CONFIRMED and bool(self.sic) and bool(sic_group(self.sic))


def load_sic_table(path: Path | None = None) -> list[SicRow]:
    path = path or SIC_PATH
    if not path.exists():
        return []
    rows: list[SicRow] = []
    with path.open(newline="") as handle:
        for raw in csv.DictReader(handle):
            status = (raw.get("status") or "").strip()
            if status not in {CONFIRMED, TO_CONFIRM}:
                raise ValueError(f"SIC status {status!r} is not confirmed or to_confirm")
            valid_to = (raw.get("valid_to") or "").strip()
            rows.append(
                SicRow(
                    ticker=(raw.get("ticker") or "").strip(),
                    valid_from=date.fromisoformat((raw.get("valid_from") or "").strip()),
                    valid_to=date.fromisoformat(valid_to) if valid_to else None,
                    cik=(raw.get("cik") or "").strip(),
                    sic=(raw.get("sic") or "").strip(),
                    sic_description=(raw.get("sic_description") or "").strip(),
                    entity_name=(raw.get("entity_name") or "").strip(),
                    source_url=(raw.get("source_url") or "").strip(),
                    retrieved_at=(raw.get("retrieved_at") or "").strip(),
                    status=status,
                )
            )
    return rows


def sic_sha256(path: Path | None = None) -> str | None:
    path = path or SIC_PATH
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def industry_labels(rows: list[SicRow]) -> dict[str, str]:
    """Confirmed 3-digit groups. A ticker with two different groups is unlabeled."""
    grouped: dict[str, set[str]] = {}
    for row in rows:
        if not row.confirmed:
            continue
        grouped.setdefault(row.ticker, set()).add(sic_group(row.sic))
    return {ticker: next(iter(groups)) for ticker, groups in grouped.items() if len(groups) == 1}


def label_on(rows: list[SicRow], ticker: str, day: date) -> str:
    """The confirmed 3-digit group covering ``day``. Empty when that span has none."""
    groups = {
        sic_group(row.sic)
        for row in rows
        if row.ticker == ticker
        and row.confirmed
        and row.valid_from <= day
        and (row.valid_to is None or day < row.valid_to)
    }
    if len(groups) == 1:
        return next(iter(groups))
    return ""


def parse_cik_lookup(payload: str) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """``cik-lookup-data.txt`` as exact names and corporation-stripped names.

    A line is ``NAME:CIK:``. The stripped index is used only when the name we
    are resolving itself ends in corporation or corp.
    """
    exact: dict[str, set[str]] = {}
    stripped: dict[str, set[str]] = {}
    for line in payload.splitlines():
        name, _sep, rest = line.partition(":")
        cik_text = rest.split(":", 1)[0].strip()
        if not name.strip() or not cik_text.isdigit():
            continue
        key = normalise_name(name)
        if not key:
            continue
        cik = str(int(cik_text))
        exact.setdefault(key, set()).add(cik)
        bare = _without_corp(key)
        if bare:
            stripped.setdefault(bare, set()).add(cik)
    return exact, stripped


def ciks_for_names(
    exact: dict[str, set[str]],
    stripped: dict[str, set[str]],
    names: list[str],
) -> set[str]:
    """CIKs whose lookup name matches. A bare name does not collect ``Corp`` hits."""
    found: set[str] = set()
    for name in names:
        key = normalise_name(name)
        if not key:
            continue
        found |= exact.get(key, set())
        bare = _without_corp(key)
        if bare is not None:
            found |= exact.get(bare, set())
            found |= stripped.get(bare, set())
    return found


def name_on(current: str, former: list[dict[str, str]], day: date) -> str:
    """The submissions name in effect on ``day``. ``former`` rows have from/to."""
    for item in former:
        start_text = str(item.get("from") or "")[:10]
        end_text = str(item.get("to") or "")[:10]
        try:
            start = date.fromisoformat(start_text) if start_text else date.min
            end = date.fromisoformat(end_text) if end_text else date.max
        except ValueError:
            continue
        if start <= day <= end and item.get("name"):
            return str(item["name"])
    return current


def confirm_span(
    *,
    open_on_snapshot: bool,
    index_names: list[str],
    ticker_cik: str | None,
    valid_from: date,
    valid_to: date | None,
    candidates: dict[str, dict[str, object]],
) -> dict[str, str]:
    """Confirm one span from 10-K filings. No network.

    ``company_tickers`` (``ticker_cik``) is used only when the span is still
    open. A closed span uses ``candidates``, which the caller filled from
    EDGAR name history. Confirmation needs a 10-K whose period is inside
    ``[valid_from, valid_to)`` and whose name on that date matches an index name.
    """
    pool = [str(cik) for cik in candidates]
    if open_on_snapshot and ticker_cik and str(int(ticker_cik)) not in pool:
        pool.insert(0, str(int(ticker_cik)))
    if not open_on_snapshot and ticker_cik:
        listed = str(int(ticker_cik))
        if listed not in candidates:
            pool = [cik for cik in pool if cik != listed]
    matched: list[tuple[str, str]] = []
    for cik in pool:
        info = candidates.get(cik) or {}
        current = str(info.get("entity_name") or "")
        former = info.get("former") or []
        former_rows = former if isinstance(former, list) else []
        filings = info.get("filings") or []
        filing_rows = filings if isinstance(filings, list) else []
        for filing in filing_rows:
            form = str(filing.get("form") or "")
            if not form.startswith("10-K"):
                continue
            period = filing.get("report_date")
            if not isinstance(period, date):
                continue
            if period < valid_from or (valid_to is not None and period >= valid_to):
                continue
            filed_as = name_on(current, former_rows, period)
            if any(names_match(filed_as, candidate) for candidate in index_names):
                matched.append((cik, filed_as))
                break
    unique = list(dict.fromkeys(cik for cik, _name in matched))
    if len(unique) != 1:
        return {"status": TO_CONFIRM}
    cik = unique[0]
    filed_as = next(name for matched_cik, name in matched if matched_cik == cik)
    info = candidates.get(cik) or {}
    sic = str(info.get("sic") or "")
    if not sic_group(sic):
        return {"status": TO_CONFIRM, "cik": cik, "entity_name": filed_as}
    return {
        "status": CONFIRMED,
        "cik": cik,
        "sic": sic,
        "sic_description": str(info.get("sic_description") or ""),
        "entity_name": filed_as,
        "source_url": submissions_url(cik),
    }


def apply_fdic_bank(result: dict[str, str], record: dict[str, str] | None) -> dict[str, str]:
    """SIC group 602 from a BankFind record, only when SEC did not confirm the span."""
    if result.get("status") == CONFIRMED or not record:
        return result
    url = record.get("url") or ""
    if not url.startswith("https://banks.data.fdic.gov/"):
        return result
    return {
        "status": CONFIRMED,
        "cik": "",
        "sic": "602",
        "sic_description": "Commercial Banks",
        "entity_name": record.get("name") or "",
        "source_url": url,
    }


def matching_display_ciks(hits: list[tuple[str, str]], candidate: str) -> set[str]:
    """CIKs whose EDGAR display name is the candidate, not a mention in the text."""
    found: set[str] = set()
    for cik, display_name in hits:
        digits = "".join(character for character in str(cik) if character.isdigit())
        head = display_name.split("(", 1)[0].strip()
        if digits and names_match(candidate, head):
            found.add(str(int(digits)))
    return found


def submissions_url(cik: str) -> str:
    return f"https://data.sec.gov/submissions/CIK{str(cik).zfill(10)}.json"


def build_sic_rows(
    spans: list[MembershipSpan],
    *,
    resolved: dict[str, dict[str, str]],
    retrieved_at: str,
) -> list[dict[str, str]]:
    """One CSV row per span. ``resolved`` is ticker -> SEC fields, or empty.

    ``resolved`` values that are confirmed already matched an entity name.
    Anything else is written ``to_confirm`` with no invented SIC.
    """
    rows: list[dict[str, str]] = []
    for span in spans:
        info = resolved.get(f"{span.ticker}|{span.joined.isoformat()}") or resolved.get(span.ticker) or {}
        sic = (info.get("sic") or "").strip()
        cik = (info.get("cik") or "").strip()
        source = (info.get("source_url") or "").strip()
        fdic = source.startswith("https://banks.data.fdic.gov/")
        confirmed = info.get("status") == CONFIRMED and bool(sic_group(sic)) and (bool(cik) or fdic)
        rows.append(
            {
                "ticker": span.ticker,
                "valid_from": span.joined.isoformat(),
                "valid_to": span.left.isoformat() if span.left else "",
                "cik": cik if confirmed and cik else "",
                "sic": sic if confirmed else "",
                "sic_description": (info.get("sic_description") or "") if confirmed else "",
                "entity_name": (info.get("entity_name") or "") if confirmed else "",
                "source_url": (source or submissions_url(cik)) if confirmed else "",
                "retrieved_at": retrieved_at,
                "status": CONFIRMED if confirmed else TO_CONFIRM,
            }
        )
    return rows


def reference_appendix(
    *,
    identity_rows: list[dict[str, str]],
    leaver_rows: list[dict[str, str]],
    sic_rows: list[SicRow],
    in_scope: set[str],
    digest: str | None,
) -> dict[str, object]:
    """Lists the coverage report adds. No performance figure."""
    flagged = [
        {"ticker": row.ticker, "sic": row.sic, "entity_name": row.entity_name, "status": row.status}
        for row in sic_rows
        if row.ticker in in_scope and row.sic in FLAGGED_SIC
    ]
    confirmed = {row.ticker for row in sic_rows if row.confirmed}
    pending = {row.ticker for row in sic_rows if not row.confirmed}
    missing = sorted(
        ticker
        for ticker in in_scope
        if ticker not in confirmed or ticker in pending
    )
    return {
        "sic_sha256": digest,
        "identity_to_confirm": identity_rows,
        "leavers_to_confirm": leaver_rows,
        "sic_unconfirmed": missing,
        "sic_flagged": flagged,
    }


def confirm_member(
    *,
    in_company_tickers: bool,
    cik: str,
    submissions: dict[str, str],
    candidate_name: str,
) -> dict[str, str]:
    """Confirm one ticker from a submissions record. No network.

    A current ``company_tickers.json`` row is confirmed from that record.
    A leaver is confirmed only when ``candidate_name`` matches the SEC entity
    name. Otherwise the result is ``to_confirm`` and carries no SIC.
    """
    entity = str(submissions.get("name") or "")
    sic = str(submissions.get("sic") or "")
    description = str(submissions.get("sicDescription") or "")
    named = in_company_tickers or names_match(candidate_name, entity)
    if not named:
        return {"status": TO_CONFIRM}
    if not cik or not sic_group(sic):
        # The entity matched, but SEC published no code. Do not invent one.
        return {"status": TO_CONFIRM, "cik": str(cik)} if cik else {"status": TO_CONFIRM}
    return {
        "status": CONFIRMED,
        "cik": str(cik),
        "sic": sic,
        "sic_description": description,
        "entity_name": entity,
    }


def share_rename_cik(
    resolved: dict[str, dict[str, str]],
    links: list[tuple[str, str]],
) -> None:
    """A confirmed rename uses one CIK on both tickers. It does not invent a SIC."""
    for _ in range(len(links) + 1):
        for old, new in links:
            donor = None
            if resolved.get(old, {}).get("status") == CONFIRMED and resolved.get(new, {}).get("status") != CONFIRMED:
                donor, target = old, new
            elif resolved.get(new, {}).get("status") == CONFIRMED and resolved.get(old, {}).get("status") != CONFIRMED:
                donor, target = new, old
            else:
                continue
            copied = dict(resolved[donor])
            copied["status"] = CONFIRMED
            resolved[target] = copied
