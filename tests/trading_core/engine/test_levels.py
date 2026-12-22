import numpy as np

from trading_core.engine.levels import percent_level, points_level, target_level
from trading_core.instruments.model import Instrument


def cents_instrument():
    return Instrument(
        source_folder="ALPHA_P",
        source_symbol="ALPHA$P",
        price_scale=100,
        tick_size=0.25,
        point_value=5.0,
        currency="USD",
        timezone="UTC",
        clock_offset_minutes=360,
        brokerage=0.0,
        fees=0.0,
        slippage_ticks=1,
        holdout_months=6,
    )


def test_points_convert_to_stored_units_with_integer_arithmetic():
    instrument = cents_instrument()
    assert instrument.tick_in_stored_units == 25
    assert instrument.clock_offset_minutes == 360
    assert points_level(0, instrument.price_scale) == 0
    assert points_level(2, instrument.price_scale) == 200
    assert points_level(7, instrument.price_scale) == 700
    assert points_level(3, 1) == 3
    assert type(points_level(2, 100)) is int


def test_percent_rounds_to_integer_then_up_to_next_tick():
    opens = np.array([4900, 5000, 5100, 2400, 2600], dtype=np.int64)
    result = percent_level(opens, 1.0, 25)
    assert result.tolist() == [50, 50, 75, 25, 50]
    assert result.dtype == np.int64


def test_percent_zero_returns_zero_levels():
    opens = np.array([4900, 5100], dtype=np.int64)
    result = percent_level(opens, 0.0, 25)
    assert result.tolist() == [0, 0]
    assert result.dtype == np.int64


def test_percent_rint_half_to_even():
    opens = np.array([50, 2550, 5050], dtype=np.int64)
    result = percent_level(opens, 1.0, 25)
    assert result.tolist() == [0, 50, 50]


def test_target_multiplies_stop_and_rounds_to_tick():
    stops = np.array([0, 100, 200, 50], dtype=np.int64)
    result = target_level(stops, 2.0, 25)
    assert result.tolist() == [0, 200, 400, 100]
    assert result.dtype == np.int64


def test_target_rounds_fractional_multiple_to_nearest_tick():
    stops = np.array([200], dtype=np.int64)
    result = target_level(stops, 2.3, 5)
    assert result.tolist() == [460]


def test_target_rint_half_to_even():
    stops = np.array([5, 25, 35], dtype=np.int64)
    result = target_level(stops, 0.5, 5)
    assert result.tolist() == [0, 10, 20]


def test_cents_instrument_uses_stored_units():
    instrument = cents_instrument()
    tick = instrument.tick_in_stored_units
    stop = np.array([points_level(1, instrument.price_scale)], dtype=np.int64)
    target = target_level(stop, 1.5, tick)
    assert target.tolist() == [150]
    opens = np.array([10000], dtype=np.int64)
    result = percent_level(opens, 0.5, tick)
    assert result.tolist() == [50]


def test_empty_inputs_return_empty_int64_arrays():
    opens = np.array([], dtype=np.int64)
    assert percent_level(opens, 0.5, 25).dtype == np.int64
    assert percent_level(opens, 0.5, 25).shape == (0,)
    stops = np.array([], dtype=np.int64)
    assert target_level(stops, 2.0, 25).dtype == np.int64
    assert target_level(stops, 2.0, 25).shape == (0,)
