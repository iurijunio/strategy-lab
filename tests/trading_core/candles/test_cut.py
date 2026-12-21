from datetime import date, datetime

import pytest

from trading_core.candles.cut import before, holdout_cut


@pytest.mark.parametrize(
    "last_day,months,expected",
    [
        (date(2026, 12, 18), 6, datetime(2026, 6, 18)),
        (date(2026, 8, 31), 6, datetime(2026, 2, 28)),
        (date(2024, 8, 31), 6, datetime(2024, 2, 29)),
        (date(2026, 1, 15), 2, datetime(2025, 11, 15)),
        (date(2024, 6, 10), 18, datetime(2022, 12, 10)),
        (date(2026, 3, 31), 1, datetime(2026, 2, 28)),
        (date(2026, 12, 18), 12, datetime(2025, 12, 18)),
        (date(2026, 5, 31), 1, datetime(2026, 4, 30)),
    ],
)
def test_holdout_cut(last_day, months, expected):
    cut = holdout_cut(last_day, months)
    assert cut == expected
    assert (cut.hour, cut.minute, cut.second, cut.microsecond) == (0, 0, 0, 0)


def test_holdout_cut_rejects_non_positive_months():
    with pytest.raises(ValueError):
        holdout_cut(date(2026, 12, 18), 0)
    with pytest.raises(ValueError):
        holdout_cut(date(2026, 12, 18), -1)


def test_before_keeps_only_strictly_earlier(make_candles):
    candles = make_candles(
        [
            "2026-06-17T23:59:00",
            "2026-06-18T00:00:00",
            "2026-06-18T00:01:00",
        ],
        [100, 200, 300],
        [110, 210, 310],
        [90, 190, 290],
        [105, 205, 305],
        [1, 2, 3],
    )
    cut = holdout_cut(date(2026, 12, 18), 6)
    result = before(candles, cut)
    assert len(result) == 1
    assert result.volume.tolist() == [1]
    assert len(candles) == 3


def test_before_returns_empty_when_nothing_earlier(make_candles):
    candles = make_candles(
        ["2026-06-18T00:00:00"],
        [100],
        [110],
        [90],
        [105],
        [1],
    )
    result = before(candles, datetime(2026, 6, 18))
    assert len(result) == 0
