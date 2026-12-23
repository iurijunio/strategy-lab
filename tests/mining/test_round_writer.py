import warnings

import duckdb
import numpy as np
import pytest
from round_support import probe_round

from strategy_lab.mining.files.round_files import FORMAT_VERSION, round_paths
from strategy_lab.mining.files.round_parquet import collect_parts
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.mining.files.round_writer import RoundWriter
from strategy_lab.mining.regions.near_copies import build_lines
from strategy_lab.mining.search.round_result import GoodRegionChunk

WEEKDAYS = (1, 2, 3, 4, 5)
LINES = {
    "near_copy_max_steps": 2,
    "good_region_min_trades": 1,
    "good_region_min_fr": 2.0,
    "good_marker_min_members": 2,
    "seed_min_fr": 5.0,
}


def make_rows(counts):
    rows = []
    index = 0
    for count in counts:
        for _ in range(count):
            genes = (
                index % 3,
                (index // 3) % 2,
                (index // 6) % 2,
                index % 2,
            )
            weekday_mask = (6, 22, 18)[index % 3]
            weekday_trades = (80, 90, 100, 90, 90)
            trades = sum(
                weekday_trades[slot] for slot in range(5) if (weekday_mask >> slot) & 1
            )
            fr = 2.0 + 0.25 * index
            drawdown = 50.0
            rows.append(
                {
                    "genes": genes,
                    "start": 540 if index % 2 == 0 else 570,
                    "end": 600,
                    "close": 600,
                    "weekday_mask": weekday_mask,
                    "trades": trades,
                    "net": fr * drawdown,
                    "drawdown": drawdown,
                    "fr": fr,
                    "weekday_trades": weekday_trades,
                    "weekday_net": (10.5, 20.25, 30.0, 25.5, 37.2),
                }
            )
            index += 1
    return rows


def chunk_from(rows, weekdays=WEEKDAYS):
    count = len(rows)
    return GoodRegionChunk(
        genes=np.asarray([row["genes"] for row in rows], dtype=np.int64),
        start=np.asarray([row["start"] for row in rows], dtype=np.int64),
        end=np.asarray([row["end"] for row in rows], dtype=np.int64),
        close=np.asarray([row["close"] for row in rows], dtype=np.int64),
        weekday_mask=np.asarray([row["weekday_mask"] for row in rows], dtype=np.int64),
        trades=np.asarray([row["trades"] for row in rows], dtype=np.int64),
        net=np.asarray([row["net"] for row in rows], dtype=np.float64),
        drawdown=np.asarray([row["drawdown"] for row in rows], dtype=np.float64),
        fr=np.asarray([row["fr"] for row in rows], dtype=np.float64),
        weekday_trades=np.asarray(
            [row["weekday_trades"] for row in rows], dtype=np.int64
        ).reshape(count, len(weekdays)),
        weekday_net=np.asarray(
            [row["weekday_net"] for row in rows], dtype=np.float64
        ).reshape(count, len(weekdays)),
    )


def write_chunks(folder, round_item, counts):
    rows = make_rows(counts)
    chunks = []
    start = 0
    for count in counts:
        chunks.append(chunk_from(rows[start : start + count]))
        start += count
    writer = RoundWriter(folder, round_item, WEEKDAYS)
    for chunk in chunks:
        writer.on_good_regions(chunk)
    return writer, chunks, rows


class ResultSpy:
    def __init__(self, result, sizes):
        self.result = result
        self.sizes = sizes

    def fetchnumpy(self):
        data = self.result.fetchnumpy()
        first = next(iter(data.values()))
        self.sizes.append(len(first))
        return data

    def __getattr__(self, name):
        return getattr(self.result, name)


class ConnectionSpy:
    def __init__(self, connection, sizes):
        self.connection = connection
        self.sizes = sizes
        self.queries = []

    def execute(self, statement, *args, **kwargs):
        self.queries.append(str(statement))
        result = self.connection.execute(statement, *args, **kwargs)
        if "read_parquet" in str(statement).lower():
            return ResultSpy(result, self.sizes)
        return result

    def __getattr__(self, name):
        return getattr(self.connection, name)


def test_parts_of_different_sizes_keep_exact_order(tmp_path):
    round_item = probe_round()
    counts = [7, 2, 5, 3, 1]
    folder = tmp_path / "ordered round"
    writer, chunks, rows = write_chunks(folder, round_item, counts)
    batch = writer.collect_batch()
    expected_genes = np.asarray([row["genes"] for row in rows], dtype=np.int64)
    assert np.array_equal(batch.genes, expected_genes)
    for name in ("start", "end", "close", "weekday_mask", "trades"):
        expected = np.asarray([row[name] for row in rows], dtype=np.int64)
        assert np.array_equal(getattr(batch, name), expected), name
    expected_fr = np.asarray([row["fr"] for row in rows], dtype=np.float64)
    assert np.array_equal(batch.fr, expected_fr)
    lines = build_lines(batch, **LINES)
    writer.commit(lines)
    stored = read_round(folder, round_item.key)
    assert stored.format_version == FORMAT_VERSION
    assert np.array_equal(stored.regions["position_level"], expected_genes[:, 0])
    assert np.array_equal(stored.regions["position_stop"], expected_genes[:, 1])
    assert np.array_equal(stored.regions["position_target"], expected_genes[:, 2])
    assert np.array_equal(stored.regions["position_window_start"], expected_genes[:, 3])
    assert np.array_equal(stored.regions["start"], batch.start)
    assert np.array_equal(stored.regions["fr"], expected_fr)
    assert stored.lines == lines
    assert round_paths(folder, round_item.key)[0].is_file()


def test_collect_batch_reads_at_most_one_part_at_a_time(tmp_path):
    round_item = probe_round()
    counts = [7, 2, 5, 3, 1]
    folder = tmp_path / "bounded fetch"
    writer, chunks, rows = write_chunks(folder, round_item, counts)
    sizes = []
    writer._connection = ConnectionSpy(writer._connection, sizes)
    batch = writer.collect_batch()
    assert batch.size == len(rows)
    assert sum(sizes) == len(rows)
    assert max(sizes) <= max(counts)
    assert len(sizes) == len(counts)
    writer.abort()


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ({"net": float("nan")}, "non-finite values in 'net'"),
        ({"net": float("inf")}, "non-finite values in 'net'"),
        ({"net": float("-inf")}, "non-finite values in 'net'"),
        ({"drawdown": 0.0}, "invalid values in 'drawdown'"),
        ({"drawdown": -1.0}, "invalid values in 'drawdown'"),
        ({"drawdown": float("nan")}, "invalid values in 'drawdown'"),
        ({"drawdown": float("inf")}, "invalid values in 'drawdown'"),
        (
            {"weekday_net": (float("nan"), 0.0, 0.0, 0.0, 0.0)},
            "non-finite values in 'weekday_net'",
        ),
        (
            {"weekday_net": (float("inf"), 0.0, 0.0, 0.0, 0.0)},
            "non-finite values in 'weekday_net'",
        ),
        (
            {"weekday_net": (float("-inf"), 0.0, 0.0, 0.0, 0.0)},
            "non-finite values in 'weekday_net'",
        ),
        (
            {"net": 1e308, "drawdown": 1e308, "fr": float("inf")},
            "fr must equal net divided by drawdown",
        ),
        (
            {"net": 1e308, "drawdown": 1e-308, "fr": float("inf")},
            "non-finite values in 'fr'",
        ),
        ({"start": 630, "end": 600, "close": 660}, "time order"),
        ({"start": 540, "end": 660, "close": 600}, "time order"),
        ({"start": 630, "end": 630, "close": 600}, "time order"),
    ],
)
def test_writer_refuses_values_the_reader_would_reject(tmp_path, changes, match):
    round_item = probe_round()
    row = make_rows([1])[0]
    row.update(changes)
    writer = RoundWriter(tmp_path / "bad values", round_item, WEEKDAYS)
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        with pytest.raises(ValueError, match=match):
            writer.on_good_regions(chunk_from([row]))


def test_collect_parts_derives_overflowing_fr_without_warning(tmp_path):
    round_item = probe_round()
    part = tmp_path / "overflow.parquet"
    connection = duckdb.connect(":memory:")
    try:
        connection.execute(
            "CREATE TABLE parts AS SELECT "
            "0::BIGINT AS position_level, 0::BIGINT AS position_stop, "
            "0::BIGINT AS position_target, 0::BIGINT AS position_window_start, "
            '540::BIGINT AS start, 600::BIGINT AS "end", 600::BIGINT AS close, '
            "6::BIGINT AS weekday_mask, 1e308::DOUBLE AS net, "
            "1e-308::DOUBLE AS drawdown, "
            + ", ".join(f"1::BIGINT AS weekday_trades_{day}" for day in range(1, 8))
        )
        connection.execute("COPY parts TO ? (FORMAT PARQUET)", [str(part)])
        with warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            batch = collect_parts(connection, [part], round_item, 1)
    finally:
        connection.close()
    assert batch.size == 1
    assert np.isinf(batch.fr[0])


def test_region_merge_does_not_order_all_parts_together(tmp_path):
    round_item = probe_round()
    counts = [7, 2, 5, 3, 1]
    folder = tmp_path / "no global order"
    writer, chunks, rows = write_chunks(folder, round_item, counts)
    batch = writer.collect_batch()
    lines = build_lines(batch, **LINES)
    sizes = []
    spy = ConnectionSpy(writer._connection, sizes)
    writer._connection = spy
    writer.commit(lines)
    assert spy.queries
    assert not any(
        "filename" in query.lower() and "order by" in query.lower()
        for query in spy.queries
    )
