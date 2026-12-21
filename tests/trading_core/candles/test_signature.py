from trading_core.candles.signature import signature
from trading_core.candles.stored import read_stored, write_stored

TS = ["2024-03-01T09:00:00", "2024-03-01T09:01:00"]


def fixed_candles(make_candles):
    return make_candles(
        TS,
        [10000, 10025],
        [10050, 10050],
        [9975, 10000],
        [10025, 10050],
        [10, 20],
    )


def test_fixed_expected_digest(make_candles):
    assert (
        signature(fixed_candles(make_candles))
        == "deca30594633a41a782d108f7c6da8a6759e2fc76c526da50967a2c134ae8437"
    )


def test_empty_digest(make_candles):
    assert (
        signature(make_candles([], [], [], [], [], []))
        == "af5570f5a1810b7af78caf4bc70a660f0df51e42baf91d4de5b2328de0e83dfc"
    )


def test_independent_of_row_order(make_candles):
    ordered = fixed_candles(make_candles)
    shuffled = make_candles(
        TS[::-1],
        [10025, 10000],
        [10050, 10050],
        [10000, 9975],
        [10050, 10025],
        [20, 10],
    )
    assert signature(ordered) == signature(shuffled)


def test_independent_of_parquet_file(make_candles, tmp_path):
    candles = fixed_candles(make_candles)
    first = tmp_path / "first.parquet"
    second = tmp_path / "second.parquet"
    write_stored(first, candles)
    write_stored(second, candles)
    assert signature(read_stored(first)) == signature(candles)
    assert signature(read_stored(second)) == signature(candles)


def test_changes_with_content_and_count(make_candles):
    candles = fixed_candles(make_candles)
    changed = make_candles(
        TS,
        [10000, 10025],
        [10050, 10050],
        [9975, 10000],
        [10025, 10075],
        [10, 20],
    )
    longer = make_candles(
        TS + ["2024-03-01T09:02:00"],
        [10000, 10025, 10025],
        [10050, 10050, 10050],
        [9975, 10000, 10000],
        [10025, 10050, 10050],
        [10, 20, 30],
    )
    assert signature(candles) != signature(changed)
    assert signature(candles) != signature(longer)
