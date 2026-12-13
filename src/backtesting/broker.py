"""Paper broker: simulated fills at next-open with slippage, cash and position tracking."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from src.utils.logger import get_logger

logger = get_logger("backtesting.broker")


@dataclass
class Fill:
    """Single fill record. ``price`` and ``value`` are GBP."""
    timestamp: datetime
    ticker: str
    side: str  # BUY, SELL
    quantity: float
    price: float
    value: float
    slippage_bps: float
    cost_basis: float | None = None  # For SELL: cost of quantity sold (for PnL)
    fx_fee_gbp: float = 0.0
    slippage_gbp: float = 0.0


@dataclass
class Position:
    """Position in one ticker."""
    ticker: str
    quantity: float
    cost_basis: float  # total cost of position
    last_price: float


class PaperBroker:
    """Paper broker: GBP cash, next-open fills, half the FX round-trip on each non-GBP fill.

    ``fx_round_trip_pct`` is the full round trip (default 0 so existing callers
    are unchanged). A rules run passes 0.30, and each fill is charged half of that.
    Prices passed to ``process_fills`` are already GBP. The FX fee is on top of
    conversion, not a substitute for it.
    """

    def __init__(
        self,
        initial_cash: float,
        slippage_bps: float = 10.0,
        fx_round_trip_pct: float = 0.0,
    ) -> None:
        self.initial_cash = initial_cash
        self.cash = initial_cash
        self.slippage_bps = slippage_bps
        self.fx_round_trip_pct = fx_round_trip_pct
        self.positions: dict[str, Position] = {}
        self.fills: list[Fill] = []
        self._pending_orders: list[dict[str, Any]] = []
        self.fx_fees_gbp = 0.0
        self.slippage_gbp = 0.0
        self.dividend_gbp = 0.0
        self.dividends: list[dict[str, Any]] = []

    def position(self, ticker: str) -> Position | None:
        return self.positions.get(ticker)

    def relabel(self, old: str, new: str) -> None:
        """Move a position onto the surviving ticker. This is not a fill."""
        self.absorb(old, new)

    def absorb(self, old: str, new: str) -> None:
        """Fold ``old`` into ``new`` without a fill.

        A one-to-one rename creates ``new``. A many-to-one rename adds the
        next predecessor's quantity and cost onto the survivor. Neither case
        writes a fill.
        """
        pos = self.positions.pop(old)
        held = self.positions.get(new)
        if held is None:
            self.positions[new] = Position(
                ticker=new,
                quantity=pos.quantity,
                cost_basis=pos.cost_basis,
                last_price=pos.last_price,
            )
            return
        self.positions[new] = Position(
            ticker=new,
            quantity=held.quantity + pos.quantity,
            cost_basis=held.cost_basis + pos.cost_basis,
            last_price=held.last_price,
        )

    def write_off(self, when: datetime, ticker: str) -> Fill | None:
        """Close a failed position at zero. Cash does not increase."""
        pos = self.positions.get(ticker)
        if pos is None or pos.quantity <= 0:
            return None
        cost_sold = pos.cost_basis
        quantity = pos.quantity
        del self.positions[ticker]
        fill = Fill(
            timestamp=when,
            ticker=ticker,
            side="SELL",
            quantity=quantity,
            price=0.0,
            value=0.0,
            slippage_bps=0.0,
            cost_basis=cost_sold,
            fx_fee_gbp=0.0,
            slippage_gbp=0.0,
        )
        self.fills.append(fill)
        return fill

    def position_value(self, ticker: str, price: float) -> float:
        pos = self.positions.get(ticker)
        if pos is None or pos.quantity <= 0:
            return 0.0
        return pos.quantity * price

    def total_equity(self, prices: dict[str, float]) -> float:
        """Total portfolio value (cash + positions at given prices)."""
        total = self.cash
        for ticker, pos in self.positions.items():
            if pos.quantity > 0 and ticker in prices:
                total += pos.quantity * prices[ticker]
        return total

    def submit_order(self, ticker: str, side: str, quantity: float, fill_date: datetime) -> None:
        """Queue order to be filled at next open (call process_fills with next day's bars)."""
        if quantity <= 0:
            return
        self._pending_orders.append({
            "ticker": ticker,
            "side": side.upper(),
            "quantity": quantity,
            "fill_date": fill_date,
        })

    def credit_dividend(self, date: datetime, ticker: str, amount_gbp: float) -> None:
        """Cash credit on the ex-dividend date. One credit per distribution."""
        if amount_gbp == 0:
            return
        self.cash += amount_gbp
        self.dividend_gbp += amount_gbp
        self.dividends.append({"date": date, "ticker": ticker, "amount_gbp": amount_gbp})

    def execute(
        self,
        date: datetime,
        ticker: str,
        side: str,
        quantity: float,
        raw_gbp: float,
        *,
        charge_fx: bool = False,
    ) -> Fill | None:
        """Fill at a GBP reference price, then slippage, then half the FX fee."""
        if quantity <= 0 or raw_gbp <= 0:
            return None
        slip = raw_gbp * (self.slippage_bps / 10_000)
        if side == "BUY":
            fill_price = raw_gbp + slip
            notional = quantity * fill_price
            fee = self._fx_fee(notional) if charge_fx else 0.0
            cost = notional + fee
            if cost > self.cash + 1e-9:
                return None
            self.cash -= cost
            self._add_costs(fee, quantity * slip)
            if ticker in self.positions:
                pos = self.positions[ticker]
                self.positions[ticker] = Position(
                    ticker=ticker,
                    quantity=pos.quantity + quantity,
                    cost_basis=pos.cost_basis + cost,
                    last_price=fill_price,
                )
            else:
                self.positions[ticker] = Position(
                    ticker=ticker,
                    quantity=quantity,
                    cost_basis=cost,
                    last_price=fill_price,
                )
            fill = Fill(
                timestamp=date,
                ticker=ticker,
                side="BUY",
                quantity=quantity,
                price=fill_price,
                value=notional,
                slippage_bps=self.slippage_bps,
                cost_basis=None,
                fx_fee_gbp=fee,
                slippage_gbp=quantity * slip,
            )
            self.fills.append(fill)
            return fill
        fill_price = raw_gbp - slip
        pos = self.positions.get(ticker)
        if pos is None or pos.quantity <= 0:
            return None
        sell_qty = min(quantity, pos.quantity)
        notional = sell_qty * fill_price
        fee = self._fx_fee(notional) if charge_fx else 0.0
        proceeds = notional - fee
        cost_sold = pos.cost_basis * (sell_qty / pos.quantity) if pos.quantity else 0.0
        self.cash += proceeds
        self._add_costs(fee, sell_qty * slip)
        if pos.quantity - sell_qty <= 1e-12:
            del self.positions[ticker]
        else:
            self.positions[ticker] = Position(
                ticker=ticker,
                quantity=pos.quantity - sell_qty,
                cost_basis=pos.cost_basis * (1 - sell_qty / pos.quantity),
                last_price=fill_price,
            )
        fill = Fill(
            timestamp=date,
            ticker=ticker,
            side="SELL",
            quantity=sell_qty,
            price=fill_price,
            value=notional,
            slippage_bps=self.slippage_bps,
            cost_basis=cost_sold,
            fx_fee_gbp=fee,
            slippage_gbp=sell_qty * slip,
        )
        self.fills.append(fill)
        return fill

    def _fx_fee(self, notional_gbp: float) -> float:
        """Half of ``fx_round_trip_pct`` (a percent) on this fill's GBP notional."""
        return notional_gbp * (self.fx_round_trip_pct / 2.0) / 100.0

    def _add_costs(self, fee: float, slippage: float) -> None:
        self.fx_fees_gbp += fee
        self.slippage_gbp += slippage

    def process_fills(
        self,
        date: datetime,
        open_prices: dict[str, float],
        *,
        charge_fx: dict[str, bool] | None = None,
    ) -> None:
        """Apply slippage to the GBP open and execute pending orders."""
        fx = charge_fx or {}
        for order in self._pending_orders:
            ticker = order["ticker"]
            if ticker not in open_prices:
                continue
            self.execute(
                date,
                ticker,
                order["side"],
                order["quantity"],
                open_prices[ticker],
                charge_fx=bool(fx.get(ticker, False)),
            )
        self._pending_orders.clear()
