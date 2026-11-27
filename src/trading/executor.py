import logging
import time
from dataclasses import dataclass

from alpaca.common.exceptions import APIError
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, QueryOrderStatus, TimeInForce
from alpaca.trading.models import Order
from alpaca.trading.requests import GetOrdersRequest, MarketOrderRequest

from src.config import ALPACA_API_KEY, ALPACA_SECRET_KEY, STOP_LOSS_PCT
from src.data.market import get_live_price
from src.trading import backup_stops
from src.trading.risk import (
    TradingSignal,
    calculate_position_size,
    evaluate_signal,
    record_trade_executed,
)
from src.utils import dry_run, monitoring


logger = logging.getLogger(__name__)

ORDER_SIDE_BY_ACTION = {
    "BUY": OrderSide.BUY,
    "SELL": OrderSide.SELL,
}

FILL_POLL_TIMEOUT_SECONDS = 5.0
FILL_POLL_INTERVAL_SECONDS = 0.5


@dataclass
class TradeResult:
    """
    Outcome of attempting to execute a trading signal.

    Attributes:
        status: One of SKIPPED, REJECTED, FILLED, PENDING, ERROR, or
            DRY_RUN (approved and sized, but no order sent - see
            src/utils/dry_run.py).
        symbol: Stock ticker symbol.
        action: The signal action that was attempted.
        reason: Human-readable explanation of the outcome.
        order_id: Alpaca order ID, set once an order is submitted.
        filled_price: Average fill price, set once the order fills.
        filled_qty: Filled share quantity, set once the order fills.
    """

    status: str
    symbol: str
    action: str
    reason: str
    order_id: str | None = None
    filled_price: float | None = None
    filled_qty: float | None = None


def get_trading_client() -> TradingClient:
    """
    Build an Alpaca trading client for the paper trading environment.

    Returns:
        A TradingClient configured with credentials from .env, pinned
        to Alpaca's paper trading endpoint.

    Raises:
        ValueError: If ALPACA_API_KEY or ALPACA_SECRET_KEY is not set.
    """
    if not ALPACA_API_KEY or not ALPACA_SECRET_KEY:
        raise ValueError(
            "ALPACA_API_KEY and ALPACA_SECRET_KEY must be set in .env."
        )

    return TradingClient(ALPACA_API_KEY, ALPACA_SECRET_KEY, paper=True)


def get_portfolio_value(client: TradingClient) -> float:
    """
    Fetch the account's total portfolio value.

    Args:
        client: Alpaca trading client.

    Returns:
        Total portfolio value (cash plus the market value of all
        open positions), in dollars.
    """
    account = client.get_account()
    return float(account.portfolio_value)


def get_open_position_quantities(client: TradingClient) -> dict[str, float]:
    """
    Fetch all currently open positions.

    Args:
        client: Alpaca trading client.

    Returns:
        Mapping of ticker symbol to shares held. An empty dict means
        no open positions.
    """
    positions = client.get_all_positions()
    return {position.symbol: float(position.qty) for position in positions}


def get_pending_buy_symbols(client: TradingClient) -> set[str]:
    """
    Fetch the symbols that have an open (not yet filled) BUY order.

    A BUY that comes back PENDING from the fill poll isn't a position
    yet, so get_all_positions() can't see it. Without this, the next
    cycle could buy the same symbol again or go past
    MAX_OPEN_POSITIONS while the first order is still queued.

    Args:
        client: Alpaca trading client.

    Returns:
        Symbols with at least one open BUY order.
    """
    request = GetOrdersRequest(status=QueryOrderStatus.OPEN, side=OrderSide.BUY)
    return {order.symbol for order in client.get_orders(request)}


def submit_market_order(
    client: TradingClient,
    symbol: str,
    side: OrderSide,
    quantity: float,
) -> Order:
    """
    Submit a market order and wait briefly for it to fill.

    Alpaca's paper simulator usually fills market orders within a
    second during market hours, but the object returned immediately
    after submission is often still in the "accepted" state. This
    polls get_order_by_id for a few seconds so callers can report a
    real fill price instead of a placeholder.

    Args:
        client: Alpaca trading client.
        symbol: Stock ticker symbol.
        side: OrderSide.BUY or OrderSide.SELL.
        quantity: Number of shares to trade.

    Returns:
        The order, in whatever state it reached before the poll
        timed out (filled, rejected, or still pending).

    Raises:
        alpaca.common.exceptions.APIError: If Alpaca rejects the
            order outright (e.g. insufficient buying power).
    """
    request = MarketOrderRequest(
        symbol=symbol,
        qty=quantity,
        side=side,
        time_in_force=TimeInForce.DAY,
    )

    order = client.submit_order(request)

    deadline = time.monotonic() + FILL_POLL_TIMEOUT_SECONDS

    while order.status.value not in ("filled", "rejected", "canceled"):
        if time.monotonic() >= deadline:
            break
        time.sleep(FILL_POLL_INTERVAL_SECONDS)
        order = client.get_order_by_id(order.id)

    return order


def _restore_backup_stop_after_failed_sell(
    client: TradingClient,
    signal: TradingSignal,
) -> None:
    """
    Re-place a position's backup stop after a SELL that didn't go through.

    The SELL path cancels the backup stop before submitting, so a failed
    sell would otherwise leave the position unprotected at the broker until
    the next cycle. Uses the plain -STOP_LOSS_PCT level; if the position's
    trailing stop had moved it to breakeven, the next check_open_positions
    cycle moves it back.
    """
    if signal.action == "SELL":
        backup_stops.protect_position(client, signal.symbol, stop_pct=-STOP_LOSS_PCT)


def execute_signal(signal: TradingSignal) -> TradeResult:
    """
    Run a trading signal through risk management and, if approved,
    execute it as a paper trade on Alpaca.

    This is the single entry point the AI analysis layer should call.
    Every outcome — skipped, rejected, filled, or errored — is logged
    with the signal's reasoning and returned as a TradeResult rather
    than raised, so a caller looping over multiple signals never has
    a single bad signal or API hiccup kill the run.

    Args:
        signal: The trading signal to execute.

    Returns:
        A TradeResult describing what happened.
    """
    if signal.action == "HOLD":
        result = TradeResult(
            status="SKIPPED",
            symbol=signal.symbol,
            action=signal.action,
            reason="Signal action is HOLD; no trade to execute.",
        )
        logger.info("%s | %s | %s", result.symbol, result.status, result.reason)
        monitoring.record_trade_result(result, source="signal")
        return result

    try:
        client = get_trading_client()
        portfolio_value = get_portfolio_value(client)
        open_positions = get_open_position_quantities(client)
        pending_buys = get_pending_buy_symbols(client)
    except Exception as error:
        result = TradeResult(
            status="ERROR",
            symbol=signal.symbol,
            action=signal.action,
            reason=f"Failed to reach Alpaca to check account state: {error}",
        )
        logger.error("%s | %s | %s", result.symbol, result.status, result.reason)
        monitoring.record_trade_result(result, source="signal")
        return result

    current_qty = open_positions.get(signal.symbol, 0.0)
    # A queued BUY counts as held for the position cap and the
    # no-adding rule; current_qty stays shares actually held, since
    # that's what a SELL can sell.
    held_or_pending = set(open_positions) | pending_buys
    already_holds_symbol = signal.symbol in held_or_pending

    decision = evaluate_signal(
        signal,
        portfolio_value=portfolio_value,
        open_position_count=len(held_or_pending),
        already_holds_symbol=already_holds_symbol,
    )

    if not decision.approved:
        result = TradeResult(
            status="REJECTED",
            symbol=signal.symbol,
            action=signal.action,
            reason=decision.reason,
        )
        logger.info("%s | %s | %s", result.symbol, result.status, result.reason)
        monitoring.record_trade_result(result, source="signal")
        return result

    try:
        price = get_live_price(signal.symbol)
    except Exception as error:
        result = TradeResult(
            status="ERROR",
            symbol=signal.symbol,
            action=signal.action,
            reason=f"Failed to fetch latest price: {error}",
        )
        logger.error("%s | %s | %s", result.symbol, result.status, result.reason)
        monitoring.record_trade_result(result, source="signal")
        return result

    quantity = calculate_position_size(
        signal,
        price=price,
        portfolio_value=portfolio_value,
        current_qty=current_qty,
    )

    if quantity <= 0:
        reason = (
            "Position sizing produced zero shares "
            f"(price=${price:.2f}, current_qty={current_qty})."
        )
        result = TradeResult(
            status="REJECTED",
            symbol=signal.symbol,
            action=signal.action,
            reason=reason,
        )
        logger.info("%s | %s | %s", result.symbol, result.status, result.reason)
        monitoring.record_trade_result(result, source="signal")
        return result

    if dry_run.is_enabled():
        result = TradeResult(
            status="DRY_RUN",
            symbol=signal.symbol,
            action=signal.action,
            reason=(
                f"Dry run: would {signal.action} {quantity:g} @ ~${price:.2f} "
                f"(no order sent). {signal.reasoning}"
            ),
        )
        logger.info("%s | %s | %s", result.symbol, result.status, result.reason)
        monitoring.record_trade_result(result, source="signal")
        return result

    # A SELL closes the whole position, and the position's backup stop
    # (backup_stops.py) holds those shares at Alpaca - it has to go first or
    # the sell is rejected for insufficient quantity.
    if signal.action == "SELL":
        backup_stops.cancel_backup_stops(client, signal.symbol)

    try:
        order = submit_market_order(
            client,
            symbol=signal.symbol,
            side=ORDER_SIDE_BY_ACTION[signal.action],
            quantity=quantity,
        )
    except APIError as error:
        result = TradeResult(
            status="ERROR",
            symbol=signal.symbol,
            action=signal.action,
            reason=f"Alpaca rejected the order request: {error}",
        )
        logger.error("%s | %s | %s", result.symbol, result.status, result.reason)
        _restore_backup_stop_after_failed_sell(client, signal)
        monitoring.record_trade_result(result, source="signal")
        monitoring.record_alpaca_order_outcome(success=False, reason=result.reason)
        return result
    except Exception as error:
        result = TradeResult(
            status="ERROR",
            symbol=signal.symbol,
            action=signal.action,
            reason=f"Unexpected error submitting order: {error}",
        )
        logger.error("%s | %s | %s", result.symbol, result.status, result.reason)
        _restore_backup_stop_after_failed_sell(client, signal)
        monitoring.record_trade_result(result, source="signal")
        monitoring.record_alpaca_order_outcome(success=False, reason=result.reason)
        return result

    if order.status.value == "rejected":
        result = TradeResult(
            status="REJECTED",
            symbol=signal.symbol,
            action=signal.action,
            reason="Order was rejected by Alpaca after submission.",
            order_id=str(order.id),
        )
        logger.warning("%s | %s | %s", result.symbol, result.status, result.reason)
        _restore_backup_stop_after_failed_sell(client, signal)
        monitoring.record_trade_result(result, source="signal")
        monitoring.record_alpaca_order_outcome(success=False, reason=result.reason)
        return result

    if order.status.value != "filled":
        # Still live at the exchange and will most likely fill, so it consumes
        # a MAX_DAILY_TRADES slot just like a confirmed fill - nothing ever
        # observes the later fill to count it retroactively. A canceled order
        # never reached the market, so it doesn't count.
        if order.status.value != "canceled":
            record_trade_executed()

        result = TradeResult(
            status="PENDING",
            symbol=signal.symbol,
            action=signal.action,
            reason=(
                f"Order submitted but not yet filled after "
                f"{FILL_POLL_TIMEOUT_SECONDS:.0f}s (status={order.status.value})."
            ),
            order_id=str(order.id),
        )
        logger.info("%s | %s | %s", result.symbol, result.status, result.reason)
        monitoring.record_trade_result(result, source="signal")
        return result

    record_trade_executed()

    # Put a broker-side stop under the new (or enlarged) position right away
    # rather than waiting up to a full cycle for check_open_positions to do
    # it. A BUY that's still PENDING here gets its stop from that next-cycle
    # reconcile instead, once it has filled.
    if signal.action == "BUY":
        backup_stops.protect_position(client, signal.symbol, stop_pct=-STOP_LOSS_PCT)

    result = TradeResult(
        status="FILLED",
        symbol=signal.symbol,
        action=signal.action,
        reason=signal.reasoning,
        order_id=str(order.id),
        filled_price=float(order.filled_avg_price),
        filled_qty=float(order.filled_qty),
    )
    logger.info(
        "%s | %s | qty=%.4f @ $%.2f | order_id=%s | %s",
        result.symbol,
        result.status,
        result.filled_qty,
        result.filled_price,
        result.order_id,
        signal.reasoning,
    )
    monitoring.record_trade_result(result, source="signal")
    monitoring.record_alpaca_order_outcome(success=True)
    return result
