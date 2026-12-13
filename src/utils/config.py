"""Configuration loader for the investment agent."""

import logging
import os
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

_config_logger = logging.getLogger("investment_agent.config")


# Load .env from project root
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(_PROJECT_ROOT / ".env")


def load_settings(path: str | None = None) -> dict[str, Any]:
    """Load settings from YAML config file."""
    if path is None:
        path = str(_PROJECT_ROOT / "config" / "settings.yaml")
    with open(path) as f:
        return yaml.safe_load(f)


class Settings:
    """Typed access to configuration settings."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        if config is None:
            config = load_settings()
        self._config = config

    # --- Trading ---
    @property
    def trading(self) -> dict[str, Any]:
        return self._config["trading"]

    @property
    def t212_base_url(self) -> str:
        return self.trading["base_url"]

    @property
    def account_type(self) -> str:
        """practice = relaxed state machine (always ACTIVE); live = full CAUTIOUS/HALTED."""
        return self.trading.get("account_type", "practice")

    @property
    def is_practice_account(self) -> bool:
        """True when account_type is practice; state machine stays ACTIVE."""
        return self.account_type == "practice"

    @property
    def cycle_timeout_seconds(self) -> int:
        """Maximum time for a single cycle before it's considered hung (audit fix M-7)."""
        return int(self.trading.get("cycle_timeout_seconds", 1800))  # Default: 30 minutes

    @property
    def cycle_frequency(self) -> str:
        """standard = 2 cycles/day, intraday = 3 cycles/day during market hours."""
        return self.trading.get("cycle_frequency", "standard")

    @property
    def schedule_mode(self) -> str:
        """market_session = local market-phase schedule, fixed_utc = legacy UTC cron times."""
        raw = str(self.trading.get("schedule_mode", "") or "").strip().lower()
        if raw in {"market_session", "fixed_utc"}:
            return raw
        return "market_session" if self.cycle_frequency == "intraday" else "fixed_utc"

    @property
    def schedule_timezone(self) -> str:
        """IANA timezone used for market-session intraday scheduling."""
        return str(self.trading.get("schedule_timezone", "America/New_York"))

    @property
    def cycle_hours(self) -> int:
        if self.cycle_frequency == "standard":
            return 12
        return self.trading.get("cycle_hours", 4)

    @property
    def cycle_times_local(self) -> list[str]:
        """Configured local-times for timezone-aware market-session scheduling."""
        raw = self.trading.get("cycle_times_local", ["10:00", "12:30", "15:15"])
        return [str(value) for value in raw] if isinstance(raw, list) else ["10:00", "12:30", "15:15"]

    @property
    def cycle_times_utc(self) -> list[str]:
        if self.cycle_frequency == "standard":
            return ["07:00", "19:00"]
        return self.trading.get("cycle_times_utc", ["08:00", "12:00", "16:00"])

    @property
    def market_days(self) -> list[int]:
        return self.trading["market_days"]

    @property
    def skip_market_holidays(self) -> bool:
        """Skip analysis cycles on NYSE holidays (default: True)."""
        return bool(self.trading.get("skip_market_holidays", True))

    @property
    def fx_aware_quantity(self) -> bool:
        """Convert native-currency prices (USD/GBX) to GBP before quantity calculation.
        Aligns executed share count with GBP allocation target. Default: True."""
        return bool(self.trading.get("fx_aware_quantity", True))

    @property
    def allow_off_hours_orders(self) -> bool:
        """Allow order placement outside the regular market session with explicit warnings."""
        return bool(self.trading.get("allow_off_hours_orders", True))

    @property
    def new_buys_enabled(self) -> bool:
        """Master kill switch for autonomous BUYs (US-14.0).

        When False the orchestrator opens no new positions: strategy BUY decisions are
        deferred before moderation and the execution path refuses any BUY. SELL, REDUCE,
        stop maintenance, wallet reconciliation and reporting are unaffected, so the book
        still closes gracefully. Turned back on only by the US-14.8 go-live procedure,
        together with ``agent_v2.enabled``.
        """
        return bool(self.trading.get("new_buys_enabled", True))

    @property
    def max_positions(self) -> int:
        return self.trading["max_positions"]

    @property
    def min_position_pct(self) -> float:
        return float(self.trading["min_position_pct"])

    @property
    def max_position_pct(self) -> float:
        return float(self.trading["max_position_pct"])

    @property
    def cash_floor_pct(self) -> float:
        return float(self.trading["cash_floor_pct"])

    @property
    def benchmark_ticker(self) -> str:
        return self.trading["benchmark_ticker"]

    @property
    def min_order_value_gbp(self) -> float:
        """Minimum order value floor for BUY orders."""
        return float(self.trading.get("min_order_value_gbp", 200))

    @property
    def min_reduce_pct_of_position(self) -> float:
        """Skip REDUCE when reduction is below this % of position."""
        return float(self.trading.get("min_reduce_pct_of_position", 25))

    @property
    def reduce_tiers_pct(self) -> list[float]:
        """Round REDUCE to nearest allowed tier."""
        val = self.trading.get("reduce_tiers_pct", [50])
        return [float(x) for x in val] if isinstance(val, list) else [50.0]

    @property
    def sell_min_profit_pct(self) -> float:
        """Minimum unrealized gain for ordinary autonomous SELL decisions."""
        return float(self.trading.get("sell_min_profit_pct", 10.0))

    @property
    def sell_min_profit_long_hold_days(self) -> float:
        """Minimum hold (days) before the reduced long-hold profit floor applies."""
        return float(self.trading.get("sell_min_profit_long_hold_days", 15.0))

    @property
    def sell_min_profit_long_hold_pct(self) -> float:
        """Reduced gain_realization profit floor for positions held beyond sell_min_profit_long_hold_days."""
        return float(self.trading.get("sell_min_profit_long_hold_pct", 7.0))

    @property
    def hard_exit_min_loss_pct(self) -> float:
        """Strategy hard_exit blocked when unrealized loss is above this (less negative) threshold."""
        return float(self.trading.get("hard_exit_min_loss_pct", -8.0))

    @property
    def hard_exit_min_hold_days(self) -> float:
        """Minimum hold (days) before discretionary hard_exit is allowed (unless deep loss)."""
        explicit = self.trading.get("hard_exit_min_hold_days")
        if explicit is not None:
            return float(explicit)
        return self.stagnation_min_days

    @property
    def hard_exit_min_hold_hours(self) -> float:
        """Minimum hold (hours) before discretionary hard_exit (unless deep loss)."""
        return float(self.trading.get("hard_exit_min_hold_hours", 24.0))

    @property
    def hard_exit_deep_loss_pct(self) -> float:
        """Loss depth that bypasses hard_exit min-hold gates (aligns with default stop band)."""
        return float(self.trading.get("hard_exit_deep_loss_pct", -12.0))

    @property
    def kpi_throttle_enabled(self) -> bool:
        """Raise BUY conviction when rolling north-star big_loser_rate breaches threshold."""
        return bool(self.trading.get("kpi_throttle_enabled", False))

    @property
    def kpi_throttle_window_days(self) -> int:
        """Rolling window (days) for KPI throttle evaluation."""
        return int(self.trading.get("kpi_throttle_window_days", 30))

    @property
    def kpi_throttle_big_loser_rate_max(self) -> float:
        """Throttle new BUYs when big_loser_rate exceeds this fraction."""
        return float(self.trading.get("kpi_throttle_big_loser_rate_max", 0.40))

    @property
    def kpi_throttle_min_conviction(self) -> int:
        """Minimum conviction for new BUYs while KPI throttle is active."""
        return int(self.trading.get("kpi_throttle_min_conviction", 80))

    @property
    def post_loss_buy_cooldown_enabled(self) -> bool:
        """Block re-BUY on a ticker for N hours after a realized loss."""
        return bool(self.trading.get("post_loss_buy_cooldown_enabled", False))

    @property
    def post_loss_buy_cooldown_hours(self) -> float:
        """Hours to block new BUY after a losing close on the same ticker."""
        return float(self.trading.get("post_loss_buy_cooldown_hours", 72.0))

    @property
    def post_loss_min_loss_pct(self) -> float:
        """Realized pnl_pct threshold that triggers post-loss BUY cooldown."""
        return float(self.trading.get("post_loss_min_loss_pct", 0.0))

    @property
    def trade_loss_review_snapshot_enabled(self) -> bool:
        return bool(self.trading.get("trade_loss_review_snapshot_enabled", False))

    @property
    def reduce_25_min_profit_pct(self) -> float:
        """Minimum unrealized gain before a 25% profit trim is allowed."""
        return float(self.trading.get("reduce_25_min_profit_pct", 25.0))

    @property
    def reduce_50_min_profit_pct(self) -> float:
        """Minimum unrealized gain before a 50% profit trim is allowed."""
        return float(self.trading.get("reduce_50_min_profit_pct", 40.0))

    @property
    def buy_whole_shares_preferred(self) -> bool:
        """Prefer integer-share autonomous BUY orders when sizing permits."""
        return bool(self.trading.get("buy_whole_shares_preferred", True))

    @property
    def buy_whole_share_max_overspend_pct(self) -> float:
        """Allow modest overspend to land on a whole-share quantity."""
        return float(self.trading.get("buy_whole_share_max_overspend_pct", 5.0))

    @property
    def buy_fractional_fallback_enabled(self) -> bool:
        """Allow fractional autonomous BUYs only when whole-share sizing cannot satisfy policy."""
        return bool(self.trading.get("buy_fractional_fallback_enabled", True))

    @property
    def take_profit_full_sell_pct(self) -> float:
        """Legacy take-profit threshold retained for compatibility."""
        return float(self.trading.get("take_profit_full_sell_pct", 15.0))

    @property
    def small_position_cleanup_enabled(self) -> bool:
        """Whether residual small holdings should be liquidated immediately."""
        return bool(self.trading.get("small_position_cleanup_enabled", False))

    @property
    def small_position_cleanup_value_gbp(self) -> float:
        """Full-sell threshold for residual small holdings."""
        return float(self.trading.get("small_position_cleanup_value_gbp", 100.0))

    @property
    def stagnation_exit_enabled(self) -> bool:
        """Whether stagnation-based SELL (profit-per-day-held) is active."""
        return bool(self.trading.get("stagnation_exit_enabled", False))

    @property
    def stagnation_min_days(self) -> float:
        """Minimum holding period (days) before stagnation exit is evaluated."""
        return float(self.trading.get("stagnation_min_days", 15.0))

    @property
    def stagnation_min_profit_per_day_pct(self) -> float:
        """Minimum profit-per-day-held (percent) required to avoid stagnation exit."""
        if self.stagnation_use_pace_threshold:
            return self.pace_success_min_profit_per_day_pct
        explicit = self.trading.get("stagnation_min_profit_per_day_pct")
        if explicit is not None:
            return float(explicit)
        return self.pace_success_min_profit_per_day_pct

    @property
    def stagnation_use_pace_threshold(self) -> bool:
        """When true, stagnation floor inherits learning.success_min_profit_per_day_pct."""
        return bool(self.trading.get("stagnation_use_pace_threshold", True))

    @property
    def stagnation_grace_by_pace(self) -> bool:
        """Exempt stagnation when unrealized gain/day >= winner threshold."""
        return bool(self.trading.get("stagnation_grace_by_pace", True))

    @property
    def slow_bleed_exit_enabled(self) -> bool:
        """Exit positions bleeding below stall gain/day floor."""
        return bool(self.trading.get("slow_bleed_exit_enabled", False))

    @property
    def slow_bleed_min_days(self) -> float:
        """Minimum holding days before slow-bleed exit is evaluated."""
        return float(self.trading.get("slow_bleed_min_days", 10.0))

    @property
    def pace_aware_sell_enabled(self) -> bool:
        """Allow gain_realization SELL below absolute floor when pace >= winner threshold."""
        return bool(self.trading.get("pace_aware_sell_enabled", False))

    @property
    def pace_success_min_profit_per_day_pct(self) -> float:
        """Canonical winner pace threshold (learning block)."""
        return self.learning_success_min_profit_per_day_pct

    @property
    def pace_stall_min_gain_per_day_pct(self) -> float:
        """Canonical stall floor for gain/day bands (learning block)."""
        return self.learning_stall_min_gain_per_day_pct

    @property
    def stagnation_grace_pnl_pct(self) -> float | None:
        """Optional pnl_pct floor that exempts clear winners from stagnation exit."""
        val = self.trading.get("stagnation_grace_pnl_pct")
        if val is None:
            return None
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    # --- Risk ---
    @property
    def risk(self) -> dict[str, Any]:
        return self._config["risk"]

    @property
    def max_single_stock_pct(self) -> float:
        return float(self.risk["max_single_stock_pct"])

    @property
    def max_sector_pct(self) -> float:
        return float(self.risk["max_sector_pct"])

    @property
    def max_correlation(self) -> float:
        return float(self.risk["max_correlation"])

    @property
    def cautious_drawdown_pct(self) -> float:
        return float(self.risk["cautious_drawdown_pct"])

    @property
    def halt_drawdown_pct(self) -> float:
        return float(self.risk["halt_drawdown_pct"])

    @property
    def daily_loss_halt_pct(self) -> float:
        return float(self.risk["daily_loss_halt_pct"])

    @property
    def vix_high(self) -> float:
        return float(self.risk["vix_high"])

    @property
    def vix_extreme(self) -> float:
        return float(self.risk["vix_extreme"])

    @property
    def min_positions(self) -> int:
        return int(self.risk.get("min_positions", 5))

    @property
    def min_holding_hours_before_reduce(self) -> int:
        """Block REDUCE/SELL on positions held less than this many hours unless risk limit exceeded."""
        return int(self.risk.get("min_holding_hours_before_reduce", 24))

    @property
    def correlation_warning_threshold(self) -> float:
        return float(self.risk.get("correlation_warning_threshold", 0.6))

    @property
    def correlation_warning_lookback_days(self) -> int:
        return max(2, int(self.risk.get("correlation_warning_lookback_days", 60)))

    @property
    def correlation_warning_min_history_days(self) -> int:
        return max(2, int(self.risk.get("correlation_warning_min_history_days", 20)))

    @property
    def risk_parity_enabled(self) -> bool:
        return bool(self.risk.get("risk_parity_enabled", False))

    @property
    def risk_parity_lookback_days(self) -> int:
        val = int(self.risk.get("risk_parity_lookback_days", 60))
        return max(val, 2)

    @property
    def risk_parity_vol_floor(self) -> float:
        val = float(self.risk.get("risk_parity_vol_floor", 0.05))
        return max(val, 0.0)

    @property
    def risk_parity_target_vol(self) -> float:
        val = float(self.risk.get("risk_parity_target_vol", 0.15))
        floor = self.risk_parity_vol_floor
        if val <= floor:
            _config_logger.warning(
                "risk_parity_target_vol (%.4f) <= vol_floor (%.4f); clamping to vol_floor + 0.01",
                val, floor,
            )
            return floor + 0.01
        return val

    @property
    def halted_auto_recovery_enabled(self) -> bool:
        return bool(self.risk.get("halted_auto_recovery_enabled", True))

    @property
    def halted_auto_recovery_consecutive_cycles(self) -> int:
        return max(1, int(self.risk.get("halted_auto_recovery_consecutive_cycles", 3)))

    @property
    def peak_inflation_guard_enabled(self) -> bool:
        return bool(self.risk.get("peak_inflation_guard_enabled", True))

    @property
    def peak_inflation_multiplier(self) -> float:
        return max(1.0, float(self.risk.get("peak_inflation_multiplier", 2.0)))

    @property
    def peak_inflation_lookback_snapshots(self) -> int:
        return max(1, int(self.risk.get("peak_inflation_lookback_snapshots", 5)))

    # --- Strategy ---
    @property
    def strategy(self) -> dict[str, Any]:
        return self._config["strategy"]

    @property
    def momentum_weight(self) -> float:
        return float(self.strategy["momentum_weight"])

    @property
    def mean_reversion_weight(self) -> float:
        return float(self.strategy["mean_reversion_weight"])

    @property
    def factor_weight(self) -> float:
        return float(self.strategy["factor_weight"])

    @property
    def min_conviction(self) -> int:
        return int(self.strategy["min_conviction"])

    @property
    def min_conviction_no_moderators(self) -> int:
        return int(self.strategy["min_conviction_no_moderators"])

    @property
    def min_conviction_one_moderator(self) -> int:
        return int(self.strategy["min_conviction_one_moderator"])

    @property
    def avoid_pre_earnings(self) -> bool:
        return bool(self.strategy.get("avoid_pre_earnings", True))

    @property
    def pre_earnings_window_trading_days(self) -> int:
        return max(1, int(self.strategy.get("pre_earnings_window_trading_days", 5)))

    @property
    def post_earnings_drift_window_trading_days(self) -> int:
        return max(1, int(self.strategy.get("post_earnings_drift_window_trading_days", 10)))

    @property
    def strategy_slim_output_schema_enabled(self) -> bool:
        return bool(self.strategy.get("slim_output_schema_enabled", False))

    @property
    def strategy_batched_synthesis_enabled(self) -> bool:
        return bool(self.strategy.get("batched_synthesis_enabled", True))

    @property
    def strategy_candidate_research_enabled(self) -> bool:
        return bool(self.strategy.get("candidate_research_enabled", True))

    @property
    def strategy_prompt_caching_enabled(self) -> bool:
        return bool(self.strategy.get("prompt_caching_enabled", True))

    @property
    def strategy_hold_reasoning_max_sentences(self) -> int:
        return max(1, int(self.strategy.get("hold_reasoning_max_sentences", 1)))

    @property
    def strategy_actionable_reasoning_max_sentences(self) -> int:
        return max(1, int(self.strategy.get("actionable_reasoning_max_sentences", 2)))

    @property
    def strategy_sub_strategy_full_reasoning_top_n(self) -> int:
        return max(1, int(self.strategy.get("sub_strategy_full_reasoning_top_n", 15)))

    @property
    def strategy_sub_strategy_compress_score_below(self) -> int:
        return int(self.strategy.get("sub_strategy_compress_score_below", 40))

    @property
    def buy_substrategy_alignment_enabled(self) -> bool:
        return bool(self.strategy.get("buy_substrategy_alignment_enabled", False))

    @property
    def buy_alignment_require_momentum_buy(self) -> bool:
        return bool(self.strategy.get("buy_alignment_require_momentum_buy", True))

    @property
    def buy_alignment_momentum_min_score(self) -> float:
        return float(self.strategy.get("buy_alignment_momentum_min_score", 75.0))

    @property
    def buy_alignment_factor_min_composite(self) -> float:
        return float(self.strategy.get("buy_alignment_factor_min_composite", 55.0))

    @property
    def buy_alignment_require_top_factor(self) -> bool:
        return bool(self.strategy.get("buy_alignment_require_top_factor", False))

    # --- Moderation ---
    @property
    def moderation(self) -> dict[str, Any]:
        return self._config["moderation"]

    @property
    def parallel_moderation_enabled(self) -> bool:
        """US-9.5: run GPT-4o + Gemini moderators concurrently. Kill switch."""
        return bool(self.moderation.get("parallel_enabled", True))

    @property
    def debate_enabled(self) -> bool:
        """Multi-turn committee debate (moderators rebut each other). Kill switch."""
        return bool(self.moderation.get("debate_enabled", True))

    @property
    def debate_rounds(self) -> int:
        """Total committee rounds: 1 = opening only (legacy one-shot); 2 = opening + 1 rebuttal."""
        return max(1, int(self.moderation.get("debate_rounds", 2)))

    @property
    def debate_anonymize(self) -> bool:
        """Present peer arguments anonymously (Analyst A/B) to reduce identity bias."""
        return bool(self.moderation.get("debate_anonymize", True))

    @property
    def debate_skip_low_conviction(self) -> int:
        """Skip debate rebuttal when both moderators AGREE and conviction is below this."""
        return int(self.moderation.get("debate_skip_low_conviction", 60))

    # --- Models ---
    @property
    def models(self) -> dict[str, str]:
        return self._config["models"]

    @property
    def strategy_model(self) -> str:
        return self.models["strategy"]

    @property
    def moderator_1_model(self) -> str:
        return self.models["moderator_1"]

    @property
    def moderator_2_model(self) -> str:
        return self.models["moderator_2"]

    # --- Data Providers ---
    @property
    def data_providers(self) -> dict[str, str]:
        return self._config["data_providers"]

    @property
    def finnhub_base_url(self) -> str:
        return self.data_providers["finnhub_base_url"]

    @property
    def alpha_vantage_base_url(self) -> str:
        return self.data_providers["alpha_vantage_base_url"]

    @property
    def macro_intelligence_enabled(self) -> bool:
        """Whether to fetch sector performance and economic headlines for committee context."""
        return bool(self.data_providers.get("macro_intelligence_enabled", True))

    @property
    def volume_signals_enabled(self) -> bool:
        """Whether to compute and expose OBV / volume ratio signals in indicators."""
        return bool(self.data_providers.get("volume_signals_enabled", True))

    @property
    def earnings_calendar_enabled(self) -> bool:
        """Whether to fetch per-ticker earnings context from yfinance."""
        return bool(self.data_providers.get("earnings_calendar_enabled", True))

    @property
    def sector_fallback_yfinance(self) -> bool:
        """Use SPDR ETFs via yfinance when Alpha Vantage SECTOR API fails."""
        return bool(self.data_providers.get("sector_fallback_yfinance", True))

    def cache_ttl_hours(self, data_type: str) -> int:
        """Cache TTL in hours for a data type (ohlcv_indicators, fundamentals, etc.)."""
        defaults = {
            "ohlcv_indicators": 4,
            "fundamentals": 12,
            "finnhub_analyst": 6,
            "alpha_vantage_broad": 4,
            "alpha_vantage_ticker": 4,
            "macro_intelligence": 4,
            "lite_analysis": 4,
            "full_analysis": 4,
            "daily_bars": 9600,  # 400 days; ranking keeps a daily series, not a 4h snapshot
            "fx_rates": 24,
        }
        ttls = self.data_providers.get("cache_ttl_hours", {})
        return ttls.get(data_type, defaults.get(data_type, 4))

    # --- Macro ---
    @property
    def macro(self) -> dict[str, Any]:
        return self._config.get("macro", {})

    @property
    def macro_proactive_scan_enabled(self) -> bool:
        """Enable the independent scheduled macro scan planned for US-4.5."""
        return bool(self.macro.get("proactive_scan_enabled", False))

    @property
    def macro_scan_time_utc(self) -> str:
        """Daily UTC time for the proactive macro scan job."""
        return str(self.macro.get("scan_time_utc", "06:00"))

    @property
    def macro_signal_log_enabled(self) -> bool:
        """Persist macro signal audit entries when proactive scans run."""
        return bool(self.macro.get("signal_log_enabled", True))

    @property
    def macro_second_order_reasoning_enabled(self) -> bool:
        """Enable LLM-generated second-order macro action planning."""
        return bool(self.macro.get("second_order_reasoning_enabled", False))

    @property
    def macro_persist_headlines(self) -> bool:
        """Archive Finnhub headlines to macro_headlines table for dashboard display."""
        return bool(self.macro.get("persist_headlines", True))

    @property
    def macro_research_routing_mode(self) -> str:
        """Routing posture for macro freshness lookups: static-first by default."""
        return str(self.macro.get("research_routing_mode", "static_first"))

    @property
    def macro_search_provider_policy(self) -> str:
        """Search provider policy for macro follow-up queries."""
        return str(
            self.macro.get("search_provider_policy", "brave_primary_tavily_fallback")
        )

    # --- Guidance ---
    @property
    def guidance(self) -> dict[str, Any]:
        return self._config.get("guidance", {})

    @property
    def guidance_enabled(self) -> bool:
        return bool(self.guidance.get("enabled", True))

    @property
    def guidance_mode(self) -> str:
        return str(self.guidance.get("mode", "active"))

    @property
    def guidance_trade_outcome_min_sample(self) -> int:
        return int(self.guidance.get("trade_outcome_min_sample", 12))

    @property
    def guidance_staleness_hours(self) -> int:
        return int(self.guidance.get("staleness_hours", 48))

    # --- Universe Screening ---
    @property
    def universe(self) -> dict[str, Any]:
        return self._config.get("universe", {})

    @property
    def max_candidates(self) -> int:
        return int(self.universe.get("max_candidates", 30))

    @property
    def candidates_per_sector(self) -> int:
        return int(self.universe.get("candidates_per_sector", 3))

    @property
    def large_cap_pct(self) -> float:
        return float(self.universe.get("large_cap_pct", 0.40))

    @property
    def mid_cap_pct(self) -> float:
        return float(self.universe.get("mid_cap_pct", 0.35))

    @property
    def small_cap_pct(self) -> float:
        return float(self.universe.get("small_cap_pct", 0.25))

    @property
    def large_cap_min(self) -> float:
        return float(self.universe.get("large_cap_min", 10_000_000_000))

    @property
    def mid_cap_min(self) -> float:
        return float(self.universe.get("mid_cap_min", 2_000_000_000))

    @property
    def small_cap_min(self) -> float:
        return float(self.universe.get("small_cap_min", 300_000_000))

    @property
    def screening_cooldown_hours(self) -> int:
        return int(self.universe.get("screening_cooldown_hours", 72))

    @property
    def effective_screening_cooldown_hours(self) -> int:
        """Screening cooldown in hours. If effective_screening_cooldown_override is set, use it.
        Otherwise: for intraday, cap at cycle_hours so each cycle gets fresh pool.
        With 3 regular-session cycles, 4h cooldown ensures cycle 2 and 3 see instruments from cycle 1 as eligible."""
        override = self.universe.get("effective_screening_cooldown_override")
        if override is not None:
            return int(override)
        base = self.screening_cooldown_hours
        if self.cycle_frequency == "intraday":
            return min(base, self.cycle_hours)
        return base

    @property
    def review_cooldown_days(self) -> int:
        """Minimum full-day gap before an autonomously reviewed ticker is eligible again."""
        return int(self.universe.get("review_cooldown_days", 6))

    @property
    def max_reviews_per_30_days(self) -> int:
        """Maximum autonomous reviews for a ticker in a rolling 30-day window."""
        return int(self.universe.get("max_reviews_per_30_days", 10))

    @property
    def data_fallback_web_search_enabled(self) -> bool:
        """Use Brave/Tavily when Finnhub/Alpha Vantage fail for analyst/news."""
        return bool(self.universe.get("data_fallback_web_search_enabled", False))

    @property
    def uninvestigated_target_pct(self) -> float:
        """Share of per-cycle candidates from the "new" pool (never reviewed)."""
        return float(self.universe.get("uninvestigated_target_pct", 0.5))

    @property
    def never_reviewed_priority(self) -> bool:
        """Prioritize never-investigated tickers in screener sampling."""
        return bool(self.universe.get("never_reviewed_priority", True))

    @property
    def batch_enrichment_enabled(self) -> bool:
        """Whether the batch enrichment scheduler job is enabled."""
        return bool(self.universe.get("batch_enrichment_enabled", False))

    @property
    def batch_enrichment_per_run(self) -> int:
        """Max instruments to enrich per batch enrichment run."""
        return int(self.universe.get("batch_enrichment_per_run", 50))

    # --- Opportunity Scoring / Optimizer ---
    @property
    def opportunity(self) -> dict[str, Any]:
        return self._config.get("opportunity", {})

    @property
    def opportunity_enabled(self) -> bool:
        return bool(self.opportunity.get("enabled", False))

    @property
    def opportunity_mode(self) -> str:
        return str(self.opportunity.get("mode", "shadow"))

    @property
    def opportunity_immediate_threshold_z(self) -> float:
        return float(self.opportunity.get("immediate_threshold_z", 0.0))

    @property
    def opportunity_queue_threshold_z(self) -> float:
        return float(self.opportunity.get("queue_threshold_z", -0.15))

    @property
    def opportunity_queue_ttl_cycles(self) -> int:
        return int(self.opportunity.get("queue_ttl_cycles", 6))

    @property
    def opportunity_swap_delta_z(self) -> float:
        return float(self.opportunity.get("swap_delta_z", 1.0))

    @property
    def opportunity_ewma_half_life_cycles(self) -> float:
        return float(self.opportunity.get("ewma_half_life_cycles", 6))

    @property
    def opportunity_weights(self) -> dict[str, float]:
        defaults = {
            "momentum": 0.12,
            "mean_reversion": 0.10,
            "factor_composite": 0.20,
            "factor_quality": 0.08,
            "factor_value": 0.05,
            "conviction": 0.15,
            "expected_holding_period": 0.05,
            "gpt_verdict": 0.05,
            "gemini_growth_vs_risk": 0.08,
            "gemini_confidence": 0.04,
            "news_sentiment": 0.05,
            "market_cap": 0.03,
        }
        config_weights = self.opportunity.get("weights", {})
        return {k: float(config_weights.get(k, v)) for k, v in defaults.items()}

    @property
    def opportunity_penalties(self) -> dict[str, float]:
        defaults = {
            "strategy_hold": -0.8,
            "strategy_queued": -0.6,
            "moderation_blocked": -1.2,
            "risk_reject": -1.6,
            "risk_resize": -0.35,
            "unrated": -0.6,
        }
        config_penalties = self.opportunity.get("penalties", {})
        return {k: float(config_penalties.get(k, v)) for k, v in defaults.items()}

    # --- Cost Limits ---
    @property
    def cost_limits(self) -> dict[str, Any]:
        return self._config["cost_limits"]

    @property
    def anthropic_daily_gbp(self) -> float:
        return float(self.cost_limits["anthropic_daily_gbp"])

    @property
    def openai_daily_gbp(self) -> float:
        return float(self.cost_limits["openai_daily_gbp"])

    @property
    def google_daily_gbp(self) -> float:
        return float(self.cost_limits["google_daily_gbp"])

    @property
    def total_monthly_gbp(self) -> float:
        return float(self.cost_limits["total_monthly_gbp"])

    @property
    def alert_threshold_pct(self) -> float:
        return float(self.cost_limits["alert_threshold_pct"])

    @property
    def atomic_budget_enabled(self) -> bool:
        """Opt-in atomic cost-budget reservation (P4-1, US-7.5).

        When True, LLM calls reserve budget atomically (check-and-increment under
        the DB write lock) instead of the legacy check-then-log path. Default False
        preserves existing behavior. Kill switch for the reservation pipeline.
        """
        return bool(self.cost_limits.get("atomic_budget_enabled", False))

    @property
    def reservation_sweep_minutes(self) -> int:
        """Age (minutes) after which orphaned pending budget reservations are swept."""
        return int(self.cost_limits.get("reservation_sweep_minutes", 10))

    # --- Search API Limits (Brave, Tavily — monthly call budgets) ---
    @property
    def search_api_limits(self) -> dict[str, Any]:
        return self._config.get("search_api_limits", {})

    @property
    def brave_search_monthly_calls(self) -> int:
        return int(self.search_api_limits.get("brave_search_monthly_calls", 2000))

    @property
    def brave_answer_monthly_calls(self) -> int:
        return int(self.search_api_limits.get("brave_answer_monthly_calls", 2000))

    @property
    def tavily_monthly_calls(self) -> int:
        return int(self.search_api_limits.get("tavily_monthly_calls", 1000))

    # --- Research (Agentic Research US-4.4) ---
    @property
    def research(self) -> dict[str, Any]:
        return self._config.get("research", {})

    @property
    def research_enabled(self) -> bool:
        return bool(self.research.get("enabled", False))

    @property
    def strategy_research_enabled(self) -> bool:
        return bool(self.research.get("strategy_research_enabled", False))

    @property
    def skeptic_research_enabled(self) -> bool:
        return bool(self.research.get("skeptic_research_enabled", False))

    @property
    def risk_research_enabled(self) -> bool:
        return bool(self.research.get("risk_research_enabled", False))

    @property
    def research_max_calls_per_member_per_cycle(self) -> dict[str, int]:
        caps = self.research.get("max_calls_per_member_per_cycle") or {}
        return {
            "strategy": int(caps.get("strategy", 20)),
            "skeptic": int(caps.get("skeptic", 8)),
            "risk": int(caps.get("risk", 7)),
        }

    @property
    def research_max_total_calls_per_cycle(self) -> int:
        return int(self.research.get("max_total_research_calls_per_cycle", 35))

    # --- Order Management ---
    @property
    def order_management(self) -> dict[str, Any]:
        return self._config.get("order_management", {})

    @property
    def intraday_refresh(self) -> dict[str, Any]:
        return self._config.get("intraday_refresh", {})

    @property
    def intraday_refresh_enabled(self) -> bool:
        return bool(self.intraday_refresh.get("enabled", False))

    @property
    def intraday_refresh_pre_cycle_offset_minutes(self) -> int:
        return int(self.intraday_refresh.get("pre_cycle_offset_minutes", 10))

    @property
    def intraday_refresh_post_cycle_offset_minutes(self) -> int:
        return int(self.intraday_refresh.get("post_cycle_offset_minutes", 10))

    @property
    def intraday_refresh_weekend_enabled(self) -> bool:
        return bool(self.intraday_refresh.get("weekend_enabled", False))

    @property
    def intraday_refresh_weekend_time_local(self) -> str:
        return str(self.intraday_refresh.get("weekend_time_local", "17:00"))

    @property
    def intraday_refresh_weekend_days(self) -> list[int]:
        raw = self.intraday_refresh.get("weekend_days", [5, 6])
        if not isinstance(raw, list):
            return [5, 6]
        return [int(day) for day in raw if 0 <= int(day) <= 6]

    @property
    def intraday_refresh_market_data_scope(self) -> str:
        return str(self.intraday_refresh.get("market_data_scope", "held_pending_queued"))

    @property
    def intraday_refresh_auto_actions_mode(self) -> str:
        return str(self.intraday_refresh.get("auto_actions_mode", "deterministic_exits"))

    @property
    def order_management_enabled(self) -> bool:
        return bool(self.order_management.get("enabled", False))

    @property
    def default_stop_loss_pct(self) -> float:
        """Default stop-loss % when placing missing stops (no ATR or no decision)."""
        return float(self.order_management.get("default_stop_loss_pct", -12.0))

    @property
    def early_wide_stop_enabled(self) -> bool:
        """Wave 1 (2026-08-24): keep young positions on a wider broker stop.

        Kill switch. When false, BUY / missing / reassess stops ignore hold age.
        """
        return bool(self.order_management.get("early_wide_stop_enabled", False))

    @property
    def early_wide_stop_hold_days(self) -> float:
        """Hold days before tightening from early_stop_loss_pct to default_stop_loss_pct."""
        return float(self.order_management.get("early_wide_stop_hold_days", 12.0))

    @property
    def early_stop_loss_pct(self) -> float:
        """Wider (more negative) stop while holding_days < early_wide_stop_hold_days."""
        return float(self.order_management.get("early_stop_loss_pct", -20.0))

    @property
    def resubmit_partial_fills(self) -> bool:
        return bool(self.order_management.get("resubmit_partial_fills", True))

    @property
    def wallet_reconcile_per_cycle_enabled(self) -> bool:
        """When True, run a cheap incremental wallet reconcile after each broker sync.

        Kill switch for the per-cycle/refresh GBP wallet reconcile. The full
        108-ticker backfill is always available via ``--reconcile-wallets``.
        """
        return bool(self.order_management.get("wallet_reconcile_per_cycle_enabled", True))

    @property
    def instrument_denylist_enabled(self) -> bool:
        """Skip BUY re-attempts on tickers the broker recently rejected (P4-4, US-7.5).

        Default True (protective). BUY-only — SELLs/protective stops are never blocked.
        Kill switch for both recording and the pre-flight skip.
        """
        return bool(self.order_management.get("instrument_denylist_enabled", True))

    @property
    def instrument_denylist_ttl_hours(self) -> int:
        """How long (hours) a rejected ticker stays on the BUY denial list."""
        return int(self.order_management.get("instrument_denylist_ttl_hours", 24))

    @property
    def instrument_denylist_status_codes(self) -> list[int]:
        """T212 HTTP status codes that trigger a denial-list entry on a failed BUY."""
        raw = self.order_management.get("instrument_denylist_status_codes", [400, 403])
        return [int(code) for code in raw]

    @property
    def wallet_reconcile_lookback_days(self) -> int:
        """Lookback window (days) for picking recently-placed orders to reconcile per cycle."""
        return int(self.order_management.get("wallet_reconcile_lookback_days", 7))

    @property
    def wallet_reconcile_max_seconds(self) -> float:
        """Wall-clock budget (seconds) for the per-cycle wallet reconcile while holding the cycle lock."""
        return float(self.order_management.get("wallet_reconcile_max_seconds", 120.0))

    @property
    def execution_quality(self) -> dict[str, Any]:
        raw = self.order_management.get("execution_quality", {})
        return raw if isinstance(raw, dict) else {}

    @property
    def execution_quality_enabled(self) -> bool:
        return bool(self.execution_quality.get("enabled", False))

    @property
    def execution_quality_alert_window_days(self) -> int:
        return int(self.execution_quality.get("alert_window_days", 7))

    @property
    def execution_quality_warning_threshold_bps(self) -> float:
        return float(self.execution_quality.get("warning_threshold_bps", 25.0))

    @property
    def execution_quality_warning_min_fills(self) -> int:
        return int(self.execution_quality.get("warning_min_fills", 5))

    @property
    def reassess_stops_enabled(self) -> bool:
        return bool(self.order_management.get("reassess_stops", False))

    @property
    def trailing_stops_enabled(self) -> bool:
        ts = self.order_management.get("trailing_stops", {})
        return bool(ts.get("enabled", False)) if isinstance(ts, dict) else False

    @property
    def trailing_stop_default_trail_pct(self) -> float:
        ts = self.order_management.get("trailing_stops", {})
        return float(ts.get("default_trail_pct", 10.0)) if isinstance(ts, dict) else 10.0

    @property
    def trailing_stop_min_profit_pct(self) -> float:
        ts = self.order_management.get("trailing_stops", {})
        return float(ts.get("min_profit_pct", 20.0)) if isinstance(ts, dict) else 20.0

    @property
    def trailing_stop_pace_trigger_enabled(self) -> bool:
        ts = self.order_management.get("trailing_stops", {})
        if not isinstance(ts, dict):
            return False
        return bool(ts.get("pace_trigger_enabled", False))

    @property
    def trailing_stop_min_gain_per_day_pct(self) -> float:
        ts = self.order_management.get("trailing_stops", {})
        if isinstance(ts, dict):
            explicit = ts.get("min_gain_per_day_pct")
            if explicit is not None:
                return float(explicit)
        return self.pace_success_min_profit_per_day_pct

    @property
    def _profit_lock_tiers_config(self) -> dict[str, Any]:
        raw = self.order_management.get("profit_lock_tiers", {})
        return raw if isinstance(raw, dict) else {}

    @property
    def profit_lock_tiers_enabled(self) -> bool:
        return bool(self._profit_lock_tiers_config.get("enabled", False)) and bool(self.profit_lock_tiers)

    @property
    def profit_lock_tiers(self) -> list[dict[str, float | str]]:
        rows = self._profit_lock_tiers_config.get("tiers", [])
        if not isinstance(rows, list):
            return []

        parsed: list[dict[str, float | str]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                gain = float(row.get("unrealized_gain_pct"))
                lock = float(row.get("min_lock_pct"))
            except (TypeError, ValueError):
                continue
            # Guardrail: lock floor must be meaningful and below trigger gain.
            if gain < 0 or lock <= 0 or lock >= gain:
                continue
            parsed.append({
                "unrealized_gain_pct": gain,
                "min_lock_pct": lock,
                "rule_label": f"{gain:g}%->{lock:g}%",
            })

        return sorted(parsed, key=lambda tier: float(tier["unrealized_gain_pct"]))

    def profit_lock_tier_for_gain(self, unrealized_gain_pct: float) -> dict[str, float | str] | None:
        applicable: dict[str, float | str] | None = None
        for tier in self.profit_lock_tiers:
            threshold = float(tier["unrealized_gain_pct"])
            if unrealized_gain_pct >= threshold:
                applicable = tier
            else:
                break
        return applicable

    @property
    def limit_orders_enabled(self) -> bool:
        lo = self.order_management.get("limit_orders", {})
        return bool(lo.get("enabled", False)) if isinstance(lo, dict) else False

    @property
    def limit_order_default_offset_pct(self) -> float:
        lo = self.order_management.get("limit_orders", {})
        return float(lo.get("default_offset_pct", 2.0)) if isinstance(lo, dict) else 2.0

    @property
    def limit_order_time_validity(self) -> str:
        lo = self.order_management.get("limit_orders", {})
        return str(lo.get("time_validity", "GTC")) if isinstance(lo, dict) else "GTC"

    @property
    def atr_multiplier(self) -> float:
        return float(self.order_management.get("atr_multiplier", 2.0))

    @property
    def min_stop_distance_pct(self) -> float:
        return float(self.order_management.get("min_stop_distance_pct", 3.0))

    @property
    def max_stop_distance_pct(self) -> float:
        return float(self.order_management.get("max_stop_distance_pct", 15.0))

    @property
    def only_tighten_stops(self) -> bool:
        return bool(self.order_management.get("only_tighten_stops", True))

    # --- Notifications ---
    @property
    def notifications(self) -> dict[str, Any]:
        return self._config.get("notifications", {})

    @property
    def notification_enabled(self) -> bool:
        return bool(self.notifications.get("enabled", False))

    @property
    def notification_channels(self) -> list[str]:
        channels = self.notifications.get("channels", [])
        if not isinstance(channels, list):
            return []
        return [str(c).lower() for c in channels]

    @property
    def notification_routes(self) -> dict[str, list[str]]:
        routes = self.notifications.get("routes", {})
        if not isinstance(routes, dict):
            return {}
        normalized: dict[str, list[str]] = {}
        for event_type, channels in routes.items():
            if isinstance(channels, list):
                normalized[str(event_type)] = [str(c).lower() for c in channels]
        return normalized

    @property
    def notification_timeout_seconds(self) -> float:
        return float(self.notifications.get("timeout_seconds", 5))

    @property
    def notification_max_retries(self) -> int:
        return int(self.notifications.get("max_retries", 2))

    @property
    def notification_dedup_window_seconds(self) -> int:
        return int(self.notifications.get("dedup_window_seconds", 300))

    @property
    def notification_include_dry_run_alerts(self) -> bool:
        return bool(self.notifications.get("include_dry_run_alerts", True))

    @property
    def guardrail_alerts_enabled(self) -> bool:
        return bool(self.notifications.get("guardrail_alerts_enabled", False))

    @property
    def notification_command_gateway_enabled(self) -> bool:
        command_gateway = self.notifications.get("command_gateway", {})
        if not isinstance(command_gateway, dict):
            return False
        return bool(command_gateway.get("enabled", False))

    # --- Slack Trade Commands (US-1.6) ---
    @property
    def _slack_trade_commands(self) -> dict[str, Any]:
        stc = self.notifications.get("slack_trade_commands", {})
        return stc if isinstance(stc, dict) else {}

    @property
    def slack_trade_commands_enabled(self) -> bool:
        return bool(self._slack_trade_commands.get("enabled", False))

    @property
    def slack_trade_channel_id(self) -> str:
        return str(self._slack_trade_commands.get("channel_id", ""))

    @property
    def slack_trade_confirmation_threshold_gbp(self) -> float:
        return float(self._slack_trade_commands.get("confirmation_threshold_gbp", 500))

    @property
    def slack_trade_confirmation_timeout_minutes(self) -> int:
        return int(self._slack_trade_commands.get("confirmation_timeout_minutes", 10))

    @property
    def slack_trade_worker_count(self) -> int:
        return max(1, int(self._slack_trade_commands.get("worker_count", 1)))

    # --- Conversational Trading (US-1.9) ---
    @property
    def _conversation(self) -> dict[str, Any]:
        convo = self._config.get("conversation", {})
        return convo if isinstance(convo, dict) else {}

    @property
    def conversation_enabled(self) -> bool:
        return bool(self._conversation.get("enabled", True))

    @property
    def conversation_confirmation_timeout_minutes(self) -> int:
        return int(
            self._conversation.get(
                "confirmation_timeout_minutes",
                self.slack_trade_confirmation_timeout_minutes,
            )
        )

    @property
    def conversation_inactivity_timeout_minutes(self) -> int:
        return int(self._conversation.get("inactivity_timeout_minutes", 480))

    @property
    def conversation_max_session_list_size(self) -> int:
        return max(1, int(self._conversation.get("max_session_list_size", 50)))

    @property
    def conversation_agentic_planner_enabled(self) -> bool:
        return bool(self._conversation.get("agentic_planner_enabled", False))

    @property
    def conversation_transparency_enabled(self) -> bool:
        return bool(self._conversation.get("transparency_enabled", True))

    @property
    def conversation_default_mode(self) -> str:
        value = str(self._conversation.get("default_mode", "research"))
        return value if value in {"quick", "research", "committee", "trade"} else "research"

    @property
    def conversation_default_budget_tier(self) -> str:
        value = str(self._conversation.get("default_budget_tier", "premium"))
        return value if value in {"standard", "premium"} else "premium"

    @property
    def conversation_proactive_suggestions_enabled(self) -> bool:
        return bool(self._conversation.get("proactive_suggestions_enabled", False))

    @property
    def conversation_planner_model(self) -> str:
        return str(self._conversation.get("planner_model", self.moderator_1_model))

    @property
    def conversation_equity_specialist_model(self) -> str:
        specialist_models = self._conversation.get("specialist_models", {})
        if not isinstance(specialist_models, dict):
            specialist_models = {}
        return str(specialist_models.get("equity", self.strategy_model))

    @property
    def conversation_risk_specialist_model(self) -> str:
        specialist_models = self._conversation.get("specialist_models", {})
        if not isinstance(specialist_models, dict):
            specialist_models = {}
        return str(specialist_models.get("risk", self.moderator_2_model))

    @property
    def conversation_max_specialist_calls_per_turn(self) -> int:
        return max(0, int(self._conversation.get("max_specialist_calls_per_turn", 3)))

    @property
    def conversation_max_research_calls_per_turn(self) -> int:
        return max(0, int(self._conversation.get("max_research_calls_per_turn", 4)))

    @property
    def conversation_native_web_search_enabled(self) -> bool:
        return bool(self._conversation.get("native_web_search_enabled", False))

    @property
    def conversation_beta_shadow_logging_enabled(self) -> bool:
        return bool(self._conversation.get("beta_shadow_logging_enabled", True))

    @property
    def conversation_chat_llm_daily_budget_gbp(self) -> float:
        return float(self._conversation.get("chat_llm_daily_budget_gbp", 0.50))

    # --- Environment variables ---
    @staticmethod
    def get_env(key: str) -> str:
        """Get required environment variable."""
        val = os.getenv(key)
        if val is None:
            raise EnvironmentError(f"Missing required environment variable: {key}")
        return val

    @staticmethod
    def get_env_optional(key: str, default: str | None = None) -> str | None:
        """Get optional environment variable."""
        val = os.getenv(key)
        if val is None or val == "":
            return default
        return val

    @property
    def t212_api_key(self) -> str:
        return self.get_env("T212_API_KEY")

    @property
    def t212_api_secret(self) -> str:
        return self.get_env("T212_API_SECRET")

    @property
    def anthropic_api_key(self) -> str:
        return self.get_env("ANTHROPIC_API_KEY")

    @property
    def anthropic_api_key_optional(self) -> str | None:
        return self.get_env_optional("ANTHROPIC_API_KEY")

    @property
    def openai_api_key(self) -> str:
        return self.get_env("OPENAI_API_KEY")

    @property
    def openai_api_key_optional(self) -> str | None:
        return self.get_env_optional("OPENAI_API_KEY")

    @property
    def google_ai_api_key(self) -> str:
        return self.get_env("GOOGLE_AI_API_KEY")

    @property
    def google_ai_api_key_optional(self) -> str | None:
        return self.get_env_optional("GOOGLE_AI_API_KEY")

    @property
    def finnhub_api_key(self) -> str:
        return self.get_env("FINNHUB_API_KEY")

    @property
    def alpha_vantage_api_key(self) -> str:
        return self.get_env("ALPHA_VANTAGE_API_KEY")

    @property
    def slack_webhook_url(self) -> str | None:
        return self.get_env_optional("SLACK_WEBHOOK_URL")

    @property
    def slack_app_token(self) -> str | None:
        return self.get_env_optional("SLACK_APP_TOKEN")

    @property
    def slack_bot_token(self) -> str | None:
        return self.get_env_optional("SLACK_BOT_TOKEN")

    @property
    def alert_email_from(self) -> str | None:
        return self.get_env_optional("ALERT_EMAIL_FROM")

    @property
    def alert_email_to(self) -> str | None:
        return self.get_env_optional("ALERT_EMAIL_TO")

    @property
    def smtp_host(self) -> str | None:
        return self.get_env_optional("SMTP_HOST")

    @property
    def smtp_port(self) -> int:
        raw = self.get_env_optional("SMTP_PORT", "587")
        return int(raw) if raw is not None else 587

    @property
    def smtp_user(self) -> str | None:
        return self.get_env_optional("SMTP_USER")

    @property
    def smtp_pass(self) -> str | None:
        return self.get_env_optional("SMTP_PASS")

    @property
    def smtp_use_tls(self) -> bool:
        raw = (self.get_env_optional("SMTP_USE_TLS", "true") or "true").strip().lower()
        return raw in {"1", "true", "yes", "y", "on"}

    # --- Learning / memory (shadow-only) ---
    @property
    def learning(self) -> dict[str, Any]:
        return self._config.get("learning", {})

    @property
    def learning_export_enabled(self) -> bool:
        return bool(self.learning.get("export_enabled", False))

    @property
    def learning_export_day_of_week(self) -> str:
        return str(self.learning.get("export_day_of_week", "sun")).lower()

    @property
    def learning_export_time_utc(self) -> str:
        return str(self.learning.get("export_time_utc", "13:00"))

    @property
    def learning_export_train_enabled(self) -> bool:
        return bool(self.learning.get("export_train_enabled", False))

    @property
    def learning_export_sync_embeddings_enabled(self) -> bool:
        return bool(self.learning.get("export_sync_embeddings_enabled", False))

    @property
    def learning_export_dataset_version(self) -> str:
        return str(self.learning.get("export_dataset_version", "v6"))

    @property
    def learning_success_min_profit_per_day_pct(self) -> float:
        return float(self.learning.get("success_min_profit_per_day_pct", 0.25))

    @property
    def learning_stall_min_gain_per_day_pct(self) -> float:
        return float(self.learning.get("stall_min_gain_per_day_pct", -0.05))

    @property
    def learning_embeddings_enabled(self) -> bool:
        return bool(self.learning.get("embeddings_enabled", False))

    @property
    def learning_embedding_daily_budget_gbp(self) -> float:
        return float(self.learning.get("embedding_daily_budget_gbp", 0.25))

    @property
    def learning_memory_inject_strategy(self) -> bool:
        return bool(self.learning.get("memory_inject_strategy", False))

    @property
    def learning_neo4j_enabled(self) -> bool:
        return bool(self.learning.get("neo4j_enabled", False))

    @property
    def learning_neo4j_uri(self) -> str:
        return str(self.learning.get("neo4j_uri", "bolt://localhost:7687"))

    @property
    def learning_neo4j_user(self) -> str:
        return str(self.learning.get("neo4j_user", "neo4j"))

    @property
    def learning_neo4j_password(self) -> str | None:
        return os.environ.get("NEO4J_PASSWORD") or self.learning.get("neo4j_password")

    @property
    def learning_graphiti_enabled(self) -> bool:
        return bool(self.learning.get("graphiti_enabled", False))

    @property
    def learning_shadow_scoring_enabled(self) -> bool:
        return bool(self.learning.get("shadow_scoring_enabled", False))

    @property
    def learning_shadow_policies(self) -> list[str]:
        raw = self.learning.get("shadow_policies")
        if isinstance(raw, list) and raw:
            return [str(x) for x in raw]
        return ["challenger_gbm", "challenger_memory", "challenger_combined"]

    @property
    def learning_evaluate_enabled(self) -> bool:
        return bool(self.learning.get("evaluate_enabled", True))

    @property
    def learning_evaluate_day_of_week(self) -> str:
        return str(self.learning.get("evaluate_day_of_week", "sun"))

    @property
    def learning_evaluate_time_utc(self) -> str:
        return str(self.learning.get("evaluate_time_utc", "14:00"))

    @property
    def learning_gbm_veto_threshold(self) -> float:
        return float(self.learning.get("gbm_veto_threshold", 0.35))

    @property
    def learning_gbm_prioritize_threshold(self) -> float:
        return float(self.learning.get("gbm_prioritize_threshold", 0.40))

    @property
    def learning_memory_veto_threshold(self) -> float:
        return float(self.learning.get("memory_veto_threshold", 0.5))

    @property
    def learning_mlflow_enabled(self) -> bool:
        return bool(self.learning.get("mlflow_enabled", False))

    @property
    def learning_mlflow_uri(self) -> str:
        return str(self.learning.get("mlflow_uri", "file:./data/learning/mlflow"))

    @property
    def learning_alerts_enabled(self) -> bool:
        return bool(self.learning.get("alerts_enabled", True))

    @property
    def learning_alerts_shadow_disagreement_threshold(self) -> float:
        return float(self.learning.get("alerts_shadow_disagreement_threshold", 0.5))

    @property
    def learning_alerts_min_shadow_scores(self) -> int:
        return int(self.learning.get("alerts_min_shadow_scores", 20))

    @property
    def learning_compute_alpha_enabled(self) -> bool:
        return bool(self.learning.get("compute_alpha_enabled", True))

    # --- Dashboard ---
    @property
    def dashboard(self) -> dict[str, Any]:
        return self._config.get("dashboard", {})

    @property
    def dashboard_enabled(self) -> bool:
        return bool(self.dashboard.get("enabled", True))

    @property
    def dashboard_events_enabled(self) -> bool:
        return bool(self.dashboard.get("events_enabled", True))

    @property
    def dashboard_sse_poll_interval_seconds(self) -> float:
        return max(1.0, float(self.dashboard.get("sse_poll_interval_seconds", 5.0)))

    @property
    def dashboard_cors_origins(self) -> list[str] | None:
        origins = self.dashboard.get("cors_origins")
        if isinstance(origins, list) and origins:
            return origins
        return None

    @property
    def dashboard_api_key(self) -> str | None:
        """Deprecated dashboard API key env var retained for bootstrap rotation only."""
        return os.environ.get("DASHBOARD_API_KEY") or None

    @property
    def dashboard_operator_username(self) -> str | None:
        """Operator username for dashboard session login."""
        return os.environ.get("DASHBOARD_OPERATOR_USERNAME") or None

    @property
    def dashboard_operator_password_hash(self) -> str | None:
        """PBKDF2 password hash for dashboard session login."""
        return os.environ.get("DASHBOARD_OPERATOR_PASSWORD_HASH") or None

    @property
    def dashboard_session_secret(self) -> str | None:
        """HMAC signing secret for dashboard operator sessions."""
        return os.environ.get("DASHBOARD_SESSION_SECRET") or None

    @property
    def dashboard_insecure_dev_mode(self) -> bool:
        """Allow localhost HTTP operator login for development only."""
        raw = (os.environ.get("DASHBOARD_INSECURE_DEV_MODE") or "false").strip().lower()
        return raw in {"1", "true", "yes", "y", "on"}


    # --- Ranking (US-14.1) ---
    @property
    def ranking(self) -> dict[str, Any]:
        block = self._config.get("ranking", {})
        return block if isinstance(block, dict) else {}

    @property
    def ranking_enabled(self) -> bool:
        """Kill switch for the daily universe ranking job."""
        return bool(self.ranking.get("enabled", True))

    @property
    def ranking_weights(self) -> dict[str, float]:
        """Quality-off weights. The live arms and the backtest both read this map."""
        raw = self.ranking.get(
            "weights",
            {"mom_12_1": 0.375, "mom_6": 0.1875, "industry_rs": 0.25, "low_vol": 0.1875},
        )
        if not isinstance(raw, dict):
            return {"mom_12_1": 0.375, "mom_6": 0.1875, "industry_rs": 0.25, "low_vol": 0.1875}
        return {str(key): float(value) for key, value in raw.items()}

    @property
    def ranking_liquidity_floor_gbp(self) -> float:
        return float(self.ranking.get("liquidity_floor_gbp", 500_000))

    @property
    def ranking_top_n(self) -> int:
        return int(self.ranking.get("top_n_shortlist", 40))

    @property
    def ranking_trend_filter_days(self) -> int:
        return int(self.ranking.get("trend_filter_days", 200))

    # --- Backtest (US-14.2) ---
    @property
    def backtest(self) -> dict[str, Any]:
        block = self._config.get("backtest", {})
        return block if isinstance(block, dict) else {}

    @property
    def backtest_base_currency(self) -> str:
        return str(self.backtest.get("base_currency", "GBP"))

    @property
    def backtest_fx_rates_required(self) -> bool:
        return bool(self.backtest.get("fx_rates_required", True))

    @property
    def backtest_fx_round_trip_pct(self) -> float:
        """Full round-trip FX fee in percent. Each fill is charged half."""
        return float(self.backtest.get("fx_round_trip_pct", 0.30))

    @property
    def backtest_slippage_bps(self) -> float:
        return float(self.backtest.get("slippage_bps", 15))

    @property
    def backtest_auto_adjust(self) -> bool:
        """Unadjusted bars. Dividends are credited in cash, never baked into price."""
        return bool(self.backtest.get("auto_adjust", False))

    @property
    def backtest_start(self) -> str:
        return str(self.backtest.get("start", "2012-01-01"))

    @property
    def backtest_point_in_time_universe(self) -> bool:
        return bool(self.backtest.get("point_in_time_universe", True))

    # --- Arms (policy keys used by the US-14.2 backtest; live tracker is US-14.3) ---
    @property
    def arms(self) -> dict[str, Any]:
        block = self._config.get("arms", {})
        return block if isinstance(block, dict) else {}

    @property
    def arms_enabled(self) -> bool:
        """Kill switch for the live arm tracker. The backtest does not read it."""
        return bool(self.arms.get("enabled", False))

    @property
    def arms_index_ticker(self) -> str:
        return str(self.arms.get("index_ticker", "^SP500TR"))

    @property
    def arms_rules_rank_n(self) -> int:
        return int(self.arms.get("rules_rank_n", 12))

    @property
    def arms_max_new_positions_per_day(self) -> int:
        return int(self.arms.get("max_new_positions_per_day", 5))

    @property
    def arms_rebalance_cadence(self) -> str:
        """The one cadence. Monthly until a coverage-complete grid says otherwise."""
        return str(self.arms.get("rebalance_cadence", "monthly"))

    @property
    def arms_rules_exit_rank_mult(self) -> float:
        """Rank exit fires only when rank is worse than this times ``rules_rank_n``."""
        return float(self.arms.get("rules_exit_rank_mult", 2))

    @property
    def arms_start_date(self) -> date | None:
        """First marking day. Unset until the forward run is deliberately started."""
        raw = self.arms.get("start_date")
        if raw is None or str(raw).strip() == "":
            return None
        return date.fromisoformat(str(raw)[:10])

    @property
    def arms_initial_capital_gbp(self) -> float | None:
        raw = self.arms.get("initial_capital_gbp")
        if raw is None or str(raw).strip() == "":
            return None
        return float(raw)

    # --- Ledger constants the Rules policy reads. The live ledger is US-14.5. ---
    @property
    def ledger(self) -> dict[str, Any]:
        block = self._config.get("ledger", {})
        return block if isinstance(block, dict) else {}

    @property
    def ledger_enabled(self) -> bool:
        """Kill switch for the live ledger. Policy constants below stay readable."""
        return bool(self.ledger.get("enabled", False))

    @property
    def ledger_min_hold_trading_days(self) -> int:
        return int(self.ledger.get("min_hold_trading_days", 10))

    @property
    def ledger_trend_break_lookback_days(self) -> int:
        return int(self.ledger.get("trend_break_lookback_days", 200))

    @property
    def ledger_ten_week_low_exit(self) -> bool:
        return bool(self.ledger.get("ten_week_low_exit", True))

    @property
    def ledger_vol_target_annual(self) -> float:
        return float(self.ledger.get("vol_target_annual", 0.15))

    @property
    def ledger_correlation_penalty(self) -> float:
        return float(self.ledger.get("correlation_penalty", 0.5))

    @property
    def ledger_atr_stop_mult(self) -> float:
        return float(self.ledger.get("atr_stop_mult", 2.5))


# Singleton
_settings: Settings | None = None


def get_settings() -> Settings:
    """Get or create the global settings instance."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
