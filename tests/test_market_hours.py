"""Tests for src/utils/market_hours.py: the holiday/early-close table and the Alpaca gate."""

import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

from src.utils import market_hours
from src.utils.market_hours import EASTERN_TIMEZONE, is_market_hours, is_market_open_per_alpaca


def eastern(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=EASTERN_TIMEZONE)


class TestIsMarketHours(unittest.TestCase):
    def test_normal_weekday_session(self):
        self.assertTrue(is_market_hours(eastern(2026, 11, 25, 10)))
        self.assertTrue(is_market_hours(eastern(2026, 11, 25, 15, 59)))

    def test_outside_session_on_normal_weekday(self):
        self.assertFalse(is_market_hours(eastern(2026, 11, 25, 9, 29)))
        self.assertFalse(is_market_hours(eastern(2026, 11, 25, 16, 1)))

    def test_weekend_closed(self):
        self.assertFalse(is_market_hours(eastern(2026, 11, 28, 11)))

    def test_thanksgiving_2026_closed(self):
        self.assertFalse(is_market_hours(eastern(2026, 11, 26, 11)))

    def test_day_after_thanksgiving_closes_at_1pm(self):
        self.assertTrue(is_market_hours(eastern(2026, 11, 27, 10)))
        self.assertTrue(is_market_hours(eastern(2026, 11, 27, 13, 0)))
        self.assertFalse(is_market_hours(eastern(2026, 11, 27, 13, 1)))
        self.assertFalse(is_market_hours(eastern(2026, 11, 27, 15)))

    def test_christmas_eve_2026_closes_at_1pm(self):
        self.assertTrue(is_market_hours(eastern(2026, 12, 24, 10)))
        self.assertFalse(is_market_hours(eastern(2026, 12, 24, 14)))

    def test_christmas_2026_closed(self):
        self.assertFalse(is_market_hours(eastern(2026, 12, 25, 11)))

    def test_new_years_day_2027_closed(self):
        self.assertFalse(is_market_hours(eastern(2027, 1, 1, 11)))

    def test_non_eastern_input_is_converted(self):
        # 15:00 UTC on Nov 25 is 10:00 Eastern.
        self.assertTrue(is_market_hours(datetime(2026, 11, 25, 15, 0, tzinfo=ZoneInfo("UTC"))))

    def test_every_year_in_the_table_has_ten_holidays(self):
        for year in market_hours.CALENDAR_YEARS:
            count = sum(1 for day in market_hours.NYSE_HOLIDAYS if day.year == year)
            self.assertEqual(count, 10, year)

    def test_no_holiday_or_early_close_falls_on_a_weekend(self):
        for day in market_hours.NYSE_HOLIDAYS | market_hours.NYSE_EARLY_CLOSES:
            self.assertLess(day.weekday(), 5, day)


def broken_clock():
    raise ConnectionError("Alpaca down")


class TestIsMarketOpenPerAlpaca(unittest.TestCase):
    def client_with_clock(self, is_open):
        return SimpleNamespace(get_clock=lambda: SimpleNamespace(is_open=is_open))

    def at(self, moment):
        patcher = mock.patch.object(market_hours, "datetime", wraps=datetime)
        fake_datetime = patcher.start()
        self.addCleanup(patcher.stop)
        fake_datetime.now.return_value = moment

    def test_alpaca_closed_wins_over_local_hours(self):
        self.at(eastern(2026, 11, 25, 11))
        self.assertFalse(is_market_open_per_alpaca(self.client_with_clock(False)))

    def test_alpaca_open(self):
        self.assertTrue(is_market_open_per_alpaca(self.client_with_clock(True)))

    def test_clock_failure_on_a_holiday_falls_back_to_closed(self):
        self.at(eastern(2026, 11, 26, 11))
        self.assertFalse(is_market_open_per_alpaca(SimpleNamespace(get_clock=broken_clock)))

    def test_clock_failure_on_a_trading_day_falls_back_to_open(self):
        # A transient clock error must not suspend stop-loss protection.
        self.at(eastern(2026, 11, 25, 11))
        self.assertTrue(is_market_open_per_alpaca(SimpleNamespace(get_clock=broken_clock)))


if __name__ == "__main__":
    unittest.main()
