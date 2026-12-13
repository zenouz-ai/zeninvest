"""The one target-weight formula.

US-14.5 owns it. The Rules backtest and the live arms call these functions.
``component_weight`` keeps relative sizing. ``target_weight_pct`` scales the
book toward the cash floor and applies confidence after that scale.
"""

from __future__ import annotations

from typing import Mapping


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def confidence_multiplier(confidence: float) -> float:
    """Confidence in ``[0, 1]`` becomes ``[0.5, 1.0]``. Applied after scaling."""
    return 0.5 + 0.5 * float(confidence)


def component_weight(
    *,
    size_pct: float,
    realised_vol_60d: float,
    avg_corr_to_book: float,
    vol_target_annual: float,
    correlation_penalty: float,
) -> float:
    """``w_i = size_pct × vol_scale × corr_mult``. No confidence and no clamp.

    ``vol_floor`` is ``vol_target_annual / 1.5``, so a quiet name cannot be
    levered past 1.5×. ``avg_corr_to_book`` is floored at 0.
    """
    vol_floor = vol_target_annual / 1.5
    realised = max(float(realised_vol_60d), vol_floor)
    vol_scale = _clamp(vol_target_annual / realised, 0.5, 1.5)
    corr_mult = max(0.0, 1.0 - correlation_penalty * max(0.0, float(avg_corr_to_book)))
    return float(size_pct) * vol_scale * corr_mult


def target_weight_pct(
    component_weights: Mapping[str, float],
    *,
    cash_floor_pct: float,
    rank_n: int,
    min_position_pct: float,
    max_position_pct: float,
    conf_mult: Mapping[str, float] | None = None,
) -> dict[str, float]:
    """Scale the book, clamp, then apply ``conf_mult``.

    ``weight_i = ((100 − cash_floor_pct) / rank_n) × w_i / mean(w)`` over the
    names held or being entered that day. The result is clamped to
    ``[min_position_pct, max_position_pct]``. ``conf_mult`` is applied after
    that clamp, so a lower confidence can hold less than the floor. The Rules
    arm passes 1. An empty book returns an empty dict.
    """
    if not component_weights or rank_n <= 0:
        return {}
    values = [float(weight) for weight in component_weights.values()]
    mean_w = sum(values) / len(values)
    if mean_w <= 0:
        return {ticker: 0.0 for ticker in component_weights}
    slot = (100.0 - float(cash_floor_pct)) / float(rank_n)
    multipliers = conf_mult or {}
    scaled: dict[str, float] = {}
    for ticker, weight in component_weights.items():
        raw = slot * (float(weight) / mean_w)
        clamped = _clamp(raw, float(min_position_pct), float(max_position_pct))
        scaled[ticker] = clamped * float(multipliers.get(ticker, 1.0))
    return scaled
