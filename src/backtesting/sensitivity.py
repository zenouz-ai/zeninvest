"""The pre-registered sensitivity grid. It is not run from a coverage report."""

from __future__ import annotations

from typing import Any

RANK_N_VALUES = (8, 12, 15)
CADENCES = ("monthly", "quarterly")
SLIPPAGE_BPS = (10, 15, 25)


def sensitivity_grid(*, exit_rank_mult: float = 2.0) -> list[dict[str, Any]]:
    """One cell per rank N, cadence, and slippage.

    Exit rank is ``exit_rank_mult × N`` in every cell. The default multiplier
    is 2, so the exit ranks are 16, 24, and 30.
    """
    cells: list[dict[str, Any]] = []
    for rank_n in RANK_N_VALUES:
        exit_rank = exit_rank_mult * rank_n
        for cadence in CADENCES:
            for slippage in SLIPPAGE_BPS:
                cells.append(
                    {
                        "rank_n": rank_n,
                        "exit_rank_mult": exit_rank_mult,
                        "exit_rank": exit_rank,
                        "rebalance": cadence,
                        "slippage_bps": slippage,
                    }
                )
    return cells
