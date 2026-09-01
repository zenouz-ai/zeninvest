"""Intelligent stop-loss management: reassessment, trailing stops, and limit orders.

Since Trading 212 does not support native trailing stops or order modification,
this module implements software-based equivalents by cancelling and replacing
stop orders. Cycle and refresh maintenance goes through ``maintain_stops`` so
each ticker is replaced at most once per run (reassess / trailing / profit-lock
are planned against an in-memory pending book, then the final price is sent).
"""

from datetime import datetime, timezone
from typing import Any

from src.agents.execution.order_manager import OrderManager
from src.agents.execution.protective_stop import (
    clamp_stop_price,
    effective_stop_loss_pct,
    is_profit_side_stop,
    lot_state_from_events,
    should_widen_premature_loss_stop,
    unrealized_pnl_pct,
)
from src.agents.execution.t212_client import T212Client
from src.data.database import get_session
from src.data.models import Order, StopLossAdjustment
from src.utils.config import get_settings
from src.utils.logger import get_logger

logger = get_logger("stop_loss_manager")


class StopLossManager:
    """Manages stop-loss lifecycle: reassessment, trailing ratchets, and limit orders."""

    def __init__(
        self,
        order_manager: OrderManager,
        client: T212Client | None = None,
        dry_run: bool = False,
    ) -> None:
        self.order_manager = order_manager
        self.client = client or order_manager.client
        self.dry_run = dry_run
        self.settings = get_settings()

    def maintain_stops(
        self,
        positions: list[dict[str, Any]],
        stocks_data: list[dict[str, Any]],
        cycle_id: str | None = None,
        profit_lock_context: dict[str, dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Plan missing / reassess / trailing / profit-lock and replace each ticker once.

        Later policies overlay earlier ones in memory. The original broker stop is
        cancelled only when the final planned price is sent, so a cycle cannot
        widen then immediately re-tighten the same name.
        """
        if not self.settings.order_management_enabled:
            return []

        broker_pending = self._get_pending_stops()
        working = {ticker: dict(order) for ticker, order in broker_pending.items()}
        plans_by_ticker: dict[str, dict[str, Any]] = {}

        def _absorb(plans: list[dict[str, Any]]) -> None:
            for plan in plans:
                ticker = str(plan["ticker"])
                plans_by_ticker[ticker] = plan
                prev = working.get(ticker, {})
                working[ticker] = {
                    **prev,
                    "ticker": ticker,
                    "stopPrice": plan["new_stop_price"],
                    "id": prev.get("id") or prev.get("orderId"),
                    "quantity": plan["quantity"],
                }

        _absorb(self._plan_missing_stops(positions, stocks_data, working, cycle_id))
        _absorb(self._plan_reassess_stops(positions, stocks_data, working, cycle_id))
        _absorb(self._plan_trailing_stops(positions, working, cycle_id, profit_lock_context))
        _absorb(self._plan_profit_locks(positions, working, profit_lock_context or {}, cycle_id))

        results: list[dict[str, Any]] = []
        for ticker, plan in plans_by_ticker.items():
            result = self._replace_stop(
                ticker=ticker,
                quantity=float(plan["quantity"]),
                new_stop_price=float(plan["new_stop_price"]),
                current_price=float(plan["current_price"]),
                old_stop_info=broker_pending.get(ticker),
                adjustment_type=str(plan["adjustment_type"]),
                trigger_reason=str(plan["trigger_reason"]),
                atr_value=plan.get("atr_value"),
                high_water_mark=plan.get("high_water_mark"),
                tier_gain_trigger_pct=plan.get("tier_gain_trigger_pct"),
                tier_min_lock_pct=plan.get("tier_min_lock_pct"),
                tier_rule_label=plan.get("tier_rule_label"),
                cycle_id=cycle_id,
            )
            results.append(result)
        return results

    def reassess_stops(
        self,
        positions: list[dict[str, Any]],
        stocks_data: list[dict[str, Any]],
        cycle_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Reassess stop-losses for all held positions based on current ATR.

        For each position:
        1. Look up its existing pending stop order (from T212 or DB).
        2. Compute a new volatility-based stop level: price - (ATR * multiplier).
        3. Clamp to [min_stop_distance_pct, max_stop_distance_pct].
        4. If only_tighten_stops is True, only move stop *up* (tighter).
        5. Cancel old stop and place new one if the level changed materially.

        Returns a list of adjustment result dicts.
        """
        if not self.settings.reassess_stops_enabled:
            return []
        pending_stops = self._get_pending_stops()
        return [
            self._commit_plan(plan, pending_stops)
            for plan in self._plan_reassess_stops(positions, stocks_data, pending_stops, cycle_id)
        ]

    def place_missing_stops(
        self,
        positions: list[dict[str, Any]],
        stocks_data: list[dict[str, Any]],
        cycle_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Place stop-loss for positions that have none.

        For each position without a pending stop, place one using default_stop_loss_pct
        (or ATR-based if available and reassess_stops would use it).
        """
        if not self.settings.order_management_enabled:
            return []
        pending_stops = self._get_pending_stops()
        results: list[dict[str, Any]] = []
        for plan in self._plan_missing_stops(positions, stocks_data, pending_stops, cycle_id):
            result = self._commit_plan(plan, pending_stops)
            results.append(result)
            logger.info(f"Placed missing stop for {plan['ticker']} @ {plan['new_stop_price']}")
        return results

    def apply_trailing_stops(
        self,
        positions: list[dict[str, Any]],
        cycle_id: str | None = None,
        profit_lock_context: dict[str, dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Apply trailing stop logic: ratchet stops up as price makes new highs.

        Uses a high-water mark (HWM) tracked via the most recent StopLossAdjustment
        for each ticker. The stop is set at HWM * (1 - trail_pct/100).
        Unknown P&L fails closed (does not trail). Young lots trail only when the
        computed stop is above entry so Wave 1 −20% floors are not undone.
        """
        if not self.settings.trailing_stops_enabled:
            return []
        pending_stops = self._get_pending_stops()
        return [
            self._commit_plan(plan, pending_stops)
            for plan in self._plan_trailing_stops(
                positions, pending_stops, cycle_id, profit_lock_context
            )
        ]

    def enforce_profit_locks(
        self,
        positions: list[dict[str, Any]],
        *,
        profit_lock_context: dict[str, dict[str, Any]],
        cycle_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Ensure winners above the sell-profit threshold have a qualifying broker stop."""
        if not profit_lock_context:
            return []
        pending_stops = self._get_pending_stops()
        return [
            self._commit_plan(plan, pending_stops)
            for plan in self._plan_profit_locks(
                positions, pending_stops, profit_lock_context, cycle_id
            )
        ]

    def _commit_plan(
        self,
        plan: dict[str, Any],
        pending_stops: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        ticker = str(plan["ticker"])
        result = self._replace_stop(
            ticker=ticker,
            quantity=float(plan["quantity"]),
            new_stop_price=float(plan["new_stop_price"]),
            current_price=float(plan["current_price"]),
            old_stop_info=pending_stops.get(ticker),
            adjustment_type=str(plan["adjustment_type"]),
            trigger_reason=str(plan["trigger_reason"]),
            atr_value=plan.get("atr_value"),
            high_water_mark=plan.get("high_water_mark"),
            tier_gain_trigger_pct=plan.get("tier_gain_trigger_pct"),
            tier_min_lock_pct=plan.get("tier_min_lock_pct"),
            tier_rule_label=plan.get("tier_rule_label"),
            cycle_id=plan.get("cycle_id"),
        )
        pending_stops[ticker] = {
            **pending_stops.get(ticker, {}),
            "ticker": ticker,
            "stopPrice": plan["new_stop_price"],
            "quantity": plan["quantity"],
        }
        return result

    def _plan_reassess_stops(
        self,
        positions: list[dict[str, Any]],
        stocks_data: list[dict[str, Any]],
        pending_stops: dict[str, dict[str, Any]],
        cycle_id: str | None,
    ) -> list[dict[str, Any]]:
        if not self.settings.reassess_stops_enabled:
            return []

        data_by_ticker = {s.get("ticker", ""): s for s in stocks_data}
        plans: list[dict[str, Any]] = []

        for pos in positions:
            ticker = self._ticker_from_position(pos)
            quantity = float(pos.get("quantity", 0))
            current_price = float(pos.get("currentPrice", 0))
            if not ticker or quantity <= 0 or current_price <= 0:
                continue

            stock = data_by_ticker.get(ticker, {})
            atr = self._extract_atr(stock)
            atr_stop: float | None = None
            if atr is not None and atr > 0:
                atr_stop = self._compute_volatility_stop(current_price, atr)

            tier_meta, tier_stop = self._tiered_stop_for_position(pos, current_price)
            holding_days, entry_price = self._lot_state_for_ticker(ticker)
            if entry_price is None:
                entry_price = self._position_average_price(pos)

            is_young = self._is_young_lot(holding_days)
            early_pct = self._protective_stop_pct(holding_days) if is_young else None

            if atr_stop is None and tier_stop is None:
                if not is_young:
                    logger.debug(f"No ATR or tiered stop for {ticker}, skipping reassessment")
                    continue
                # Wave 1: still lift a premature tight loss stop when ATR is missing.
                new_stop = round(
                    current_price * (1 + float(self.settings.default_stop_loss_pct) / 100),
                    2,
                )
                candidate_is_profit_side = False
            else:
                new_stop = max(candidate for candidate in [atr_stop, tier_stop] if candidate is not None)
                # Only skip the early-wide floor for stops above entry. A tier
                # can sit at/below fill (GBP P&L vs native price); matching the
                # tier pick alone must not count as profit-side.
                candidate_is_profit_side = is_profit_side_stop(new_stop, entry_price)

            old_stop_info = pending_stops.get(ticker)
            old_stop_price = float(old_stop_info["stopPrice"]) if old_stop_info else None

            # Early-wide applies to loss stops only. Do not lower a profit-lock
            # or ratchet the floor down as last price falls — floor vs entry.
            if is_young and early_pct is not None and not candidate_is_profit_side:
                new_stop = self._apply_early_wide_clamp(
                    new_stop,
                    current_price=current_price,
                    entry_price=entry_price,
                    holding_days=holding_days,
                )

            allow_widen_early = should_widen_premature_loss_stop(
                old_stop_price,
                entry_price=entry_price,
                stop_loss_pct=early_pct,
            )

            # Only tighten: skip if new stop is lower than existing — except Wave 1
            # one-time widen of a premature −12% loss stop down to the entry floor.
            if (
                self.settings.only_tighten_stops
                and old_stop_price is not None
                and new_stop <= old_stop_price
                and not allow_widen_early
            ):
                logger.debug(
                    f"{ticker}: new stop {new_stop:.2f} <= existing {old_stop_price:.2f}, skipping (only_tighten)"
                )
                continue

            # Skip if change is negligible (< 0.5%)
            if old_stop_price and abs(new_stop - old_stop_price) / old_stop_price < 0.005:
                continue

            trigger_reason = "volatility_adjust"
            if atr_stop is None and tier_stop is None:
                trigger_reason = "early_wide_align"
            elif atr_stop is not None and tier_stop is not None:
                trigger_reason = "volatility_and_tier_lock"
            elif tier_stop is not None:
                trigger_reason = "tier_profit_lock"

            plans.append({
                "ticker": ticker,
                "quantity": quantity,
                "new_stop_price": new_stop,
                "current_price": current_price,
                "adjustment_type": "reassess",
                "trigger_reason": trigger_reason,
                "atr_value": atr,
                "tier_gain_trigger_pct": float(tier_meta["unrealized_gain_pct"]) if tier_meta else None,
                "tier_min_lock_pct": float(tier_meta["min_lock_pct"]) if tier_meta else None,
                "tier_rule_label": str(tier_meta["rule_label"]) if tier_meta else None,
                "cycle_id": cycle_id,
            })

        return plans

    def _plan_missing_stops(
        self,
        positions: list[dict[str, Any]],
        stocks_data: list[dict[str, Any]],
        pending_stops: dict[str, dict[str, Any]],
        cycle_id: str | None,
    ) -> list[dict[str, Any]]:
        if not self.settings.order_management_enabled:
            return []

        data_by_ticker = {s.get("ticker", ""): s for s in stocks_data}
        plans: list[dict[str, Any]] = []

        for pos in positions:
            ticker = self._ticker_from_position(pos)
            quantity = float(pos.get("quantity", 0))
            current_price = float(pos.get("currentPrice", 0))
            if not ticker or quantity <= 0 or current_price <= 0:
                continue
            if ticker in pending_stops:
                continue

            holding_days, entry_price = self._lot_state_for_ticker(ticker)
            if entry_price is None:
                entry_price = self._position_average_price(pos)
            stock = data_by_ticker.get(ticker, {})
            atr = self._extract_atr(stock)
            if atr is not None and atr > 0 and self.settings.reassess_stops_enabled:
                new_stop = self._compute_volatility_stop(current_price, atr)
                stop_loss_pct = -((current_price - new_stop) / current_price * 100)
            else:
                stop_loss_pct = self.settings.default_stop_loss_pct
                new_stop = round(current_price * (1 + stop_loss_pct / 100), 2)

            if getattr(self.settings, "early_wide_stop_enabled", False):
                stop_loss_pct = self._protective_stop_pct(
                    holding_days, requested_pct=stop_loss_pct
                )
                new_stop = self._apply_early_wide_clamp(
                    new_stop,
                    current_price=current_price,
                    entry_price=entry_price,
                    holding_days=holding_days,
                    requested_pct=stop_loss_pct,
                )

            if stop_loss_pct >= 0:
                logger.debug(f"{ticker}: invalid stop_loss_pct {stop_loss_pct}, skipping")
                continue

            plans.append({
                "ticker": ticker,
                "quantity": quantity,
                "new_stop_price": new_stop,
                "current_price": current_price,
                "adjustment_type": "place_missing",
                "trigger_reason": "no_stop",
                "atr_value": atr,
                "cycle_id": cycle_id,
            })

        return plans

    def _plan_trailing_stops(
        self,
        positions: list[dict[str, Any]],
        pending_stops: dict[str, dict[str, Any]],
        cycle_id: str | None,
        profit_lock_context: dict[str, dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        if not self.settings.trailing_stops_enabled:
            return []

        trail_pct = self.settings.trailing_stop_default_trail_pct
        min_profit_pct_raw = getattr(self.settings, "trailing_stop_min_profit_pct", None)
        if isinstance(min_profit_pct_raw, (int, float)):
            min_profit_pct = float(min_profit_pct_raw)
        else:
            min_profit_pct = 20.0

        plans: list[dict[str, Any]] = []
        for pos in positions:
            ticker = self._ticker_from_position(pos)
            quantity = float(pos.get("quantity", 0))
            current_price = float(pos.get("currentPrice", 0))
            if not ticker or quantity <= 0 or current_price <= 0:
                continue

            if min_profit_pct > 0 and not self._trailing_profit_eligible(pos, ticker, min_profit_pct):
                continue

            prev_hwm = self._get_last_hwm(ticker)
            hwm = max(current_price, prev_hwm) if prev_hwm else current_price

            new_stop = round(hwm * (1 - trail_pct / 100), 2)
            old_stop_info = pending_stops.get(ticker)
            old_stop_price = float(old_stop_info["stopPrice"]) if old_stop_info else None
            profit_lock = (profit_lock_context or {}).get(ticker, {})
            required_stop_from_context = float(profit_lock.get("required_stop_price", 0) or 0)
            tier_meta, tier_stop = self._tiered_stop_for_position(pos, current_price)
            required_stop = max(required_stop_from_context, tier_stop or 0)
            if required_stop > 0 and new_stop < required_stop:
                new_stop = round(required_stop, 2)

            holding_days, entry_price = self._lot_state_for_ticker(ticker)
            if entry_price is None:
                entry_price = self._position_average_price(pos)
            if self._is_young_lot(holding_days) and not is_profit_side_stop(new_stop, entry_price):
                logger.debug(
                    f"{ticker}: trailing skipped on young lot (stop {new_stop} not above entry {entry_price})"
                )
                continue

            # Guard: trailing stop must remain below current price
            if new_stop >= current_price:
                logger.warning(
                    f"Trailing ratchet skipped for {ticker}: computed stop {new_stop} >= "
                    f"current_price {current_price} (price may have fallen below HWM-stop level)"
                )
                self._record_adjustment(
                    ticker=ticker,
                    adjustment_type="trailing",
                    old_stop_price=old_stop_price,
                    new_stop_price=new_stop,
                    current_price=current_price,
                    high_water_mark=hwm,
                    trigger_reason="trailing_ratchet_invalid",
                    status="skipped",
                    tier_gain_trigger_pct=float(tier_meta["unrealized_gain_pct"]) if tier_meta else None,
                    tier_min_lock_pct=float(tier_meta["min_lock_pct"]) if tier_meta else None,
                    tier_rule_label=str(tier_meta["rule_label"]) if tier_meta else None,
                    cycle_id=cycle_id,
                )
                continue

            # Only move stop up
            if old_stop_price is not None and new_stop <= old_stop_price:
                # Still record HWM update even if stop doesn't move
                if hwm > (prev_hwm or 0):
                    self._record_adjustment(
                        ticker=ticker,
                        adjustment_type="trailing",
                        old_stop_price=old_stop_price,
                        new_stop_price=old_stop_price,  # unchanged
                        current_price=current_price,
                        high_water_mark=hwm,
                        trigger_reason="hwm_update_no_ratchet",
                        status="skipped",
                        tier_gain_trigger_pct=float(tier_meta["unrealized_gain_pct"]) if tier_meta else None,
                        tier_min_lock_pct=float(tier_meta["min_lock_pct"]) if tier_meta else None,
                        tier_rule_label=str(tier_meta["rule_label"]) if tier_meta else None,
                        cycle_id=cycle_id,
                    )
                continue

            plans.append({
                "ticker": ticker,
                "quantity": quantity,
                "new_stop_price": new_stop,
                "current_price": current_price,
                "adjustment_type": "trailing",
                "trigger_reason": "trailing_ratchet",
                "high_water_mark": hwm,
                "tier_gain_trigger_pct": float(tier_meta["unrealized_gain_pct"]) if tier_meta else None,
                "tier_min_lock_pct": float(tier_meta["min_lock_pct"]) if tier_meta else None,
                "tier_rule_label": str(tier_meta["rule_label"]) if tier_meta else None,
                "cycle_id": cycle_id,
            })

        return plans

    def _plan_profit_locks(
        self,
        positions: list[dict[str, Any]],
        pending_stops: dict[str, dict[str, Any]],
        profit_lock_context: dict[str, dict[str, Any]],
        cycle_id: str | None,
    ) -> list[dict[str, Any]]:
        if not profit_lock_context:
            return []

        positions_by_ticker = {
            self._ticker_from_position(pos): pos
            for pos in positions
            if self._ticker_from_position(pos)
        }
        plans: list[dict[str, Any]] = []

        for ticker, context in profit_lock_context.items():
            pos = positions_by_ticker.get(ticker)
            if not pos:
                continue
            quantity = float(pos.get("quantity", 0) or 0)
            current_price = float(pos.get("currentPrice", 0) or 0)
            if quantity <= 0 or current_price <= 0:
                continue

            required_stop_price = float(context.get("required_stop_price", 0) or 0)
            if required_stop_price <= 0:
                continue

            # Context is built from the broker book before this pass. Missing /
            # reassess / trailing may already have a full-qty tighter stop in
            # ``pending_stops`` (the in-memory working book).
            old_stop_info = pending_stops.get(ticker)
            old_stop_price = float(old_stop_info["stopPrice"]) if old_stop_info else None
            working_qty = 0.0
            if old_stop_info:
                try:
                    working_qty = abs(float(old_stop_info.get("quantity", 0) or 0))
                except (TypeError, ValueError):
                    working_qty = 0.0
            protected_qty = max(float(context.get("protected_qty", 0) or 0), working_qty)

            if protected_qty >= quantity and old_stop_price is not None and old_stop_price >= required_stop_price:
                self._record_adjustment(
                    ticker=ticker,
                    adjustment_type="profit_lock",
                    old_stop_price=old_stop_price,
                    new_stop_price=old_stop_price,
                    current_price=current_price,
                    trigger_reason="profit_lock_stop_already_sufficient",
                    status="ok",
                    cycle_id=cycle_id,
                )
                continue

            new_stop = required_stop_price
            if old_stop_price is not None:
                new_stop = max(old_stop_price, required_stop_price)

            plans.append({
                "ticker": ticker,
                "quantity": quantity,
                "new_stop_price": new_stop,
                "current_price": current_price,
                "adjustment_type": "profit_lock",
                "trigger_reason": "profit_lock_stop_placed",
                "cycle_id": cycle_id,
            })

        return plans

    @staticmethod
    def _ticker_from_position(pos: dict[str, Any]) -> str:
        return str((pos.get("instrument") or {}).get("ticker") or pos.get("ticker", "") or "")

    def _is_young_lot(self, holding_days: float | None) -> bool:
        if not bool(getattr(self.settings, "early_wide_stop_enabled", False)):
            return False
        if holding_days is None:
            return False
        return holding_days < float(getattr(self.settings, "early_wide_stop_hold_days", 12.0))

    def _trailing_profit_eligible(
        self,
        pos: dict[str, Any],
        ticker: str,
        min_profit_pct: float,
    ) -> bool:
        """True when unrealised P&L (or pace) qualifies for trailing.

        Unknown P&L fails closed. T212 portfolio rows typically have
        ``averagePrice`` / ``currentPrice`` rather than ``walletImpact``.
        """
        pnl_pct = unrealized_pnl_pct(pos)
        if pnl_pct is None:
            return False
        if pnl_pct >= min_profit_pct:
            return True
        if pnl_pct <= 0:
            return False
        if not bool(getattr(self.settings, "trailing_stop_pace_trigger_enabled", False)):
            return False
        held_days = self._held_days_for_trailing(pos, ticker)
        if held_days is None or held_days <= 0:
            return False
        return (pnl_pct / held_days) >= float(self.settings.trailing_stop_min_gain_per_day_pct)

    def _held_days_for_trailing(self, pos: dict[str, Any], ticker: str) -> float | None:
        held_days_raw = pos.get("held_days")
        if held_days_raw is None:
            held_hours = pos.get("held_hours")
            if held_hours is not None:
                try:
                    held_days_raw = float(held_hours) / 24.0
                except (TypeError, ValueError):
                    held_days_raw = None
        try:
            if held_days_raw is not None:
                return float(held_days_raw)
        except (TypeError, ValueError):
            pass
        days, _ = self._lot_state_for_ticker(ticker)
        return days

    def place_limit_buy(
        self,
        ticker: str,
        target_amount_gbp: float,
        current_price: float,
        offset_pct: float | None = None,
        strategy: str | None = None,
        conviction: int | None = None,
        cycle_id: str | None = None,
    ) -> dict[str, Any]:
        """Place a limit BUY order below the current price for dip-buying.

        Args:
            ticker: Instrument ticker.
            target_amount_gbp: Target trade value.
            current_price: Current market price.
            offset_pct: % below current price for limit. Uses config default if None.
            strategy: Strategy name for audit.
            conviction: Conviction score.
            cycle_id: Cycle identifier.
        """
        if not self.settings.limit_orders_enabled:
            return {"status": "skipped", "reason": "limit_orders_disabled"}

        pct = offset_pct or self.settings.limit_order_default_offset_pct
        limit_price = round(current_price * (1 - pct / 100), 2)
        validity = self.settings.limit_order_time_validity

        from src.agents.execution.t212_client import calculate_quantity

        quantity = calculate_quantity(target_amount_gbp, limit_price)
        if quantity <= 0:
            return {"status": "skipped", "reason": "zero_quantity"}
        order_value = quantity * limit_price
        can_place, reject_reason = self.order_manager._passes_min_order_value(
            action="BUY",
            order_type="limit",
            value_gbp=order_value,
            allow_below_min_full_sell=False,
        )
        if not can_place:
            logger.info(
                f"Limit BUY skipped: {ticker} value £{order_value:.2f} below minimum "
                f"£{self.settings.min_order_value_gbp:.2f}"
            )
            return {"status": "skipped", "order_type": "limit", "reason": reject_reason}

        can_place_off_hours, warning_note = self.order_manager.check_off_hours_order_policy(
            ticker=ticker,
            action="BUY",
            order_type="limit",
        )
        if not can_place_off_hours:
            return {
                "status": "skipped",
                "order_type": "limit",
                "reason": "outside_regular_market_session",
                "warning_note": warning_note,
            }

        if self.dry_run:
            logger.info(
                f"[DRY RUN] Would place limit BUY: {quantity} x {ticker} "
                f"@ limit={limit_price} (current={current_price}, offset={pct}%)"
            )
            order = self.order_manager._log_order(
                ticker=ticker,
                action="BUY",
                order_type="limit",
                quantity=quantity,
                limit_price=limit_price,
                price=current_price,
                value_gbp=order_value,
                status="dry_run",
                strategy=strategy,
                conviction=conviction,
                warning_note=warning_note,
            )
            self._record_adjustment(
                ticker=ticker,
                adjustment_type="limit_order",
                new_stop_price=limit_price,
                current_price=current_price,
                trigger_reason="limit_dip",
                status="dry_run",
                cycle_id=cycle_id,
            )
            return {
                "status": "dry_run",
                "order_type": "limit",
                "order_id": order.id,
                "ticker": ticker,
                "limit_price": limit_price,
                "quantity": quantity,
                "warning_note": warning_note,
            }

        try:
            result = self.client.place_limit_order(
                ticker=ticker,
                quantity=quantity,
                limit_price=limit_price,
                time_validity=validity,
            )
            t212_order_id = result.get("id") or result.get("orderId")

            order = self.order_manager._log_order(
                ticker=ticker,
                action="BUY",
                order_type="limit",
                quantity=quantity,
                limit_price=limit_price,
                price=current_price,
                value_gbp=order_value,
                t212_order_id=str(t212_order_id) if t212_order_id else None,
                status="pending",
                strategy=strategy,
                conviction=conviction,
                warning_note=warning_note,
            )
            self._record_adjustment(
                ticker=ticker,
                adjustment_type="limit_order",
                new_stop_price=limit_price,
                current_price=current_price,
                trigger_reason="limit_dip",
                t212_new_order_id=str(t212_order_id) if t212_order_id else None,
                status="placed",
                cycle_id=cycle_id,
            )
            logger.info(
                f"Limit BUY placed: {quantity} x {ticker} @ {limit_price} "
                f"(order_id={t212_order_id})"
            )
            return {
                "status": "placed",
                "order_type": "limit",
                "order_id": order.id,
                "t212_order_id": t212_order_id,
                "ticker": ticker,
                "limit_price": limit_price,
                "quantity": quantity,
                "warning_note": warning_note,
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Limit BUY failed for {ticker}: {error_msg}")
            self.order_manager._log_order(
                ticker=ticker,
                action="BUY",
                order_type="limit",
                quantity=quantity,
                limit_price=limit_price,
                value_gbp=order_value,
                status="failed",
                strategy=strategy,
                warning_note=warning_note,
                error_message=error_msg,
            )
            self._record_adjustment(
                ticker=ticker,
                adjustment_type="limit_order",
                new_stop_price=limit_price,
                current_price=current_price,
                trigger_reason="limit_dip",
                status="failed",
                cycle_id=cycle_id,
            )
            return {"status": "failed", "order_type": "limit", "error": error_msg}

    # --- Internal helpers ---

    def _compute_volatility_stop(self, current_price: float, atr: float) -> float:
        """Compute stop price using ATR, clamped to configured bounds."""
        raw_distance = atr * self.settings.atr_multiplier
        raw_pct = (raw_distance / current_price) * 100

        clamped_pct = max(
            self.settings.min_stop_distance_pct,
            min(raw_pct, self.settings.max_stop_distance_pct),
        )
        return round(current_price * (1 - clamped_pct / 100), 2)

    def _protective_stop_pct(
        self,
        holding_days: float | None,
        requested_pct: float | None = None,
        *,
        unknown_hold_is_mature: bool = True,
    ) -> float:
        return effective_stop_loss_pct(
            holding_days=holding_days,
            requested_pct=requested_pct,
            default_pct=float(self.settings.default_stop_loss_pct),
            early_pct=float(getattr(self.settings, "early_stop_loss_pct", -20.0)),
            early_hold_days=float(getattr(self.settings, "early_wide_stop_hold_days", 12.0)),
            enabled=bool(getattr(self.settings, "early_wide_stop_enabled", False)),
            unknown_hold_is_mature=unknown_hold_is_mature,
        )

    def _apply_early_wide_clamp(
        self,
        stop_price: float,
        *,
        current_price: float,
        entry_price: float | None,
        holding_days: float | None,
        requested_pct: float | None = None,
    ) -> float:
        """Widen a loss-side stop to the entry-based early floor; leave profit-side stops."""
        if is_profit_side_stop(stop_price, entry_price):
            return round(stop_price, 2)
        pct = self._protective_stop_pct(holding_days, requested_pct=requested_pct)
        reference = entry_price if entry_price and entry_price > 0 else current_price
        return clamp_stop_price(reference, stop_price, pct)

    @staticmethod
    def _position_average_price(pos: dict[str, Any]) -> float | None:
        for key in ("averagePrice", "average_price"):
            try:
                value = float(pos.get(key))
            except (TypeError, ValueError):
                continue
            if value > 0:
                return value
        wallet = pos.get("walletImpact") or {}
        try:
            total_cost = float(wallet.get("totalCost") or 0)
            quantity = float(pos.get("quantity") or 0)
        except (TypeError, ValueError):
            return None
        if total_cost > 0 and quantity > 0:
            return total_cost / quantity
        return None

    def _lot_state_for_ticker(self, ticker: str) -> tuple[float | None, float | None]:
        """Holding days and entry price of the current lot.

        Filled broker-stop SELLs reset the lot (so a stop-out then re-buy is
        young). Pending / dry-run protective stops do not.
        """
        session = get_session()
        try:
            rows = (
                session.query(
                    Order.timestamp,
                    Order.action,
                    Order.order_type,
                    Order.status,
                    Order.price,
                    Order.decision_price,
                )
                .filter(
                    Order.ticker == ticker,
                    Order.action.in_(("BUY", "SELL")),
                    Order.status.in_(("filled", "dry_run")),
                )
                .all()
            )
            events: list[tuple[datetime, str, float | None]] = []
            for ts, action, order_type, status, price, decision_price in rows:
                if ts is None or not action:
                    continue
                otype = (order_type or "").lower()
                st = (status or "").lower()
                if otype == "stop":
                    if st != "filled":
                        continue
                elif otype not in ("market", "limit"):
                    continue
                fill = price if price is not None else decision_price
                try:
                    fill_f = float(fill) if fill is not None else None
                except (TypeError, ValueError):
                    fill_f = None
                if fill_f is not None and fill_f <= 0:
                    fill_f = None
                events.append((ts, str(action), fill_f))
            return lot_state_from_events(events)
        except Exception as exc:
            logger.warning("Could not resolve lot state for %s: %s", ticker, exc)
            return None, None
        finally:
            session.close()

    def _holding_days_for_ticker(self, ticker: str) -> float | None:
        days, _ = self._lot_state_for_ticker(ticker)
        return days

    def _replace_stop(
        self,
        ticker: str,
        quantity: float,
        new_stop_price: float,
        current_price: float,
        old_stop_info: dict[str, Any] | None,
        adjustment_type: str,
        trigger_reason: str,
        atr_value: float | None = None,
        high_water_mark: float | None = None,
        tier_gain_trigger_pct: float | None = None,
        tier_min_lock_pct: float | None = None,
        tier_rule_label: str | None = None,
        cycle_id: str | None = None,
    ) -> dict[str, Any]:
        """Cancel old stop first, then place new stop with emergency fallback.

        T212 only allows one pending stop per instrument at a time, so the old stop
        must be cancelled before placing the new one. If the new stop fails, an
        emergency fallback stop is re-placed at the old price to keep protection.
        """
        old_stop_price = float(old_stop_info["stopPrice"]) if old_stop_info else None
        cancelled_order_id = None

        # Cancel old stop FIRST — T212 only allows one pending stop per instrument.
        # Accept a brief unprotected window (milliseconds) as the lesser risk vs.
        # infinite ratchet failures from T212 rejecting two concurrent stops.
        if old_stop_info and not self.dry_run:
            old_order_id = old_stop_info.get("id") or old_stop_info.get("orderId")
            if old_order_id:
                try:
                    self.client.cancel_order(str(old_order_id))
                    cancelled_order_id = str(old_order_id)
                    self.order_manager.mark_order_cancelled_local(
                        cancelled_order_id,
                        reason=f"Cancelled before {adjustment_type} stop replacement",
                    )
                    logger.info(f"Cancelled old stop for {ticker}: order_id={old_order_id}")
                except Exception as e:
                    logger.warning(
                        f"Could not cancel old stop for {ticker} before ratchet: {e}. "
                        f"Attempting new stop placement anyway."
                    )

        # Place new stop
        stop_result = self.order_manager.place_stop_loss(
            ticker=ticker,
            quantity=quantity,
            current_price=current_price,
            stop_loss_pct=-((current_price - new_stop_price) / current_price * 100),
            strategy="order_management",
        )

        new_order_id = stop_result.get("t212_order_id")
        status = stop_result.get("status", "failed")

        # Emergency fallback: if new stop failed AND old stop was cancelled, re-place at old price
        if status == "failed" and cancelled_order_id and old_stop_price:
            logger.warning(
                f"New stop at {new_stop_price} failed for {ticker} — "
                f"re-placing emergency stop at old price {old_stop_price}"
            )
            fallback_pct = -((current_price - old_stop_price) / current_price * 100)
            fallback_result = self.order_manager.place_stop_loss(
                ticker=ticker,
                quantity=quantity,
                current_price=current_price,
                stop_loss_pct=fallback_pct,
                strategy="order_management",
            )
            fallback_status = fallback_result.get("status", "failed")
            if fallback_status in ("placed", "pending"):
                logger.info(f"Emergency fallback stop placed at {old_stop_price} for {ticker}")
            else:
                logger.error(
                    f"Emergency fallback stop also failed for {ticker} — "
                    f"position is now unprotected!"
                )

        self._record_adjustment(
            ticker=ticker,
            adjustment_type=adjustment_type,
            old_stop_price=old_stop_price,
            new_stop_price=new_stop_price,
            current_price=current_price,
            high_water_mark=high_water_mark,
            atr_value=atr_value,
            trigger_reason=trigger_reason,
            t212_cancelled_order_id=cancelled_order_id,
            t212_new_order_id=str(new_order_id) if new_order_id else None,
            status=status,
            tier_gain_trigger_pct=tier_gain_trigger_pct,
            tier_min_lock_pct=tier_min_lock_pct,
            tier_rule_label=tier_rule_label,
            cycle_id=cycle_id,
        )

        logger.info(
            f"Stop {adjustment_type} for {ticker}: "
            f"{old_stop_price} -> {new_stop_price} (current={current_price}, status={status})"
        )

        return {
            "ticker": ticker,
            "adjustment_type": adjustment_type,
            "old_stop_price": old_stop_price,
            "new_stop_price": new_stop_price,
            "current_price": current_price,
            "high_water_mark": high_water_mark,
            "atr": atr_value,
            "trigger_reason": trigger_reason,
            "status": status,
            "tier_gain_trigger_pct": tier_gain_trigger_pct,
            "tier_min_lock_pct": tier_min_lock_pct,
            "tier_rule_label": tier_rule_label,
        }

    def _get_pending_stops(self) -> dict[str, dict[str, Any]]:
        """Get all pending stop orders from T212, keyed by ticker."""
        if self.dry_run:
            return self._get_pending_stops_from_db()
        try:
            pending = self.client.get_pending_orders()
            stops: dict[str, dict[str, Any]] = {}
            for order in pending:
                if order.get("type") == "STOP" or "stopPrice" in order:
                    t = order.get("ticker", "")
                    if t:
                        quantity = order.get("quantity")
                        try:
                            protected_qty = abs(float(quantity)) if quantity is not None else None
                        except (TypeError, ValueError):
                            protected_qty = None
                        stops[t] = order
                        if protected_qty is not None:
                            stops[t]["quantity"] = protected_qty
            return stops
        except Exception as e:
            logger.warning(f"Failed to fetch pending orders from T212: {e}")
            return self._get_pending_stops_from_db()

    def _get_pending_stops_from_db(self) -> dict[str, dict[str, Any]]:
        """Fallback: get pending stop orders from local DB."""
        session = get_session()
        try:
            rows = (
                session.query(Order)
                .filter(
                    Order.order_type == "stop",
                    Order.status.in_(["pending", "dry_run"]),
                )
                .all()
            )
            stops: dict[str, dict[str, Any]] = {}
            for row in rows:
                stops[str(row.ticker)] = {
                    "ticker": row.ticker,
                    "stopPrice": row.stop_price,
                    "id": row.t212_order_id,
                    "quantity": abs(row.quantity),
                }
            return stops
        finally:
            session.close()

    def _get_last_hwm(self, ticker: str) -> float | None:
        """Get the last recorded high-water mark for trailing stop."""
        session = get_session()
        try:
            row = (
                session.query(StopLossAdjustment)
                .filter(
                    StopLossAdjustment.ticker == ticker,
                    StopLossAdjustment.adjustment_type == "trailing",
                    StopLossAdjustment.high_water_mark.isnot(None),
                )
                .order_by(StopLossAdjustment.timestamp.desc())
                .first()
            )
            return float(row.high_water_mark) if row and row.high_water_mark is not None else None
        finally:
            session.close()

    def _record_adjustment(
        self,
        ticker: str,
        adjustment_type: str,
        status: str,
        cycle_id: str | None = None,
        old_stop_price: float | None = None,
        new_stop_price: float | None = None,
        current_price: float | None = None,
        high_water_mark: float | None = None,
        atr_value: float | None = None,
        trigger_reason: str | None = None,
        t212_cancelled_order_id: str | None = None,
        t212_new_order_id: str | None = None,
        tier_gain_trigger_pct: float | None = None,
        tier_min_lock_pct: float | None = None,
        tier_rule_label: str | None = None,
    ) -> None:
        """Persist a StopLossAdjustment record."""
        session = get_session()
        try:
            session.add(StopLossAdjustment(
                timestamp=datetime.now(timezone.utc),
                cycle_id=cycle_id,
                ticker=ticker,
                adjustment_type=adjustment_type,
                old_stop_price=old_stop_price,
                new_stop_price=new_stop_price,
                current_price=current_price,
                high_water_mark=high_water_mark,
                atr_value=atr_value,
                trigger_reason=trigger_reason,
                t212_cancelled_order_id=t212_cancelled_order_id,
                t212_new_order_id=t212_new_order_id,
                status=status,
                tier_gain_trigger_pct=tier_gain_trigger_pct,
                tier_min_lock_pct=tier_min_lock_pct,
                tier_rule_label=tier_rule_label,
            ))
            session.commit()
        except Exception as e:
            logger.error(f"Failed to record stop-loss adjustment: {e}")
            session.rollback()
        finally:
            session.close()

    @staticmethod
    def _extract_atr(stock_data: dict[str, Any]) -> float | None:
        """Extract ATR from stock analysis data."""
        indicators = stock_data.get("indicators", {})
        atr = indicators.get("atr_14") or indicators.get("atr")
        if atr is not None:
            try:
                return float(atr)
            except (TypeError, ValueError):
                return None
        return None

    @staticmethod
    def _extract_unrealized_gain_pct(position: dict[str, Any]) -> float | None:
        return unrealized_pnl_pct(position)

    def _tiered_stop_for_position(
        self,
        position: dict[str, Any],
        current_price: float,
    ) -> tuple[dict[str, float | str] | None, float | None]:
        if not self.settings.profit_lock_tiers_enabled:
            return None, None
        gain_pct = self._extract_unrealized_gain_pct(position)
        if gain_pct is None:
            return None, None
        tier = self.settings.profit_lock_tier_for_gain(gain_pct)
        if not tier:
            return None, None
        min_lock_pct = float(tier["min_lock_pct"])
        stop_price = round(current_price * (1 - min_lock_pct / 100), 2)
        return tier, stop_price
