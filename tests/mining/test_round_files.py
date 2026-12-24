import shutil
from pathlib import Path

import duckdb
import numpy as np
import pytest

from round_support import probe_round, region_columns

from strategy_lab.errors import SlabError
from strategy_lab.mining.files import round_writer
from strategy_lab.mining.regions.near_copies import build_lines
from strategy_lab.mining.regions.region_batch import RegionBatch
from strategy_lab.mining.files.round_files import (
    FORMAT_KEY,
    FORMAT_VERSION,
    KIND_KEY,
    ROUND_KEY_META,
    TEMP_PREFIX,
    remove_round_leftovers,
    round_paths,
    sync_and_replace,
)
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.mining.search.round_result import GoodRegionChunk
from strategy_lab.mining.files.round_writer import RoundWriter
from strategy_lab.mining.planning.rounds import Gene, Round

WEEKDAYS = (1, 2, 3, 4, 5)
LINES = {
    "near_copy_max_steps": 2,
    "good_region_min_trades": 1,
    "good_region_min_fr": 2.0,
    "good_marker_min_members": 2,
    "seed_min_fr": 5.0,
}


def minutes(value):
    if isinstance(value, str):
        hours, rest = value.split(":")
        return int(hours) * 60 + int(rest)
    return int(value)


def sample_chunk(round_item, rows, weekdays=WEEKDAYS):
    count = len(rows)
    genes = np.asarray([row["genes"] for row in rows], dtype=np.int64)
    if count == 0:
        genes = np.empty((0, len(round_item.genes)), dtype=np.int64)
    return GoodRegionChunk(
        genes=genes,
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


def probe_rows():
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


def write_round(folder, round_item, chunks, weekdays=WEEKDAYS, settings=None):
    writer = RoundWriter(folder, round_item, weekdays)
    for chunk in chunks:
        writer.on_good_regions(chunk)
    batch = writer.collect_batch()
    lines = build_lines(batch, **(LINES if settings is None else settings))
    writer.commit(lines)
    return lines


def test_round_trip_stores_values_positions_weekdays_and_lines(tmp_path):
    round_item = probe_round()
    first = sample_chunk(round_item, probe_rows()[:1])
    second = sample_chunk(round_item, probe_rows()[1:])
    folder = tmp_path / "rounds"
    lines = write_round(folder, round_item, [first, second])
    stored = read_round(folder, round_item.key)
    assert stored.format_version == FORMAT_VERSION
    assert stored.round_key == round_item.key
    expected_columns = tuple(column.name for column in region_columns(round_item))
    assert stored.columns == expected_columns
    assert tuple(stored.regions) == expected_columns
    arrays = stored.regions
    for name in ("start", "end", "close", "weekday_mask", "trades"):
        assert arrays[name].dtype == np.int64
    for name in ("net", "drawdown", "fr"):
        assert arrays[name].dtype == np.float64
    for day in range(1, 8):
        assert arrays[f"weekday_trades_{day}"].dtype == np.int64
        assert arrays[f"weekday_net_{day}"].dtype == np.float64
    for gene in round_item.genes:
        assert arrays[f"position_{gene.name}"].dtype == np.int64
    assert arrays["gene_level"].dtype == np.int64
    assert arrays["gene_stop"].dtype == np.int64
    assert arrays["gene_target"].dtype == np.float64
    assert arrays["gene_window_start"].dtype == np.int64
    assert np.array_equal(arrays["start"], [540, 570])
    assert np.array_equal(arrays["end"], [600, 630])
    assert np.array_equal(arrays["close"], [600, 660])
    assert np.array_equal(arrays["weekday_mask"], [6, 22])
    assert np.array_equal(arrays["trades"], [450, 520])
    assert np.array_equal(arrays["net"], [150.625, 45.0])
    assert np.array_equal(arrays["drawdown"], [60.25, 10.0])
    assert np.array_equal(arrays["fr"], [2.5, 4.5])
    flat = GoodRegionChunk(
        **{
            name: np.concatenate([getattr(first, name), getattr(second, name)])
            for name in (
                "genes",
                "start",
                "end",
                "close",
                "weekday_mask",
                "trades",
                "net",
                "drawdown",
                "fr",
                "weekday_trades",
                "weekday_net",
            )
        }
    )
    for column, gene in enumerate(round_item.genes):
        assert np.array_equal(arrays[f"position_{gene.name}"], flat.genes[:, column])
        expected = np.asarray(
            [minutes(gene.values[index]) for index in flat.genes[:, column]],
            dtype=np.int64
            if gene.name == "window_start"
            else (
                np.int64
                if all(type(value) is int for value in gene.values)
                else np.float64
            ),
        )
        assert np.array_equal(arrays[f"gene_{gene.name}"], expected)
    for day in range(1, 8):
        column = day - 1
        if day in WEEKDAYS:
            slot = WEEKDAYS.index(day)
            assert np.array_equal(
                arrays[f"weekday_trades_{day}"], flat.weekday_trades[:, slot]
            )
            assert np.array_equal(
                arrays[f"weekday_net_{day}"], flat.weekday_net[:, slot]
            )
        else:
            assert np.array_equal(
                arrays[f"weekday_trades_{day}"], np.zeros(2, dtype=np.int64)
            )
            assert np.array_equal(
                arrays[f"weekday_net_{day}"], np.zeros(2, dtype=np.float64)
            )
    assert stored.lines == lines
    assert len(stored.lines) == len(lines)
    expected_line_of_region = np.empty(2, dtype=np.int64)
    for line_index, line in enumerate(lines):
        for member in line.members:
            expected_line_of_region[member] = line_index
    assert np.array_equal(stored.line_of_region, expected_line_of_region)
    files = sorted(
        path.name for path in round_paths(folder, round_item.key)[0].parent.iterdir()
    )
    assert files == [
        round_paths(folder, round_item.key)[1].name,
        round_paths(folder, round_item.key)[0].name,
    ]


def test_fractional_stop_and_float_parameters_stay_double_in_one_round(tmp_path):
    round_item = Round(
        timeframe="M1",
        direction="long",
        stop_type="percent",
        target_type="stop_multiple",
        exit_mode="no_signal_exit",
        key="M1:long:percent:stop_multiple:no_signal_exit",
        genes=(
            Gene("amount", (0.1, 0.25)),
            Gene("stop", (0.08, 0.1)),
            Gene("target", (0.5, 1.0)),
            Gene("window_start", ("09:00", "09:30")),
        ),
        combinations=16,
    )
    rows = [
        {
            "genes": (1, 1, 0, 1),
            "start": 570,
            "end": 600,
            "close": 630,
            "weekday_mask": 5,
            "trades": 410,
            "net": 240.0,
            "drawdown": 40.0,
            "fr": 6.0,
            "weekday_trades": (120, 50, 290),
            "weekday_net": (50.0, 60.5, 112.0),
        }
    ]
    chunk = sample_chunk(round_item, rows, weekdays=(1, 3, 5))
    folder = tmp_path / "percent round"
    lines = write_round(folder, round_item, [chunk], weekdays=(1, 3, 5))
    stored = read_round(folder, round_item.key)
    arrays = stored.regions
    assert arrays["gene_amount"].dtype == np.float64
    assert arrays["gene_stop"].dtype == np.float64
    assert arrays["gene_target"].dtype == np.float64
    assert arrays["gene_amount"][0] == 0.25
    assert arrays["gene_stop"][0] == 0.1
    assert arrays["gene_target"][0] == 0.5
    assert arrays["position_stop"][0] == 1
    assert arrays["weekday_mask"][0] == 0b10001
    for day in (1, 3, 5):
        slot = (1, 3, 5).index(day)
        assert arrays[f"weekday_trades_{day}"][0] == rows[0]["weekday_trades"][slot]
        assert arrays[f"weekday_net_{day}"][0] == rows[0]["weekday_net"][slot]
    for day in (2, 4, 6, 7):
        assert arrays[f"weekday_trades_{day}"][0] == 0
        assert arrays[f"weekday_net_{day}"][0] == 0.0
    assert stored.lines == lines
    assert lines[0].to_scan is True


def test_gene_names_do_not_collide_with_fixed_columns(tmp_path):
    round_item = Round(
        timeframe="M1",
        direction="long",
        stop_type="points",
        target_type="stop_multiple",
        exit_mode="no_signal_exit",
        key="M1:long:points:stop_multiple:no_signal_exit",
        genes=(
            Gene("start", (10, 20)),
            Gene("trades", (400, 500)),
            Gene("fr", (6.0, 7.5)),
            Gene("stop", (100, 200)),
            Gene("target", (1.0, 2.0)),
            Gene("window_start", ("09:00", "09:30")),
        ),
        combinations=64,
    )
    rows = [
        {
            "genes": (1, 1, 1, 1, 1, 1),
            "start": 570,
            "end": 600,
            "close": 600,
            "weekday_mask": 14,
            "trades": 777,
            "net": 10.0,
            "drawdown": 5.0,
            "fr": 2.0,
            "weekday_trades": (1, 250, 300, 227, 5),
            "weekday_net": (1.0, 2.0, 3.0, 4.0, 5.0),
        }
    ]
    chunk = sample_chunk(round_item, rows)
    folder = tmp_path / "collision"
    lines = write_round(folder, round_item, [chunk])
    stored = read_round(folder, round_item.key)
    arrays = stored.regions
    assert arrays["start"][0] == 570
    assert arrays["gene_start"][0] == 20
    assert arrays["position_start"][0] == 1
    assert arrays["trades"][0] == 777
    assert arrays["gene_trades"][0] == 500
    assert arrays["position_trades"][0] == 1
    assert arrays["fr"][0] == 2.0
    assert arrays["gene_fr"][0] == 7.5
    assert arrays["gene_fr"].dtype == np.float64
    assert arrays["position_fr"][0] == 1
    names = set(stored.columns)
    assert {"start", "trades", "fr", "gene_start", "position_start"} <= names
    assert len(names) == len(stored.columns)
    assert stored.lines == lines


def test_zero_good_regions_round_trips(tmp_path):
    round_item = probe_round()
    folder = tmp_path / "empty round"
    writer = RoundWriter(folder, round_item, WEEKDAYS)
    batch = writer.collect_batch()
    assert isinstance(batch, RegionBatch)
    assert batch.size == 0
    assert batch.genes.shape == (0, len(round_item.genes))
    lines = build_lines(batch, **LINES)
    assert lines == ()
    writer.commit(lines)
    stored = read_round(folder, round_item.key)
    assert stored.columns == tuple(column.name for column in region_columns(round_item))
    assert stored.lines == ()
    assert stored.line_of_region.shape == (0,)
    for column in region_columns(round_item):
        array = stored.regions[column.name]
        assert array.shape == (0,)
        expected = np.float64 if column.sql_type == "DOUBLE" else np.int64
        assert array.dtype == expected


def test_missing_truncated_foreign_and_wrong_version_files_are_refused(tmp_path):
    round_item = probe_round()
    chunk = sample_chunk(round_item, probe_rows())
    valid = tmp_path / "valid"
    write_round(valid, round_item, [chunk])
    with pytest.raises(SlabError) as missing_folder:
        read_round(tmp_path / "absent", round_item.key)
    assert missing_folder.value.code == "round_file_not_found"
    regions_path, lines_path = round_paths(valid, round_item.key)
    copied = tmp_path / "missing lines" / "M1"
    copied.mkdir(parents=True)
    shutil.copy2(regions_path, copied / regions_path.name)
    with pytest.raises(SlabError) as missing_lines:
        read_round(copied.parent, round_item.key)
    assert missing_lines.value.code == "round_file_not_found"
    assert lines_path.name in missing_lines.value.message
    truncated = tmp_path / "truncated" / "M1"
    truncated.mkdir(parents=True)
    shutil.copy2(regions_path, truncated / regions_path.name)
    shutil.copy2(lines_path, truncated / lines_path.name)
    target = truncated / regions_path.name
    data = target.read_bytes()
    target.write_bytes(data[: max(1, len(data) // 3)])
    with pytest.raises(SlabError) as cut:
        read_round(truncated.parent, round_item.key)
    assert cut.value.code == "round_file_corrupted"
    foreign = tmp_path / "foreign" / "M1"
    foreign.mkdir(parents=True)
    con = duckdb.connect(":memory:")
    con.execute(
        "COPY (SELECT 1 AS x) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)",
        [str(foreign / regions_path.name)],
    )
    con.execute(
        "COPY (SELECT 2 AS y) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)",
        [str(foreign / lines_path.name)],
    )
    con.close()
    with pytest.raises(SlabError) as fake:
        read_round(foreign.parent, round_item.key)
    assert fake.value.code == "round_file_corrupted"
    wrong_version = tmp_path / "wrong version" / "M1"
    wrong_version.mkdir(parents=True)
    shutil.copy2(lines_path, wrong_version / lines_path.name)
    con = duckdb.connect(":memory:")
    metadata = (
        "{"
        f"{FORMAT_KEY}: '999', "
        f"{KIND_KEY}: 'regions', "
        f"{ROUND_KEY_META}: '{round_item.key}'"
        "}"
    )
    con.execute(
        "COPY (SELECT * FROM read_parquet(?)) TO ? "
        f"(FORMAT PARQUET, COMPRESSION ZSTD, KV_METADATA {metadata})",
        [str(regions_path), str(wrong_version / regions_path.name)],
    )
    con.close()
    with pytest.raises(SlabError) as old:
        read_round(wrong_version.parent, round_item.key)
    assert old.value.code == "round_format_unsupported"


def test_cleanup_removes_only_own_leftovers_and_spares_files_and_links(
    tmp_path, make_link
):
    folder = tmp_path / "cleanup folder"
    folder.mkdir()
    leftover = folder / f"{TEMP_PREFIX}abc-part-00000000.parquet"
    second = folder / f"{TEMP_PREFIX}abc-regions.parquet"
    real_file = folder / "keep.txt"
    real_temp_like = folder / ".hidden.keep"
    leftover.write_bytes(b"partial")
    second.write_bytes(b"partial")
    real_file.write_text("keep", encoding="utf-8")
    real_temp_like.write_text("keep", encoding="utf-8")
    directory = folder / f"{TEMP_PREFIX}dir"
    directory.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "target.txt"
    target.write_text("safe", encoding="utf-8")
    link = folder / f"{TEMP_PREFIX}link"
    make_link(link, outside)
    removed = remove_round_leftovers(folder)
    assert set(removed) == {leftover, second}
    assert not leftover.exists()
    assert not second.exists()
    assert real_file.read_text(encoding="utf-8") == "keep"
    assert real_temp_like.read_text(encoding="utf-8") == "keep"
    assert directory.is_dir()
    assert link.exists()
    assert target.read_text(encoding="utf-8") == "safe"


def test_interrupted_overwrite_never_mixes_two_versions(tmp_path, monkeypatch):
    round_item = probe_round()
    folder = tmp_path / "overwrite"
    write_round(folder, round_item, [sample_chunk(round_item, probe_rows())])
    regions_path, lines_path = round_paths(folder, round_item.key)
    old_regions = regions_path.read_bytes()
    changed = []
    for item in probe_rows():
        updated = dict(item)
        updated["trades"] = item["trades"] + 7
        weekday_trades = list(item["weekday_trades"])
        for slot in range(5):
            if (item["weekday_mask"] >> slot) & 1:
                weekday_trades[slot] += 7
                break
        updated["weekday_trades"] = tuple(weekday_trades)
        changed.append(updated)
    seen = []

    def replace_and_look(temporary, target):
        sync_and_replace(temporary, target)
        if target == regions_path:
            seen.append((regions_path.read_bytes() != old_regions, lines_path.exists()))

    monkeypatch.setattr(round_writer, "sync_and_replace", replace_and_look)
    write_round(folder, round_item, [sample_chunk(round_item, changed)])
    assert seen == [(True, False)]
    stored = read_round(folder, round_item.key)
    assert np.array_equal(stored.regions["trades"], [457, 527])


def test_paths_with_spaces_and_accents_work(tmp_path):
    round_item = probe_round()
    folder = tmp_path / "pasta com espaços e ação"
    chunk = sample_chunk(round_item, probe_rows())
    write_round(folder, round_item, [chunk])
    stored = read_round(folder, round_item.key)
    assert stored.round_key == round_item.key
    assert np.array_equal(stored.regions["trades"], [450, 520])
    assert not [
        path
        for path in round_paths(folder, round_item.key)[0].parent.iterdir()
        if path.name.startswith(TEMP_PREFIX)
    ]
