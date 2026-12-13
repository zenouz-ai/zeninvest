"""Resumable daily-bar backfill for the US-14.1 ranking cache.

Reads yfinance, writes ``market_data_cache`` rows of type ``daily_bars``.
Does not place orders. A series is refreshed when its latest bar is older
than the previous weekday, not merely when the 400-day retention TTL is
still valid. Safe to re-run.

    poetry run python scripts/backfill_ohlcv_cache.py --limit 50 --sleep 0.5
"""

from __future__ import annotations

import argparse

from src.agents.ranking.service import FX_RATES, FX_TICKER, refresh_stale_daily_bars, store_market_payload
from src.utils.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill daily_bars for universe ranking")
    parser.add_argument("--limit", type=int, default=0, help="Max tickers to fetch this run (0 = all stale)")
    parser.add_argument("--sleep", type=float, default=0.5, help="Seconds between yfinance calls")
    parser.add_argument("--usd-gbp", type=float, default=None, help="GBP per 1 USD to cache as fx_rates")
    args = parser.parse_args()
    settings = get_settings()

    if args.usd_gbp is not None and args.usd_gbp > 0:
        store_market_payload(
            FX_TICKER,
            FX_RATES,
            {"rates": {"USD": args.usd_gbp}},
            settings.cache_ttl_hours(FX_RATES),
        )
        print(f"cached USD fx rate {args.usd_gbp}")

    result = refresh_stale_daily_bars(sleep_s=args.sleep, limit=args.limit, include_missing=True)
    print(
        f"done updated={result['updated']} skipped={result['skipped']} failed={result['failed']}"
    )


if __name__ == "__main__":
    main()
