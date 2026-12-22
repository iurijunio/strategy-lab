import pytest

from trading_core.contracts.errors import ContractError
from trading_core.engine.levels import points_level
from trading_core.engine.rules import check_instrument
from trading_core.engine.run import execute
from trading_core.instruments.model import Instrument

QUARTER_TICK = Instrument(
    source_folder="PROBE",
    source_symbol="PROBE",
    price_scale=100,
    tick_size=0.25,
    point_value=5.0,
    currency="USD",
    timezone="UTC",
    clock_offset_minutes=0,
    brokerage=0.0,
    fees=0.0,
    slippage_ticks=0,
    holdout_months=1,
)


@pytest.mark.parametrize(
    "points,scale,expected",
    [(1.25, 100, 125), (1.1, 100, 110), (0.29, 100, 29), (5, 1, 5)],
)
def test_points_level_is_exact(points, scale, expected):
    assert points_level(points, scale) == expected


def test_points_level_between_stored_units_is_refused():
    with pytest.raises(ContractError) as exc:
        points_level(1.255, 100)
    assert (exc.value.reason, exc.value.field) == ("stop_not_on_tick", "stop_points")


def test_rules_accept_fractional_stop_and_normalize_whole_numbers(make_rules):
    assert make_rules(stop_points=1.25).stop_points == 1.25
    whole = make_rules(stop_points=5.0).stop_points
    assert whole == 5
    assert type(whole) is int


@pytest.mark.parametrize("points", [1.1, 1.255])
def test_fractional_stop_off_tick_is_refused(points, make_rules):
    with pytest.raises(ContractError) as exc:
        check_instrument(make_rules(stop_points=points), QUARTER_TICK)
    assert (exc.value.reason, exc.value.field) == ("stop_not_on_tick", "stop_points")


def test_fractional_stop_is_hit_only_at_its_level(bars_at, make_rules, make_signals):
    bars = bars_at(
        [600, 601, 602],
        [
            (10000, 10000, 10000, 10000),
            (10000, 10000, 9900, 9950),
            (9950, 9950, 9875, 9900),
        ],
    )
    trades = execute(
        make_signals(3, entry_long=[0]),
        bars,
        make_rules(stop_points=1.25, slippage_ticks=0),
        QUARTER_TICK,
    )
    assert trades.stop_price.tolist() == [9875]
    assert trades.exit_price.tolist() == [9875]
    assert trades.exit_ts.tolist() == bars["ts"][2:].tolist()
