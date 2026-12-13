"""Build the S&P 500 leaver list and the SEC SIC file.

Prints counts only. The EDGAR address is never printed.
Unconfirmed rows stay ``to_confirm``. This does not download prices.

    poetry run python scripts/build_us142_reference.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from scripts.eodhd_leaver_check import PINNED_SHA256, read_snapshots
from src.agents.research.sec_search import SUBMISSIONS_URL_TEMPLATE, fetch_company_tickers, sec_user_agent
from src.backtesting.identity import IdentityMap, default_identity_path, load_identity
from src.backtesting.io import warmup_origin
from src.backtesting.leavers import LEAVERS_PATH, classify_leave_metadata, leave_record
from src.backtesting.sic import (
    SIC_PATH,
    apply_fdic_bank,
    build_sic_rows,
    ciks_for_names,
    confirm_span,
    normalise_name,
    parse_cik_lookup,
)
from src.backtesting.universe import MembershipSpan, intervals_from_snapshots

ROOT = Path(__file__).resolve().parents[1]
MEMBERSHIP_CSV = ROOT / "data" / "backtest" / "sp500_membership.csv"
CACHE = Path("/tmp/us142_sec")
WINDOW_START = date(2012, 1, 1)
WINDOW_END = date(2026, 8, 18)
RETRIEVED_AT = "2026-09-29"
CIK_LOOKUP_URL = "https://www.sec.gov/Archives/edgar/cik-lookup-data.txt"
FDIC_BANKS = {
    "SBNY": {
        "name": "Signature Bank",
        "url": "https://banks.data.fdic.gov/bankfind-suite/bankfind/details/57053",
    },
    "FRC": {
        "name": "First Republic Bank",
        "url": "https://banks.data.fdic.gov/bankfind-suite/bankfind/details/59017",
    },
}
_LAST_REQUEST = 0.0


def _pause() -> None:
    global _LAST_REQUEST
    wait = 0.12 - (time.time() - _LAST_REQUEST)
    if wait > 0:
        time.sleep(wait)
    _LAST_REQUEST = time.time()


def _cached_get(url: str, *, client: httpx.Client) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (hashlib.sha256(url.encode()).hexdigest() + ".body")
    if path.exists():
        return path.read_text(errors="replace")
    _pause()
    response = client.get(url, headers={"User-Agent": sec_user_agent(), "Accept-Encoding": "gzip, deflate"})
    if response.status_code == 429:
        time.sleep(2)
        _pause()
        response = client.get(url, headers={"User-Agent": sec_user_agent(), "Accept-Encoding": "gzip, deflate"})
    if response.status_code != 200:
        return ""
    path.write_text(response.text)
    return response.text


def _submissions(cik: str, client: httpx.Client) -> dict:
    url = SUBMISSIONS_URL_TEMPLATE.format(cik=str(cik).zfill(10))
    body = _cached_get(url, client=client)
    if not body:
        return {}
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {}


def _ticker_row(ticker: str, tickers_map: dict) -> dict:
    for key in (ticker, ticker.replace(".", "-"), ticker.replace("-", ".")):
        row = tickers_map.get(key.upper())
        if row:
            return row
    return {}


def _span_open(span: MembershipSpan) -> bool:
    return span.left is None or span.left > WINDOW_END


def _identity_name(identity: IdentityMap, span: MembershipSpan) -> str:
    row = identity.mapping_on(span.ticker, span.joined)
    if row is None and span.left is not None:
        row = identity.mapping_on(span.ticker, span.left - timedelta(days=1))
    return row.eodhd_name if row is not None else ""


def _index_names(
    span: MembershipSpan,
    identity: IdentityMap,
    tickers_map: dict,
    active: dict[str, str],
    delisted: dict[str, str],
) -> list[str]:
    """Names of the index company. A closed span never uses today's holder."""
    names: list[str] = []
    named = _identity_name(identity, span)
    if named:
        names.append(named)
    code = span.ticker.upper().replace(".", "-")
    if _span_open(span):
        title = str((_ticker_row(span.ticker, tickers_map).get("title")) or "")
        if title:
            names.append(title)
        return names
    historical = delisted.get(code, "")
    current = active.get(code, "")
    if historical and historical != current and not _active_name_elsewhere(historical, code, active):
        names.append(historical)
    return names


def _active_name_elsewhere(name: str, code: str, active: dict[str, str]) -> bool:
    """True when a delisted label is the live name of a different ticker."""
    key = normalise_name(name, strip_leading_the=False)
    if not key:
        return False
    for other, other_name in active.items():
        if other != code and normalise_name(other_name, strip_leading_the=False) == key:
            return True
    return False


def _symbol_lists() -> tuple[dict[str, str], dict[str, str]]:
    """Active and delisted US names. The token is not written or printed."""
    cache = CACHE / "eodhd_codes.json"
    if cache.exists():
        saved = json.loads(cache.read_text())
        return saved.get("active") or {}, saved.get("delisted") or {}
    token = os.environ.get("EODHD_API_TOKEN", "").strip()
    if not token:
        env_path = ROOT / ".env"
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                if line.startswith("EODHD_API_TOKEN="):
                    token = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if not token:
        print("symbol_lists unavailable", flush=True)
        return {}, {}
    lists: dict[str, dict[str, str]] = {}
    with httpx.Client(timeout=120) as client:
        for key, extra in (("active", {}), ("delisted", {"delisted": "1"})):
            response = client.get(
                "https://eodhd.com/api/exchange-symbol-list/US",
                params={"api_token": token, "fmt": "json", **extra},
            )
            if response.status_code != 200:
                print(f"symbol_lists http {response.status_code}", flush=True)
                return {}, {}
            payload = response.json()
            lists[key] = {
                str(item.get("Code") or "").upper(): str(item.get("Name") or "")
                for item in payload
                if item.get("Code")
            }
    cache.write_text(json.dumps(lists))
    return lists["active"], lists["delisted"]


def _blocks(cik: str, client: httpx.Client, *, page_archive: bool) -> tuple[dict, list[dict]]:
    submissions = _submissions(cik, client)
    blocks = [((submissions.get("filings") or {}).get("recent") or {})]
    if not page_archive:
        return submissions, blocks
    for extra in ((submissions.get("filings") or {}).get("files") or []):
        name = str(extra.get("name") or "")
        if not name:
            continue
        body = _cached_get(f"https://data.sec.gov/submissions/{name}", client=client)
        if not body:
            continue
        try:
            blocks.append(json.loads(body))
        except json.JSONDecodeError:
            continue
    return submissions, blocks


def _dated(value: object) -> date | None:
    text = str(value or "")[:10]
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _filing_dicts(cik: str, blocks: list[dict]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for block in blocks:
        forms = block.get("form") or []
        dates = block.get("filingDate") or []
        reports = block.get("reportDate") or []
        accessions = block.get("accessionNumber") or []
        documents = block.get("primaryDocument") or []
        items = block.get("items") or []
        for index, form in enumerate(forms):
            if index >= len(dates) or index >= len(accessions):
                continue
            accession = str(accessions[index])
            document = str(documents[index]) if index < len(documents) else ""
            rows.append(
                {
                    "form": str(form),
                    "filing_date": _dated(dates[index]),
                    "report_date": _dated(reports[index]) if index < len(reports) else None,
                    "items": str(items[index]) if index < len(items) else "",
                    "url": _document_url(cik, accession, document),
                }
            )
    return rows


def _document_url(cik: str, accession: str, document: str) -> str:
    stem = accession.replace("-", "")
    numeric = str(int(cik))
    if document:
        return f"https://www.sec.gov/Archives/edgar/data/{numeric}/{stem}/{document}"
    return f"https://www.sec.gov/Archives/edgar/data/{numeric}/{stem}/{accession}.txt"


def _write_csv(path: Path, rows: list[dict[str, str]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _rewrite_identity_sources(sources: dict[str, tuple[str, str]]) -> int:
    """Replace https and to_confirm sources from the leave classification.

    ``eodhd_symbol_list`` rows are the symbol-list evidence and stay as they are.
    A classification that is not this row's kind goes back to ``to_confirm``.
    """
    path = default_identity_path()
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    changed = 0
    for row in rows:
        if (row.get("source") or "") == "eodhd_symbol_list":
            continue
        kind = row.get("kind") or ""
        if kind not in {"rename", "failed"}:
            continue
        found = sources.get(row.get("ticker") or "")
        new_source = "to_confirm"
        if found:
            found_kind, url = found
            if found_kind == kind and url.startswith("https://"):
                new_source = url
        if (row.get("source") or "") != new_source:
            row["source"] = new_source
            changed += 1
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return changed


def _candidate(cik: str, client: httpx.Client, *, page_archive: bool) -> tuple[dict[str, object], list[dict[str, object]]]:
    submissions, blocks = _blocks(cik, client, page_archive=page_archive)
    filings = _filing_dicts(cik, blocks)
    former = [
        {"name": str(item.get("name") or ""), "from": str(item.get("from") or ""), "to": str(item.get("to") or "")}
        for item in (submissions.get("formerNames") or [])
        if isinstance(item, dict)
    ]
    record = {
        "entity_name": str(submissions.get("name") or ""),
        "former": former,
        "filings": filings,
        "sic": str(submissions.get("sic") or ""),
        "sic_description": str(submissions.get("sicDescription") or ""),
    }
    return record, filings


def _needs_archive(filings: list[dict[str, object]], span: MembershipSpan) -> bool:
    for filing in filings:
        if not str(filing.get("form") or "").startswith("10-K"):
            continue
        period = filing.get("report_date")
        if not isinstance(period, date):
            continue
        if period >= span.joined and (span.left is None or period < span.left):
            return False
    return True


def _resolve_spans(
    spans: list[MembershipSpan],
    identity: IdentityMap,
    tickers_map: dict,
    active: dict[str, str],
    delisted: dict[str, str],
    exact: dict[str, set[str]],
    stripped: dict[str, set[str]],
    client: httpx.Client,
) -> tuple[dict[str, dict[str, str]], dict[str, list[dict[str, object]]]]:
    resolved: dict[str, dict[str, str]] = {}
    filings_by_cik: dict[str, list[dict[str, object]]] = {}
    loaded: dict[str, dict[str, object]] = {}
    paged: set[str] = set()

    def ensure(cik: str, page: bool) -> None:
        if cik in loaded and (cik in paged or not page):
            return
        record, filings = _candidate(cik, client, page_archive=page)
        loaded[cik] = record
        filings_by_cik[cik] = filings
        if page:
            paged.add(cik)

    for index, span in enumerate(spans, start=1):
        names = _index_names(span, identity, tickers_map, active, delisted)
        open_span = _span_open(span)
        ticker_cik = ""
        if open_span:
            raw = _ticker_row(span.ticker, tickers_map).get("cik_str")
            if raw is not None:
                ticker_cik = str(int(raw))
        pool = ciks_for_names(exact, stripped, names)
        if open_span and ticker_cik:
            pool.add(ticker_cik)
        candidates: dict[str, dict[str, object]] = {}
        for cik in sorted(pool):
            ensure(cik, False)
            if not open_span or _needs_archive(filings_by_cik.get(cik) or [], span):
                ensure(cik, True)
            candidates[cik] = loaded[cik]
        result = confirm_span(
            open_on_snapshot=open_span,
            index_names=names,
            ticker_cik=ticker_cik or None,
            valid_from=span.joined,
            valid_to=span.left,
            candidates=candidates,
        )
        if not open_span and span.ticker in FDIC_BANKS:
            result = apply_fdic_bank(result, FDIC_BANKS[span.ticker])
        resolved[f"{span.ticker}|{span.joined.isoformat()}"] = result
        if index % 50 == 0:
            print(f"resolved {index}/{len(spans)}", flush=True)
    return resolved, filings_by_cik


def _classify_leaves(
    leaves: list[MembershipSpan],
    spans: list[MembershipSpan],
    resolved: dict[str, dict[str, str]],
    filings_by_cik: dict[str, list[dict[str, object]]],
) -> tuple[list[dict[str, str]], dict[str, tuple[str, str]]]:
    rows: list[dict[str, str]] = []
    sources: dict[str, tuple[str, str]] = {}
    for index, span in enumerate(leaves, start=1):
        info = resolved.get(f"{span.ticker}|{span.joined.isoformat()}") or {}
        span_cik = str(info.get("cik") or "")
        joiner = ""
        if span.left is not None and span_cik:
            for other in spans:
                if other.ticker == span.ticker or other.joined != span.left:
                    continue
                other_info = resolved.get(f"{other.ticker}|{other.joined.isoformat()}") or {}
                other_cik = str(other_info.get("cik") or "")
                if other_info.get("status") != "confirmed":
                    continue
                if other_cik and str(int(other_cik)) == str(int(span_cik)):
                    joiner = other_cik
                    break
        filings = filings_by_cik.get(str(int(span_cik))) if span_cik else []
        fdic = FDIC_BANKS.get(span.ticker, {}).get("url") if span.ticker in FDIC_BANKS else None
        kind, source = classify_leave_metadata(
            leave=span.left or WINDOW_END,
            filings=filings or [],
            span_cik=span_cik or None,
            same_day_joiner_cik=joiner or None,
            fdic_url=fdic,
        )
        rows.append(leave_record(span, kind=kind, source=source))
        sources[span.ticker] = (kind, source)
        if index % 50 == 0:
            print(f"leavers {index}/{len(leaves)}", flush=True)
    return rows, sources


def main() -> None:
    payload = MEMBERSHIP_CSV.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if digest != PINNED_SHA256:
        raise SystemExit("Membership file hash does not match the pinned S&P file")
    origin = warmup_origin(datetime(WINDOW_START.year, WINDOW_START.month, WINDOW_START.day)).date()
    spans = intervals_from_snapshots(read_snapshots(MEMBERSHIP_CSV), index="SP500")
    in_scope = [
        span for span in spans
        if span.joined <= WINDOW_END and (span.left is None or span.left > origin)
    ]
    leaves = [
        span for span in spans
        if span.left is not None and WINDOW_START <= span.left <= WINDOW_END
    ]
    identity = load_identity()
    print(f"in_scope_spans {len(in_scope)} leaves {len(leaves)}", flush=True)
    tickers_map = fetch_company_tickers()
    active, delisted = _symbol_lists()
    print(f"symbol_lists active {len(active)} delisted {len(delisted)}", flush=True)
    with httpx.Client(timeout=40) as client:
        lookup_body = _cached_get(CIK_LOOKUP_URL, client=client)
        exact, stripped = parse_cik_lookup(lookup_body)
        print(f"cik_lookup_names {len(exact)}", flush=True)
        resolved, filings_by_cik = _resolve_spans(
            in_scope, identity, tickers_map, active, delisted, exact, stripped, client
        )
        sic_rows = build_sic_rows(in_scope, resolved=resolved, retrieved_at=RETRIEVED_AT)
        leaver_rows, identity_sources = _classify_leaves(
            leaves, in_scope, resolved, filings_by_cik
        )
    _write_csv(
        SIC_PATH,
        sic_rows,
        ["ticker", "valid_from", "valid_to", "cik", "sic", "sic_description", "entity_name", "source_url", "retrieved_at", "status"],
    )
    _write_csv(LEAVERS_PATH, leaver_rows, ["ticker", "left", "joined", "kind", "source"])
    filled = _rewrite_identity_sources(identity_sources)
    confirmed = sum(1 for row in sic_rows if row["status"] == "confirmed")
    sic_pending = sum(1 for row in sic_rows if row["status"] == "to_confirm")
    leave_pending = sum(1 for row in leaver_rows if row["kind"] == "to_confirm" or row["source"] == "to_confirm")
    by_kind: dict[str, int] = {}
    for row in leaver_rows:
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
    flagged: dict[str, int] = {}
    for row in sic_rows:
        if row["sic"] in {"6770", "9995"}:
            flagged[row["sic"]] = flagged.get(row["sic"], 0) + 1
    print(f"sic_rows {len(sic_rows)} sic_confirmed {confirmed} sic_to_confirm {sic_pending}")
    print(f"flagged_sic {flagged}")
    print(f"leavers {len(leaver_rows)} leavers_to_confirm {leave_pending} by_kind {by_kind}")
    print(f"identity_sources_filled {filled}")


if __name__ == "__main__":
    main()
