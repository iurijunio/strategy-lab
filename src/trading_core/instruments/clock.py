from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from trading_core.instruments.model import Instrument


def local_day(moment: datetime, instrument: Instrument) -> date:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("moment must be timezone-aware")
    localized = moment.astimezone(ZoneInfo(instrument.timezone))
    shifted = localized.replace(tzinfo=None) + timedelta(
        minutes=instrument.clock_offset_minutes
    )
    return shifted.date()
