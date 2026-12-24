import duckdb
import numpy as np
import pytest

from strategy_lab.errors import SlabError
from strategy_lab.mining.regions.near_copies import build_lines
from strategy_lab.mining.files.round_files import (
    FORMAT_KEY,
    FORMAT_VERSION,
    KIND_KEY,
    ROUND_KEY_META,
    round_paths,
)
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.mining.search.round_result import GoodRegionChunk
from strategy_lab.mining.files.round_writer import RoundWriter

from round_support import probe_round

WEEKDAYS = (1, 2, 3, 4, 5)
LINES = {
    "near_copy_max_steps": 2,
    "good_region_min_trades": 1,
    "good_region_min_fr": 2.0,
    "good_marker_min_members": 2,
    "seed_min_fr": 5.0,
}


def sample_rows():
    return [
        {
            "genes": (0, 0, 0, 0),
            "start": 540,
            "end": 600,
            "close": 600,
            "weekday_mask": 6,
            "trades": 450,
            "net": 150.625,
            "drawdown": 60.25,
            "fr": 2.5,
            "weekday_trades": (80, 200, 250, 90, 90),
            "weekday_net": (10.5, 20.25, 30.0, 25.5, 37.2),
        },
        {
            "genes": (2, 1, 1, 1),
            "start": 570,
            "end": 630,
            "close": 660,
            "weekday_mask": 22,
            "trades": 520,
            "net": 45.0,
            "drawdown": 10.0,
            "fr": 4.5,
            "weekday_trades": (100, 170, 180, 105, 170),
            "weekday_net": (-5.5, -10.0, -10.0, -10.0, -10.0),
        },
    ]


def sample_chunk(round_item, rows):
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
        ).reshape(count, len(WEEKDAYS)),
        weekday_net=np.asarray(
            [row["weekday_net"] for row in rows], dtype=np.float64
        ).reshape(count, len(WEEKDAYS)),
    )


def write_round(folder, round_item, rows):
    writer = RoundWriter(folder, round_item, WEEKDAYS)
    writer.on_good_regions(sample_chunk(round_item, rows))
    batch = writer.collect_batch()
    lines = build_lines(batch, **LINES)
    writer.commit(lines)
    return lines


def rewrite_lines(folder, round_item, transform):
    _, lines_path = round_paths(folder, round_item.key)
    temporary = lines_path.with_suffix(".new.parquet")
    connection = duckdb.connect(":memory:")
    try:
        connection.execute(
            "CREATE TABLE lines_data AS SELECT * FROM read_parquet(?)",
            [str(lines_path)],
        )
        connection.execute(transform)
        metadata = (
            "{"
            f"{FORMAT_KEY}: '{FORMAT_VERSION}', "
            f"{KIND_KEY}: 'lines', "
            f"{ROUND_KEY_META}: '{round_item.key}'"
            "}"
        )
        connection.execute(
            "COPY lines_data TO ? "
            f"(FORMAT PARQUET, COMPRESSION ZSTD, KV_METADATA {metadata})",
            [str(temporary)],
        )
    finally:
        connection.close()
    temporary.replace(lines_path)


def metadata_literal(connection, path):
    def text(value):
        return value.decode("utf-8") if isinstance(value, bytes) else str(value)

    rows = connection.execute(
        "SELECT key, value FROM parquet_kv_metadata(?)", [str(path)]
    ).fetchall()
    parts = []
    for key, value in rows:
        escaped = text(value).replace("'", "''")
        parts.append(f"{text(key)}: '{escaped}'")
    return "{" + ", ".join(parts) + "}"


def rewrite_regions(folder, round_item, transform):
    regions_path, _ = round_paths(folder, round_item.key)
    temporary = regions_path.with_suffix(".new.parquet")
    connection = duckdb.connect(":memory:")
    try:
        connection.execute(
            "CREATE TABLE regions_data AS SELECT * FROM read_parquet(?)",
            [str(regions_path)],
        )
        connection.execute(transform)
        metadata = metadata_literal(connection, regions_path)
        connection.execute(
            "COPY regions_data TO ? "
            f"(FORMAT PARQUET, COMPRESSION ZSTD, KV_METADATA {metadata})",
            [str(temporary)],
        )
    finally:
        connection.close()
    temporary.replace(regions_path)


def test_lines_leader_out_of_range_or_from_another_line_is_refused(tmp_path):
    round_item = probe_round()
    for index, transform in enumerate(
        (
            "UPDATE lines_data SET leader = 999 WHERE line_index = 0",
            "UPDATE lines_data SET leader = 0 WHERE line_index = 0",
        )
    ):
        folder = tmp_path / f"bad leader {index}"
        lines = write_round(folder, round_item, sample_rows())
        assert len(lines) >= 2
        stored = read_round(folder, round_item.key)
        assert len(stored.lines) == len(lines)
        rewrite_lines(folder, round_item, transform)
        with pytest.raises(SlabError) as info:
            read_round(folder, round_item.key)
        assert info.value.code == "round_file_corrupted"


def test_lines_leader_not_first_member_is_refused(tmp_path):
    round_item = probe_round()
    first = dict(sample_rows()[0])
    first["net"] = 450.0
    first["drawdown"] = 50.0
    first["fr"] = 9.0
    second = dict(first, genes=(1, 0, 0, 0), net=400.0, drawdown=50.0, fr=8.0)
    folder = tmp_path / "leader not first"
    lines = write_round(folder, round_item, [first, second])
    assert len(lines) == 1
    assert lines[0].leader == lines[0].members[0]
    assert len(lines[0].members) == 2
    rewrite_lines(
        folder,
        round_item,
        "UPDATE lines_data SET leader = 1 WHERE line_index = 0",
    )
    with pytest.raises(SlabError) as info:
        read_round(folder, round_item.key)
    assert info.value.code == "round_file_corrupted"


def test_lines_with_wrong_column_type_are_refused(tmp_path):
    round_item = probe_round()
    folder = tmp_path / "wrong type"
    write_round(folder, round_item, sample_rows())
    rewrite_lines(
        folder,
        round_item,
        "ALTER TABLE lines_data ALTER COLUMN leader TYPE DOUBLE",
    )
    with pytest.raises(SlabError) as info:
        read_round(folder, round_item.key)
    assert info.value.code == "round_file_corrupted"


@pytest.mark.parametrize(
    ("transform", "fragment"),
    [
        ("UPDATE regions_data SET drawdown = 0.0 WHERE start = 540", "drawdown"),
        ("UPDATE regions_data SET drawdown = -1.0 WHERE start = 540", "drawdown"),
        (
            "UPDATE regions_data SET drawdown = 'NaN'::DOUBLE WHERE start = 540",
            "drawdown",
        ),
        (
            "UPDATE regions_data SET drawdown = 'Infinity'::DOUBLE WHERE start = 540",
            "drawdown",
        ),
        ("UPDATE regions_data SET net = 'NaN'::DOUBLE WHERE start = 540", "net"),
        ("UPDATE regions_data SET net = 'Infinity'::DOUBLE WHERE start = 540", "net"),
        ("UPDATE regions_data SET net = '-Infinity'::DOUBLE WHERE start = 540", "net"),
        (
            "UPDATE regions_data SET net = 1e308::DOUBLE, "
            "drawdown = 1e-308::DOUBLE WHERE start = 540",
            "fr",
        ),
        (
            "UPDATE regions_data SET weekday_net_1 = 'NaN'::DOUBLE WHERE start = 540",
            "weekday_net_1",
        ),
        (
            "UPDATE regions_data SET weekday_net_1 = 'Infinity'::DOUBLE "
            "WHERE start = 540",
            "weekday_net_1",
        ),
        (
            "UPDATE regions_data SET weekday_net_1 = '-Infinity'::DOUBLE "
            "WHERE start = 540",
            "weekday_net_1",
        ),
        (
            "UPDATE regions_data SET start = 630 WHERE start = 540",
            "time order",
        ),
        (
            'UPDATE regions_data SET "end" = 660 WHERE start = 540',
            "time order",
        ),
        (
            "UPDATE regions_data SET close = 570 WHERE start = 540",
            "time order",
        ),
    ],
)
def test_invalid_region_values_are_refused(tmp_path, transform, fragment):
    round_item = probe_round()
    folder = tmp_path / "invalid regions"
    write_round(folder, round_item, sample_rows())
    rewrite_regions(folder, round_item, transform)
    with pytest.raises(SlabError) as info:
        read_round(folder, round_item.key)
    assert info.value.code == "round_file_corrupted"
    assert fragment in info.value.message


@pytest.mark.parametrize(
    ("transform", "fragment"),
    [
        (
            "UPDATE regions_data SET position_level = 3 WHERE start = 540",
            "position_level",
        ),
        (
            "UPDATE regions_data SET position_level = -1 WHERE start = 540",
            "position_level",
        ),
        (
            "UPDATE regions_data SET weekday_mask = 128 WHERE start = 540",
            "weekday_mask",
        ),
    ],
)
def test_out_of_range_position_and_weekday_mask_are_refused(
    tmp_path, transform, fragment
):
    round_item = probe_round()
    folder = tmp_path / "out of range"
    write_round(folder, round_item, sample_rows())
    rewrite_regions(folder, round_item, transform)
    with pytest.raises(SlabError) as info:
        read_round(folder, round_item.key)
    assert info.value.code == "round_file_corrupted"
    assert fragment in info.value.message


def test_invalid_utf8_metadata_is_refused(tmp_path):
    round_item = probe_round()
    folder = tmp_path / "bad utf8"
    write_round(folder, round_item, sample_rows())
    regions_path, _ = round_paths(folder, round_item.key)
    data = bytearray(regions_path.read_bytes())
    index = data.find(b"regions")
    assert index >= 0
    data[index] = 0xFF
    regions_path.write_bytes(data)
    with pytest.raises(SlabError) as info:
        read_round(folder, round_item.key)
    assert info.value.code == "round_file_corrupted"


def test_negative_net_round_still_reads(tmp_path):
    round_item = probe_round()
    folder = tmp_path / "negative net"
    write_round(folder, round_item, sample_rows())
    rewrite_regions(
        folder,
        round_item,
        "UPDATE regions_data SET net = -150.625 WHERE start = 540",
    )
    stored = read_round(folder, round_item.key)
    assert stored.regions["net"][0] == -150.625
    assert stored.regions["fr"][0] == -150.625 / 60.25
    assert stored.regions["weekday_net_1"][1] == -5.5


def test_deeply_nested_gene_metadata_is_refused(tmp_path):
    round_item = probe_round()
    folder = tmp_path / "nested genes"
    write_round(folder, round_item, sample_rows())
    regions_path, _ = round_paths(folder, round_item.key)
    temporary = regions_path.with_suffix(".nested.parquet")
    nested = "[" * 20000 + "]" * 20000
    metadata = (
        "{"
        f"{FORMAT_KEY}: '{FORMAT_VERSION}', "
        f"{KIND_KEY}: 'regions', "
        f"{ROUND_KEY_META}: '{round_item.key}', "
        f"slab_round_genes: '{nested}'"
        "}"
    )
    connection = duckdb.connect(":memory:")
    try:
        connection.execute(
            "COPY (SELECT * FROM read_parquet(?)) TO ? "
            f"(FORMAT PARQUET, COMPRESSION ZSTD, KV_METADATA {metadata})",
            [str(regions_path), str(temporary)],
        )
    finally:
        connection.close()
    temporary.replace(regions_path)
    with pytest.raises(SlabError) as info:
        read_round(folder, round_item.key)
    assert info.value.code == "round_file_corrupted"
