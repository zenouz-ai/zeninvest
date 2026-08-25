"""Regression checks for statistics generated into the working paper."""

import math

import pytest

from scripts.paper_figures import (
    REPO_ROOT,
    _display_path,
    fisher_exact_2x2,
    two_sample_proportion_mde,
)
from src.learning.evaluation.power import Z_SUM


def test_like_for_like_fisher_values_match_paper() -> None:
    assert fisher_exact_2x2(18, 52, 23, 31) == pytest.approx(0.0558601356)
    assert fisher_exact_2x2(8, 62, 20, 34) == pytest.approx(0.0010160452)


def test_two_sample_win_rate_mde_matches_paper() -> None:
    pooled_rate = (18 + 23) / (70 + 54)
    mde = two_sample_proportion_mde(pooled_rate, 70, 54, Z_SUM)

    assert mde * 100 == pytest.approx(23.87140985)
    assert math.isinf(two_sample_proportion_mde(pooled_rate, 0, 54, Z_SUM))


def test_generated_path_display_handles_repo_and_external_directories(tmp_path) -> None:
    assert _display_path(REPO_ROOT / "papers" / "example.png") == "papers/example.png"
    assert _display_path(tmp_path / "example.png") == str((tmp_path / "example.png").resolve())
