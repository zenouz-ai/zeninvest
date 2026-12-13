"""EODHD bar loader. Tests pass a fake opener; nothing here runs during pytest.

The token is read from ``EODHD_API_TOKEN`` by the caller and is never logged.
Only a confirmed identity-map code is fetched, never a bare membership ticker.
The listed name must match ``eodhd_name`` before any bar file is written.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from src.backtesting.identity import IdentityMap, IdentityRow

EODHD_ORIGIN = "https://eodhd.com"
SYMBOL_LIST_URL = "https://eodhd.com/api/exchange-symbol-list/US"
EOD_URL = "https://eodhd.com/api/eod"
DIV_URL = "https://eodhd.com/api/div"
SPLITS_URL = "https://eodhd.com/api/splits"
Opener = Callable[[str], Any]


def _check_eodhd_url(url: str) -> str:
    """Refuse anything that is not an https URL on eodhd.com."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "eodhd.com" or not url.startswith(f"{EODHD_ORIGIN}/"):
        raise ValueError("Refusing to open a URL outside https://eodhd.com")
    return url


def _open_eodhd(url: str):
    checked = _check_eodhd_url(url)
    # Only https://eodhd.com URLs reach this line; _check_eodhd_url rejects every other scheme and host.
    return urllib.request.urlopen(checked, timeout=120)  # nosec B310

_LIST_CACHE: dict[str, str] | None = None


def request_symbol(code: str) -> str:
    """Symbol-list ``Code`` plus the US exchange suffix the EOD path expects."""
    text = code.strip()
    if "." in text:
        return text
    return f"{text}.US"


def _read(url: str, opener: Opener) -> bytes:
    try:
        with opener(url) as response:
            payload = response.read()
            return payload if isinstance(payload, bytes) else bytes(payload)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"EODHD request failed: HTTP {exc.code}") from None


def _url(base: str, token: str, params: dict[str, str]) -> str:
    query = dict(params)
    query["api_token"] = token
    query["fmt"] = "json"
    return f"{base}?{urllib.parse.urlencode(query)}"


def lookup_names(token: str, opener: Opener | None = None, *, refresh: bool = False) -> dict[str, str]:
    """Exact ``Code`` to ``Name`` from the US active and delisted lists."""
    global _LIST_CACHE
    if _LIST_CACHE is not None and not refresh:
        return _LIST_CACHE
    opener = opener or _open_eodhd
    names: dict[str, str] = {}
    for delisted in (False, True):
        params = {"api_token": token, "fmt": "json"}
        if delisted:
            params["delisted"] = "1"
        url = f"{SYMBOL_LIST_URL}?{urllib.parse.urlencode(params)}"
        payload = json.loads(_read(url, opener).decode("utf-8"))
        for item in payload:
            code = str(item.get("Code") or "")
            if code:
                names[code] = str(item.get("Name") or "")
    _LIST_CACHE = names
    return names


def clear_name_cache() -> None:
    global _LIST_CACHE
    _LIST_CACHE = None


def _fetch_json(token: str, base: str, params: dict[str, str], opener: Opener) -> list[dict[str, Any]]:
    payload = json.loads(_read(_url(base, token, params), opener).decode("utf-8"))
    if isinstance(payload, dict):
        raise RuntimeError("EODHD returned an error object, not a bar list")
    return list(payload)


def names_match(listed: str, expected: str) -> bool:
    return listed.strip() == expected.strip() and bool(expected.strip())


def fetch_confirmed_bars(
    row: IdentityRow,
    *,
    token: str,
    start: date,
    end: date,
    cache_dir: Path,
    opener: Opener | None = None,
    names: dict[str, str] | None = None,
) -> Path:
    """Cache unadjusted OHLCV plus dividends and splits for one confirmed code.

    Raises before any price request when the row is not confirmed or the
    listed name differs from ``eodhd_name``. The membership ticker is not used.
    """
    if row.status != "confirmed" or not row.eodhd_code:
        raise ValueError(f"Refusing to fetch {row.ticker}: mapping is not confirmed")
    opener = opener or _open_eodhd
    listed = (names if names is not None else lookup_names(token, opener)).get(row.eodhd_code, "")
    if not names_match(listed, row.eodhd_name):
        raise ValueError(
            f"Refusing to cache {row.eodhd_code}: listed name does not match the identity map"
        )
    symbol = request_symbol(row.eodhd_code)
    span = {"from": start.isoformat(), "to": end.isoformat()}
    bars = _fetch_json(token, f"{EOD_URL}/{symbol}", {**span, "period": "d", "order": "a"}, opener)
    dividends = _fetch_json(token, f"{DIV_URL}/{symbol}", span, opener)
    splits = _fetch_json(token, f"{SPLITS_URL}/{symbol}", span, opener)
    frame = _assemble(bars, dividends, splits)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{row.eodhd_code}.csv"
    frame.to_csv(path, index=False)
    path.with_suffix(".name").write_text(row.eodhd_name.strip() + "\n")
    return path


def _assemble(
    bars: list[dict[str, Any]],
    dividends: list[dict[str, Any]],
    splits: list[dict[str, Any]],
) -> pd.DataFrame:
    """Unadjusted OHLC. ``adjusted_close`` is ignored. Actions stay beside the close."""
    frame = pd.DataFrame(bars)
    if frame.empty:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume", "dividend", "stock_splits"])
    frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
    dividend_on = _action_map(dividends, "value", "dividend")
    split_on = _action_map(splits, "split", "stock_splits")
    frame["dividend"] = frame["date"].map(lambda stamp: dividend_on.get(pd.Timestamp(stamp).date(), 0.0))
    frame["stock_splits"] = frame["date"].map(lambda stamp: split_on.get(pd.Timestamp(stamp).date(), 0.0))
    keep = ["date", "open", "high", "low", "close", "volume", "dividend", "stock_splits"]
    return frame[keep].sort_values("date").reset_index(drop=True)


def _action_map(rows: list[dict[str, Any]], value_key: str, alt_key: str) -> dict[date, float]:
    out: dict[date, float] = {}
    for row in rows:
        raw_date = row.get("date") or row.get("Date")
        if not raw_date:
            continue
        day = date.fromisoformat(str(raw_date)[:10])
        raw_value = row.get(value_key, row.get(alt_key, 0.0))
        out[day] = _parse_action_value(raw_value)
    return out


def _parse_action_value(raw_value: Any) -> float:
    """A number, or an EODHD ratio such as ``4.000000/1.000000``.

    A ratio that cannot be parsed is recorded as zero, the same as a missing
    action. A split left at zero would skip the adjustment.
    """
    if raw_value is None or raw_value == "":
        return 0.0
    text = str(raw_value).strip()
    if "/" in text:
        left, right = text.split("/", 1)
        try:
            numerator = float(left)
            denominator = float(right)
        except ValueError:
            return 0.0
        if denominator == 0:
            return 0.0
        return numerator / denominator
    try:
        return float(text)
    except ValueError:
        return 0.0


def cached_name(path: Path) -> str | None:
    sidecar = path.with_suffix(".name")
    if not sidecar.exists():
        return None
    text = sidecar.read_text().strip()
    return text or None


def load_confirmed_caches(
    identity: IdentityMap,
    cache_dir: Path,
    start: datetime,
    end: datetime,
) -> dict[str, pd.DataFrame]:
    """Read cached bars for confirmed codes whose sidecar name matches.

    A missing sidecar or a different name is skipped. The membership ticker
    is never the file name unless it is the mapped code.
    """
    from src.backtesting.io import load_bars

    codes = []
    expected: dict[str, str] = {}
    for row in identity.rows:
        if not row.confirmed:
            continue
        path = cache_dir / f"{row.eodhd_code}.csv"
        if cached_name(path) != row.eodhd_name:
            continue
        if row.eodhd_code not in expected:
            codes.append(row.eodhd_code)
            expected[row.eodhd_code] = row.eodhd_name
    if not codes:
        return {}
    return load_bars(codes, start, end, data_dir=cache_dir, warmup_trading_days=0)


def rows_to_fetch(identity: IdentityMap) -> list[IdentityRow]:
    """Confirmed rows only, one per EODHD code. Unconfirmed rows are omitted."""
    seen: set[str] = set()
    chosen: list[IdentityRow] = []
    for row in identity.rows:
        if not row.confirmed or row.eodhd_code in seen:
            continue
        seen.add(row.eodhd_code)
        chosen.append(row)
    return chosen
