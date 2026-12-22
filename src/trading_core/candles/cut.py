import calendar
from datetime import date, datetime

from trading_core.candles._arrays import to_micros
from trading_core.candles.model import Candles


def holdout_cut(last_day: date, months: int) -> datetime:
    if months < 1:
        raise ValueError("months must be positive")
    index = last_day.year * 12 + (last_day.month - 1) - months
    year, month_index = divmod(index, 12)
    month = month_index + 1
    day = min(last_day.day, calendar.monthrange(year, month)[1])
    return datetime(year, month, day)


def before(candles: Candles, cut: date | datetime) -> Candles:
    return candles.select(candles.ts < to_micros(cut))
