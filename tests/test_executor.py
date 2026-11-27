"""Tests for src/trading/executor.py: a queued BUY counts as held."""

import unittest
from types import SimpleNamespace
from unittest import mock

from alpaca.trading.enums import OrderSide, QueryOrderStatus

from src import config
from src.trading import executor, risk
from src.trading.risk import TradingSignal


def buy(symbol="AAPL", confidence=0.95):
    return TradingSignal(action="BUY", symbol=symbol, confidence=confidence, reasoning="test", risk_level="MEDIUM")


class FakeClient:
    def __init__(self, positions=(), open_buy_symbols=()):
        self.positions = [SimpleNamespace(symbol=s, qty="10") for s in positions]
        self.open_buys = [SimpleNamespace(symbol=s) for s in open_buy_symbols]
        self.order_requests = []
        self.submitted = []

    def get_account(self):
        return SimpleNamespace(portfolio_value="100000")

    def get_all_positions(self):
        return self.positions

    def get_orders(self, request):
        self.order_requests.append(request)
        return self.open_buys

    def submit_order(self, request):
        self.submitted.append(request)
        raise AssertionError("no order should be submitted in these tests")


class ExecutorTestCase(unittest.TestCase):
    def setUp(self):
        risk._daily_state = risk._DailyState()
        for target, name in ((risk, "is_market_hours"), (executor.monitoring, "record_trade_result")):
            patcher = mock.patch.object(target, name, return_value=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_signal(self, client, signal):
        with mock.patch.object(executor, "get_trading_client", return_value=client):
            return executor.execute_signal(signal)


class TestPendingBuys(ExecutorTestCase):
    def test_lookup_asks_alpaca_for_open_buy_orders(self):
        client = FakeClient(open_buy_symbols=["AAPL"])

        self.assertEqual(executor.get_pending_buy_symbols(client), {"AAPL"})
        (request,) = client.order_requests
        self.assertEqual(request.status, QueryOrderStatus.OPEN)
        self.assertEqual(request.side, OrderSide.BUY)

    def test_buy_rejected_while_same_symbol_buy_is_queued(self):
        client = FakeClient(open_buy_symbols=["AAPL"])

        result = self.run_signal(client, buy("AAPL"))

        self.assertEqual(result.status, "REJECTED")
        self.assertIn("Already holding AAPL", result.reason)
        self.assertEqual(client.submitted, [])

    def test_queued_buys_count_toward_position_limit(self):
        held = [f"H{i}" for i in range(config.MAX_OPEN_POSITIONS - 1)]
        client = FakeClient(positions=held, open_buy_symbols=["QUEUED"])

        result = self.run_signal(client, buy("NEW"))

        self.assertEqual(result.status, "REJECTED")
        self.assertIn("maximum", result.reason)

    def test_symbol_both_held_and_queued_counts_once(self):
        held = [f"H{i}" for i in range(config.MAX_OPEN_POSITIONS - 1)]
        client = FakeClient(positions=held, open_buy_symbols=[held[0]])

        with mock.patch.object(executor, "get_live_price", return_value=100.0), \
             mock.patch.object(executor.dry_run, "is_enabled", return_value=True):
            result = self.run_signal(client, buy("NEW"))

        self.assertEqual(result.status, "DRY_RUN")

    def test_order_lookup_failure_is_an_error_not_a_trade(self):
        client = FakeClient()
        client.get_orders = mock.Mock(side_effect=ConnectionError("down"))

        result = self.run_signal(client, buy("AAPL"))

        self.assertEqual(result.status, "ERROR")
        self.assertEqual(client.submitted, [])


if __name__ == "__main__":
    unittest.main()
