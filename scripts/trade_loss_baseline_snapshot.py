#!/usr/bin/env python3
"""Weekly trade-loss baseline snapshot CLI (US-10.4).

Usage:
    poetry run python scripts/trade_loss_baseline_snapshot.py
    poetry run python scripts/trade_loss_baseline_snapshot.py --window-days 30
    poetry run python scripts/trade_loss_baseline_snapshot.py --as-of 2026-09-08 --stdout
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time, timezone
from pathlib import Path

from src.agents.reporting.trade_loss_review import write_baseline_snapshot
from src.data.database import get_session


def _parse_as_of(value: str) -> datetime:
    """Parse an ISO date/datetime; date-only values include the full UTC day."""
    try:
        if "T" not in value:
            return datetime.combine(date.fromisoformat(value), time.max, tzinfo=timezone.utc)
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD or an ISO-8601 datetime") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def main() -> int:
    parser = argparse.ArgumentParser(description="Write trade-loss baseline review snapshot JSON")
    parser.add_argument("--window-days", type=int, default=30)
    parser.add_argument(
        "--as-of",
        type=_parse_as_of,
        default=None,
        help="Historical UTC cutoff (YYYY-MM-DD or ISO-8601 datetime)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/trade_loss_review"),
        help="Directory for snapshot_YYYY-MM-DD.json",
    )
    parser.add_argument(
        "--baseline-fixture",
        type=Path,
        default=None,
        help="Override frozen baseline JSON (default: fixtures/dev/trade_loss_review_baseline_2026-07-11.json)",
    )
    parser.add_argument("--stdout", action="store_true", help="Print JSON to stdout instead of only writing file")
    args = parser.parse_args()

    session = get_session()
    try:
        out_path = write_baseline_snapshot(
            session,
            output_dir=args.output_dir,
            window_days=args.window_days,
            baseline_path=args.baseline_fixture,
            reference_ts=args.as_of,
        )
    finally:
        session.close()

    print(f"Wrote {out_path}", file=sys.stderr if args.stdout else sys.stdout)
    if args.stdout:
        print(json.dumps(json.loads(out_path.read_text()), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
