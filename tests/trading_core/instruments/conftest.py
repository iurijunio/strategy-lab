import pytest

from trading_core.instruments.model import Instrument

VALID = {
    "source_folder": "ALPHA_P",
    "source_symbol": "ALPHA$P",
    "price_scale": 100,
    "tick_size": 0.25,
    "point_value": 2.5,
    "currency": "USD",
    "timezone": "Europe/Lisbon",
    "clock_offset_minutes": 120,
    "brokerage": 0.1,
    "fees": 0.05,
    "slippage_ticks": 1,
    "holdout_months": 3,
}


@pytest.fixture
def valid_data():
    return dict(VALID)


@pytest.fixture
def instrument(valid_data):
    return Instrument(**valid_data)
