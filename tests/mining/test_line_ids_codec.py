import pytest

from strategy_lab.mining.files.line_ids import format_line_id, parse_line_id


def test_format_and_parse_line_id_roundtrip():
    assert format_line_id(10, 532) == "10-532"
    assert format_line_id(1, 0) == "1-0"
    assert parse_line_id("10-532") == (10, 532)
    assert parse_line_id("1-0") == (1, 0)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "10",
        "10-",
        "-532",
        "0-1",
        "01-1",
        "1-01",
        "1-00",
        "+1-2",
        "1-+2",
        "-1-2",
        "1--2",
        " 1-2",
        "1-2 ",
        "1 - 2",
        "1-2-3",
        "1-2\n",
        "١-٢",
        "1-٢",
        "1.2-3",
    ],
)
def test_parse_line_id_refuses_non_canonical_ascii(text):
    assert parse_line_id(text) is None


@pytest.mark.parametrize("value", [None, 10, b"10-1", ("10", "1")])
def test_parse_line_id_refuses_non_text(value):
    assert parse_line_id(value) is None


def test_parse_line_id_refuses_huge_number():
    assert parse_line_id("9" * 5000 + "-0") is None


@pytest.mark.parametrize(
    ("round_number", "line_index"),
    [
        (0, 1),
        (-1, 1),
        (1, -1),
        (True, 1),
        (1, False),
        ("1", 1),
        (1, 1.5),
    ],
)
def test_format_line_id_refuses_invalid_values(round_number, line_index):
    with pytest.raises(ValueError):
        format_line_id(round_number, line_index)
