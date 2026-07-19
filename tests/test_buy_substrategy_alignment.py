"""Tests for sub-strategy BUY alignment gate (C8)."""

from __future__ import annotations

from dataclasses import dataclass

from src.agents.strategy.engine import StrategyEngine
from src.agents.strategy.factor import FactorScore
from src.agents.strategy.momentum import MomentumSignal
from src.utils.config import get_settings


@dataclass
class _SettingsProxy:
    _config: dict

    @property
    def buy_substrategy_alignment_enabled(self) -> bool:
        return bool(self._config["strategy"].get("buy_substrategy_alignment_enabled", False))

    @property
    def buy_alignment_require_momentum_buy(self) -> bool:
        return bool(self._config["strategy"].get("buy_alignment_require_momentum_buy", True))

    @property
    def buy_alignment_momentum_min_score(self) -> float:
        return float(self._config["strategy"].get("buy_alignment_momentum_min_score", 75))

    @property
    def buy_alignment_factor_min_composite(self) -> float:
        return float(self._config["strategy"].get("buy_alignment_factor_min_composite", 55))

    @property
    def buy_alignment_require_top_factor(self) -> bool:
        return bool(self._config["strategy"].get("buy_alignment_require_top_factor", False))


def _engine_with_config(**strategy_overrides) -> StrategyEngine:
    settings = get_settings()
    config = {"strategy": dict(settings._config.get("strategy", {}))}
    config["strategy"].update(strategy_overrides)
    engine = StrategyEngine.__new__(StrategyEngine)
    engine.settings = _SettingsProxy(_config=config)  # type: ignore[assignment]
    return engine


def test_buy_alignment_passes_when_momentum_and_factor_aligned() -> None:
    engine = _engine_with_config(buy_substrategy_alignment_enabled=True)
    sub_results = {
        "momentum": [
            MomentumSignal(
                ticker="GOOD_US_EQ",
                action="BUY",
                score=80,
                reasoning="strong",
                indicators={},
            )
        ],
        "factor": [
            FactorScore(
                ticker="GOOD_US_EQ",
                composite_score=70,
                value_score=60,
                quality_score=60,
                momentum_score=60,
                reasoning="ok",
                components={},
            )
        ],
        "top_factor": [],
    }

    aligned, reason = engine.evaluate_buy_alignment("GOOD_US_EQ", sub_results)

    assert aligned is True
    assert reason == ""


def test_buy_alignment_fails_on_weak_momentum() -> None:
    engine = _engine_with_config(buy_substrategy_alignment_enabled=True)
    sub_results = {
        "momentum": [
            MomentumSignal(
                ticker="WEAK_US_EQ",
                action="HOLD",
                score=60,
                reasoning="weak",
                indicators={},
            )
        ],
        "factor": [
            FactorScore(
                ticker="WEAK_US_EQ",
                composite_score=70,
                value_score=60,
                quality_score=60,
                momentum_score=60,
                reasoning="ok",
                components={},
            )
        ],
        "top_factor": [],
    }

    aligned, reason = engine.evaluate_buy_alignment("WEAK_US_EQ", sub_results)

    assert aligned is False
    assert "momentum" in reason.lower()


def test_buy_alignment_fails_on_low_factor_composite() -> None:
    engine = _engine_with_config(buy_substrategy_alignment_enabled=True)
    sub_results = {
        "momentum": [
            MomentumSignal(
                ticker="LOWF_US_EQ",
                action="BUY",
                score=80,
                reasoning="strong",
                indicators={},
            )
        ],
        "factor": [
            FactorScore(
                ticker="LOWF_US_EQ",
                composite_score=40,
                value_score=40,
                quality_score=40,
                momentum_score=40,
                reasoning="weak",
                components={},
            )
        ],
        "top_factor": [],
    }

    aligned, reason = engine.evaluate_buy_alignment("LOWF_US_EQ", sub_results)

    assert aligned is False
    assert "factor" in reason.lower()
