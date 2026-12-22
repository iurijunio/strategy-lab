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
            "net": 123.45,
            "drawdown": 60.25,
            "fr": 2.5,
            "weekday_trades": (80, 90, 100, 90, 90),
            "weekday_net": (10.5, 20.25, 30.0, 25.5, 37.2),
        },
        {
            "genes": (2, 1, 1, 1),
            "start": 570,
            "end": 630,
            "close": 660,
            "weekday_mask": 22,
            "trades": 520,
            "net": -45.5,
            "drawdown": 10.0,
            "fr": 4.5,
            "weekday_trades": (100, 105, 110, 105, 100),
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
    first["fr"] = 9.0
    second = dict(first, genes=(1, 0, 0, 0), fr=8.0)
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
