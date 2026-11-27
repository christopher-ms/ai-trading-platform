"""Tests for src/main.py::run(): exits keep running when Finnhub/Anthropic are down."""

import unittest
from unittest import mock

from src import main


class TestRunOrdering(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.health = (True, [])
        self.fakes = {
            "is_market_hours": mock.Mock(return_value=True),
            "get_trading_client": mock.Mock(return_value=object()),
            "is_market_open_per_alpaca": mock.Mock(return_value=True),
            "check_open_positions": mock.Mock(side_effect=lambda client: self.calls.append("positions")),
            "get_portfolio_value": mock.Mock(return_value=100_000.0),
            "check_daily_loss_limit": mock.Mock(return_value=None),
            "analyze_stock": mock.Mock(side_effect=lambda ticker: self.calls.append("analyze")),
        }
        for name, fake in self.fakes.items():
            mock.patch.object(main, name, fake).start()
        self.monitoring = mock.patch.object(main, "monitoring").start()
        mock.patch.object(main.dry_run, "is_enabled", return_value=False).start()
        self.addCleanup(mock.patch.stopall)

        self.monitoring.check_alpaca_health.return_value = (True, None)
        self.monitoring.run_health_checks.side_effect = self.health_checks

    def health_checks(self):
        self.calls.append("health")
        return self.health

    def test_exits_run_when_finnhub_and_anthropic_are_down(self):
        self.health = (False, ["Finnhub down", "Anthropic down"])

        main.run()

        self.assertEqual(self.calls, ["positions", "health"])
        self.fakes["analyze_stock"].assert_not_called()

    def test_exits_run_before_the_health_check_on_a_healthy_day(self):
        main.run()

        self.assertEqual(self.calls[:2], ["positions", "health"])
        self.assertIn("analyze", self.calls)

    def test_loss_limit_halt_still_runs_exits(self):
        self.fakes["check_daily_loss_limit"].return_value = mock.Mock(reason="Halted.")

        main.run()

        self.assertEqual(self.calls, ["positions"])

    def test_alpaca_down_skips_everything(self):
        self.monitoring.check_alpaca_health.return_value = (False, "Alpaca down")

        main.run()

        self.assertEqual(self.calls, [])

    def test_exchange_holiday_skips_exits_and_signals(self):
        self.fakes["is_market_open_per_alpaca"].return_value = False

        main.run()

        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
