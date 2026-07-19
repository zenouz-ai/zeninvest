#!/usr/bin/env python3
"""Weekly trade-loss baseline snapshot CLI (US-10.4).

Usage:
    poetry run python scripts/trade_loss_baseline_snapshot.py
    poetry run python scripts/trade_loss_baseline_snapshot.py --window-days 30
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.agents.reporting.trade_loss_review import write_baseline_snapshot
from src.data.database import get_session


def main() -> int:
    parser = argparse.ArgumentParser(description="Write trade-loss baseline review snapshot JSON")
    parser.add_argument("--window-days", type=int, default=30)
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
        )
    finally:
        session.close()

    print(f"Wrote {out_path}")
    if args.stdout:
        print(json.dumps(json.loads(out_path.read_text()), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
