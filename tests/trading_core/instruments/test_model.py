import pytest
from pydantic import ValidationError

from trading_core.instruments.model import Instrument

FIELDS = (
    "source_folder",
    "source_symbol",
    "price_scale",
    "tick_size",
    "point_value",
    "currency",
    "timezone",
    "clock_offset_minutes",
    "brokerage",
    "fees",
    "slippage_ticks",
    "holdout_months",
)

NUMBER_FIELDS = (
    "price_scale",
    "tick_size",
    "point_value",
    "clock_offset_minutes",
    "brokerage",
    "fees",
    "slippage_ticks",
    "holdout_months",
)

MONEY_FIELDS = ("tick_size", "point_value", "brokerage", "fees")


def test_valid_instrument(valid_data, instrument):
    assert instrument.model_dump() == valid_data
    assert instrument.tick_in_stored_units == 25
    assert type(instrument.tick_in_stored_units) is int


def test_integer_tick_allowed(valid_data):
    valid_data.update(price_scale=1, tick_size=5)
    instrument = Instrument(**valid_data)
    assert instrument.tick_in_stored_units == 5


def test_tick_uses_decimal(valid_data):
    valid_data.update(price_scale=100, tick_size=0.29)
    instrument = Instrument(**valid_data)
    assert instrument.tick_in_stored_units == 29


def test_small_tick_fits_scale(valid_data):
    valid_data.update(price_scale=100, tick_size=0.01)
    instrument = Instrument(**valid_data)
    assert instrument.tick_in_stored_units == 1


@pytest.mark.parametrize("field", FIELDS)
def test_missing_field_rejected(valid_data, field):
    valid_data.pop(field)
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    assert exc.value.errors()[0]["loc"] == (field,)


def test_extra_field_rejected(valid_data):
    valid_data["unexpected"] = 1
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    assert exc.value.errors()[0]["type"] == "extra_forbidden"


def test_frozen(instrument):
    with pytest.raises(ValidationError):
        instrument.price_scale = 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("price_scale", "100"),
        ("price_scale", 1.5),
        ("clock_offset_minutes", "120"),
        ("clock_offset_minutes", 120.5),
        ("holdout_months", "3"),
        ("holdout_months", 3.5),
        ("slippage_ticks", "1"),
        ("slippage_ticks", 1.5),
        ("tick_size", "0.25"),
        ("point_value", "2.5"),
        ("brokerage", "0.1"),
        ("fees", "0.05"),
        ("source_folder", 123),
        ("source_symbol", 123),
        ("currency", 840),
        ("timezone", 123),
    ],
)
def test_strict_types_rejected(valid_data, field, value):
    valid_data[field] = value
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    assert exc.value.errors()[0]["loc"] == (field,)


@pytest.mark.parametrize("field", NUMBER_FIELDS)
@pytest.mark.parametrize("value", [True, False])
def test_booleans_rejected_as_numbers(valid_data, field, value):
    valid_data[field] = value
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    assert exc.value.errors()[0]["loc"] == (field,)


@pytest.mark.parametrize("field", MONEY_FIELDS)
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_rejected(valid_data, field, value):
    valid_data[field] = value
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    assert exc.value.errors()[0]["loc"] == (field,)


@pytest.mark.parametrize(
    "field,value",
    [
        ("price_scale", 0),
        ("price_scale", -1),
        ("tick_size", 0),
        ("tick_size", -0.25),
        ("point_value", 0),
        ("point_value", -1.0),
        ("brokerage", -0.01),
        ("fees", -0.01),
        ("slippage_ticks", -1),
        ("holdout_months", 0),
        ("holdout_months", -1),
        ("clock_offset_minutes", 1440),
        ("clock_offset_minutes", -1440),
    ],
)
def test_out_of_range_rejected(valid_data, field, value):
    valid_data[field] = value
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    assert exc.value.errors()[0]["loc"] == (field,)


def test_zero_costs_allowed(valid_data):
    valid_data.update(brokerage=0, fees=0.0, slippage_ticks=0)
    instrument = Instrument(**valid_data)
    assert instrument.brokerage == 0
    assert instrument.fees == 0.0
    assert instrument.slippage_ticks == 0


@pytest.mark.parametrize("value", [0, 1439, -1439])
def test_clock_offset_bounds_allowed(valid_data, value):
    valid_data["clock_offset_minutes"] = value
    assert Instrument(**valid_data).clock_offset_minutes == value


@pytest.mark.parametrize(
    "tick_size,price_scale",
    [(0.255, 100), (0.1, 3), (0.001, 10), (0.5, 1)],
)
def test_tick_must_fit_scale(valid_data, tick_size, price_scale):
    valid_data["tick_size"] = tick_size
    valid_data["price_scale"] = price_scale
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    errors = exc.value.errors()
    assert any(error["loc"] == ("tick_size",) for error in errors)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        ".",
        "..",
        "a/b",
        "a\\b",
        "C:folder",
        "C:\\folder",
        "C:/folder",
        "/absolute",
        "sub/",
    ],
)
def test_invalid_source_folder_rejected(valid_data, value):
    valid_data["source_folder"] = value
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    assert exc.value.errors()[0]["loc"] == ("source_folder",)


@pytest.mark.parametrize("value", ["", "   ", "\t\n"])
def test_invalid_source_symbol_rejected(valid_data, value):
    valid_data["source_symbol"] = value
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    assert exc.value.errors()[0]["loc"] == ("source_symbol",)


@pytest.mark.parametrize("value", ["usd", "US", "USDT", "US1", "U$D", ""])
def test_invalid_currency_rejected(valid_data, value):
    valid_data["currency"] = value
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    assert exc.value.errors()[0]["loc"] == ("currency",)


@pytest.mark.parametrize(
    "value", ["", "Mars/Olympus", "Europe", "Europe/Nowhere", "../etc/passwd"]
)
def test_invalid_timezone_rejected(valid_data, value):
    valid_data["timezone"] = value
    with pytest.raises(ValidationError) as exc:
        Instrument(**valid_data)
    assert exc.value.errors()[0]["loc"] == ("timezone",)


def test_model_has_exact_fields():
    assert set(Instrument.model_fields) == set(FIELDS)
    for field in Instrument.model_fields.values():
        assert field.description
        assert field.examples
