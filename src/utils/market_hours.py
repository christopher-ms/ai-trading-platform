import logging
from datetime import date, datetime, time
from zoneinfo import ZoneInfo


logger = logging.getLogger(__name__)

EASTERN_TIMEZONE = ZoneInfo("America/New_York")

MARKET_OPEN = time(9, 30)
MARKET_CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)

# NYSE full-day closures. This is only the local fallback: Alpaca's clock
# (is_market_open_per_alpaca) is the authoritative calendar. The table
# exists so that, if Alpaca's clock call fails on a holiday, the bot
# doesn't treat the day as open and queue a DAY market order for the
# next session. Extend it each year from nyse.com/markets/hours-calendars.
NYSE_HOLIDAYS = frozenset({
    # 2026
    date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3),
    date(2026, 5, 25), date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7),
    date(2026, 11, 26), date(2026, 12, 25),
    # 2027
    date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26),
    date(2027, 5, 31), date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6),
    date(2027, 11, 25), date(2027, 12, 24),
})

# NYSE 1:00 PM early closes.
NYSE_EARLY_CLOSES = frozenset({
    date(2026, 11, 27), date(2026, 12, 24),
    date(2027, 11, 26),
})

CALENDAR_YEARS = frozenset(day.year for day in NYSE_HOLIDAYS)

_warned_missing_years: set[int] = set()


def is_market_hours(now: datetime | None = None) -> bool:
    """
    Check whether a time falls within regular U.S. market hours.

    Knows weekdays, clock time, and the NYSE holidays and early closes
    in NYSE_HOLIDAYS / NYSE_EARLY_CLOSES. It's the cheap pre-filter and
    the fallback when Alpaca's clock can't be read; Alpaca's clock is
    still the real gate.

    Args:
        now: The time to check (any timezone). Defaults to the current
            time; tests pass a fixed one.

    Returns:
        True when the time is a weekday trading session between 9:30 AM
        and 4:00 PM Eastern (1:00 PM on early-close days); otherwise
        False.
    """
    now = (now or datetime.now(EASTERN_TIMEZONE)).astimezone(EASTERN_TIMEZONE)
    today = now.date()

    if now.weekday() >= 5 or today in NYSE_HOLIDAYS:
        return False

    if today.year not in CALENDAR_YEARS and today.year not in _warned_missing_years:
        _warned_missing_years.add(today.year)
        logger.warning(
            "market_hours.py has no NYSE holiday table for %d; the local "
            "check can't see holidays or early closes this year.",
            today.year,
        )

    close = EARLY_CLOSE if today in NYSE_EARLY_CLOSES else MARKET_CLOSE
    return MARKET_OPEN <= now.time() <= close


def is_market_open_per_alpaca(client) -> bool:
    """
    Confirm against Alpaca's market clock that the market is really open.

    is_market_hours() only knows the holidays hardcoded in this module.
    Alpaca's clock is the authoritative exchange calendar, so this is
    the check that gates real orders; is_market_hours() is the cheap
    pre-filter that avoids making this call overnight and at weekends.

    Args:
        client: An Alpaca TradingClient.

    Returns:
        True if Alpaca reports the market open. If the clock call itself
        fails, falls back to is_market_hours() rather than returning
        False, so a transient Alpaca error doesn't suspend stop-loss
        protection on open positions.
    """
    try:
        return bool(client.get_clock().is_open)
    except Exception as error:
        logger.warning(
            "Unable to read Alpaca's market clock (%s); falling back to the "
            "local check (weekdays, clock time and the hardcoded NYSE holiday "
            "table).",
            error,
        )
        return is_market_hours()
