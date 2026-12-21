from datetime import date, datetime, timedelta, timezone

import pytest

from trading_core.instruments.clock import local_day
from trading_core.instruments.model import Instrument

UTC = timezone.utc


def test_rejects_naive_datetime(instrument):
    with pytest.raises(ValueError):
        local_day(datetime(2026, 1, 15, 12, 0), instrument)


def test_converts_from_any_aware_timezone(instrument):
    moment = datetime(2026, 1, 15, 20, 30, tzinfo=timezone(timedelta(hours=-3)))
    assert local_day(moment, instrument) == date(2026, 1, 16)


def test_midnight_boundary(instrument):
    before = datetime(2026, 1, 15, 21, 59, tzinfo=UTC)
    at = datetime(2026, 1, 15, 22, 0, tzinfo=UTC)
    assert local_day(before, instrument) == date(2026, 1, 15)
    assert local_day(at, instrument) == date(2026, 1, 16)


def test_negative_offset_crosses_to_previous_day(valid_data):
    valid_data["clock_offset_minutes"] = -120
    instrument = Instrument(**valid_data)
    moment = datetime(2026, 1, 15, 0, 30, tzinfo=UTC)
    assert local_day(moment, instrument) == date(2026, 1, 14)


def test_dst_start(instrument):
    before = datetime(2026, 3, 28, 21, 30, tzinfo=UTC)
    after = datetime(2026, 3, 29, 21, 30, tzinfo=UTC)
    assert local_day(before, instrument) == date(2026, 3, 28)
    assert local_day(after, instrument) == date(2026, 3, 30)


def test_dst_end(instrument):
    before = datetime(2026, 10, 24, 21, 30, tzinfo=UTC)
    after = datetime(2026, 10, 25, 21, 30, tzinfo=UTC)
    assert local_day(before, instrument) == date(2026, 10, 25)
    assert local_day(after, instrument) == date(2026, 10, 25)


def test_same_moment_same_result(instrument):
    moment = datetime(2026, 1, 15, 23, 30, tzinfo=UTC)
    assert local_day(moment, instrument) == local_day(moment, instrument)
