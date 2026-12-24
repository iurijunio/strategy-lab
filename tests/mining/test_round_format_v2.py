import json

import duckdb
import numpy as np
import pytest

from round_support import probe_round

from strategy_lab.errors import SlabError
from strategy_lab.mining.files.round_files import (
    FORMAT_KEY,
    FORMAT_VERSION,
    KIND_KEY,
    ROUND_KEY_META,
    round_paths,
)
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.mining.files.round_writer import RoundWriter
from strategy_lab.mining.planning.rounds import Gene, Round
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


def trades_for(mask, weekday_trades):
    return sum(
        weekday_trades[slot]
        for slot in range(len(weekday_trades))
        if (mask >> slot) & 1
    )


def row(
    genes,
    *,
    start=540,
    end=570,
    close=600,
    mask=6,
    net=150.0,
    drawdown=50.0,
    weekday_trades=(80, 90, 100, 90, 90),
    weekday_net=(10.5, 20.25, 30.0, 25.5, 37.2),
):
    fr = float(np.float64(net) / np.float64(drawdown))
    return {
        "genes": genes,
        "start": start,
        "end": end,
        "close": close,
        "weekday_mask": mask,
        "trades": trades_for(mask, weekday_trades),
        "net": net,
        "drawdown": drawdown,
        "fr": fr,
        "weekday_trades": weekday_trades,
        "weekday_net": weekday_net,
    }


def chunk_from(round_item, rows, weekdays=WEEKDAYS):
    count = len(rows)
    genes = np.asarray([item["genes"] for item in rows], dtype=np.int64)
    if count == 0:
        genes = np.empty((0, len(round_item.genes)), dtype=np.int64)
    return GoodRegionChunk(
        genes=genes,
        start=np.asarray([item["start"] for item in rows], dtype=np.int64),
        end=np.asarray([item["end"] for item in rows], dtype=np.int64),
        close=np.asarray([item["close"] for item in rows], dtype=np.int64),
        weekday_mask=np.asarray(
            [item["weekday_mask"] for item in rows], dtype=np.int64
        ),
        trades=np.asarray([item["trades"] for item in rows], dtype=np.int64),
        net=np.asarray([item["net"] for item in rows], dtype=np.float64),
        drawdown=np.asarray([item["drawdown"] for item in rows], dtype=np.float64),
        fr=np.asarray([item["fr"] for item in rows], dtype=np.float64),
        weekday_trades=np.asarray(
            [item["weekday_trades"] for item in rows], dtype=np.int64
        ).reshape(count, len(weekdays)),
        weekday_net=np.asarray(
            [item["weekday_net"] for item in rows], dtype=np.float64
        ).reshape(count, len(weekdays)),
    )


def write_rows(folder, round_item, rows, weekdays=WEEKDAYS):
    writer = RoundWriter(folder, round_item, weekdays)
    writer.on_good_regions(chunk_from(round_item, rows, weekdays))
    batch = writer.collect_batch()
    lines = build_lines(batch, **LINES)
    writer.commit(lines)
    return lines


def sample_rows():
    first = row((0, 0, 0, 0))
    second = row(
        (2, 1, 1, 1),
        start=570,
        end=600,
        close=630,
        mask=22,
        net=220.5,
        drawdown=70.0,
        weekday_trades=(100, 105, 110, 105, 100),
        weekday_net=(-5.5, -10.0, -10.0, -10.0, -10.0),
    )
    return [first, second]


def table(con, path):
    return con.execute(
        "SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM read_parquet(?))",
        [str(path)],
    ).fetchall()


def test_stored_v2_schema_types_and_gene_metadata(tmp_path):
    round_item = probe_round()
    folder = tmp_path / "v2"
    lines = write_rows(folder, round_item, sample_rows())
    regions_path, lines_path = round_paths(folder, round_item.key)
    assert FORMAT_VERSION == 2
    con = duckdb.connect(":memory:")
    try:
        columns = table(con, regions_path)
        expected = [
            ("start", "SMALLINT"),
            ("end", "SMALLINT"),
            ("close", "SMALLINT"),
            ("weekday_mask", "UTINYINT"),
            ("net", "DOUBLE"),
            ("drawdown", "DOUBLE"),
            ("weekday_trades_1", "INTEGER"),
            ("weekday_trades_2", "INTEGER"),
            ("weekday_trades_3", "INTEGER"),
            ("weekday_trades_4", "INTEGER"),
            ("weekday_trades_5", "INTEGER"),
            ("weekday_trades_6", "INTEGER"),
            ("weekday_trades_7", "INTEGER"),
            ("weekday_net_1", "DOUBLE"),
            ("weekday_net_2", "DOUBLE"),
            ("weekday_net_3", "DOUBLE"),
            ("weekday_net_4", "DOUBLE"),
            ("weekday_net_5", "DOUBLE"),
            ("weekday_net_6", "DOUBLE"),
            ("weekday_net_7", "DOUBLE"),
            ("position_level", "SMALLINT"),
            ("position_stop", "SMALLINT"),
            ("position_target", "SMALLINT"),
            ("position_window_start", "SMALLINT"),
        ]
        assert columns == expected
        line_columns = table(con, lines_path)
        assert [name for name, _ in line_columns] == [
            "line_index",
            "member_index",
            "leader",
            "median_fr",
            "best_fr",
            "member_count",
            "good_marker",
            "to_scan",
            "reason",
        ]
        metadata = dict(
            con.execute(
                "SELECT key, value FROM parquet_kv_metadata(?)", [str(regions_path)]
            ).fetchall()
        )
        decoded = {
            (key.decode() if isinstance(key, bytes) else key): (
                value.decode() if isinstance(value, bytes) else value
            )
            for key, value in metadata.items()
        }
        assert decoded[FORMAT_KEY] == "2"
        genes = json.loads(decoded["slab_round_genes"])
        assert genes == [
            {"name": "level", "dtype": "int64", "values": [100, 102, 104]},
            {"name": "stop", "dtype": "int64", "values": [10000, 20000]},
            {"name": "target", "dtype": "float64", "values": [2.0, 3.0]},
            {"name": "window_start", "dtype": "int64", "values": [540, 570]},
        ]
    finally:
        con.close()
    stored = read_round(folder, round_item.key)
    assert stored.format_version == 2
    assert stored.lines == lines


def test_read_round_returns_same_columns_dtypes_and_bits(tmp_path):
    round_item = probe_round()
    rows = sample_rows()
    folder = tmp_path / "roundtrip"
    lines = write_rows(folder, round_item, rows)
    stored = read_round(folder, round_item.key)
    expected_columns = (
        (
            "start",
            "end",
            "close",
            "weekday_mask",
            "trades",
            "net",
            "drawdown",
            "fr",
        )
        + tuple(f"weekday_trades_{day}" for day in range(1, 8))
        + tuple(f"weekday_net_{day}" for day in range(1, 8))
        + tuple(
            name
            for gene in round_item.genes
            for name in (f"gene_{gene.name}", f"position_{gene.name}")
        )
    )
    assert stored.columns == expected_columns
    assert tuple(stored.regions) == expected_columns
    arrays = stored.regions
    for name in expected_columns:
        expected_dtype = (
            np.float64
            if name in ("net", "drawdown", "fr", "gene_target")
            or name.startswith("weekday_net_")
            else np.int64
        )
        assert arrays[name].dtype == expected_dtype, name
    flat = chunk_from(round_item, rows)
    assert np.array_equal(arrays["start"], flat.start)
    assert np.array_equal(arrays["end"], flat.end)
    assert np.array_equal(arrays["close"], flat.close)
    assert np.array_equal(arrays["weekday_mask"], [6, 22])
    assert np.array_equal(arrays["trades"], flat.trades)
    for name in ("net", "drawdown", "fr"):
        assert np.array_equal(
            arrays[name].view(np.int64), getattr(flat, name).view(np.int64)
        )
    for column, gene in enumerate(round_item.genes):
        assert np.array_equal(arrays[f"position_{gene.name}"], flat.genes[:, column])
        if gene.name == "window_start":
            table_values = [
                int(value.split(":")[0]) * 60 + int(value.split(":")[1])
                for value in gene.values
            ]
        else:
            table_values = list(gene.values)
        expected_gene = np.asarray(
            np.asarray(table_values)[flat.genes[:, column]],
            dtype=arrays[f"gene_{gene.name}"].dtype,
        )
        assert np.array_equal(arrays[f"gene_{gene.name}"], expected_gene)
    for day in range(1, 8):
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


def test_version_one_files_are_refused_as_unsupported(tmp_path):
    round_item = probe_round()
    folder = tmp_path / "old version"
    write_rows(folder, round_item, sample_rows())
    regions_path, lines_path = round_paths(folder, round_item.key)
    for target in (regions_path, lines_path):
        con = duckdb.connect(":memory:")
        try:
            kind = "lines" if target == lines_path else "regions"
            metadata = (
                "{"
                f"{FORMAT_KEY}: '1', "
                f"{KIND_KEY}: '{kind}', "
                f"{ROUND_KEY_META}: '{round_item.key}'"
                "}"
            )
            temporary = target.with_suffix(".old.parquet")
            con.execute(
                f"COPY (SELECT * FROM read_parquet(?)) TO ? "
                f"(FORMAT PARQUET, COMPRESSION ZSTD, KV_METADATA {metadata})",
                [str(target), str(temporary)],
            )
            temporary.replace(target)
        finally:
            con.close()
    with pytest.raises(SlabError) as info:
        read_round(folder, round_item.key)
    assert info.value.code == "round_format_unsupported"


@pytest.mark.parametrize(
    "field,value,match",
    [
        ("start", 1441, "start"),
        ("end", -1, "end"),
        ("close", 40000, "close"),
        ("weekday_mask", 256, "weekday_mask"),
        ("weekday_trades", 2**31, "weekday_trades"),
        ("weekday_trades", -1, "weekday_trades"),
        ("genes", 10000, "position"),
        ("genes", -1, "position"),
    ],
)
def test_narrow_type_limits_are_refused_without_wrapping(tmp_path, field, value, match):
    round_item = probe_round()
    rows = [
        row(
            (0, 0, 0, 0),
            weekday_trades=(
                (value, 0, 0, 0, 0) if field == "weekday_trades" else (1, 2, 3, 4, 5)
            ),
        )
    ]
    if field in ("start", "end", "close"):
        rows[0][field] = value
    elif field == "weekday_mask":
        rows[0]["weekday_mask"] = value
    elif field == "genes":
        rows[0]["genes"] = (value, 0, 0, 0)
    writer = RoundWriter(tmp_path / f"bad {match} {value}", round_item, WEEKDAYS)
    with pytest.raises(ValueError, match=match):
        writer.on_good_regions(chunk_from(round_item, rows))


def test_real_limits_are_accepted_and_round_trip(tmp_path):
    genes = (
        Gene("level", tuple(range(10000))),
        Gene("stop", (10000,)),
        Gene("target", (2.0,)),
        Gene("window_start", ("09:00",)),
    )
    round_item = Round(
        timeframe="M1",
        direction="long",
        stop_type="points",
        target_type="stop_multiple",
        exit_mode="no_signal_exit",
        key="M1:long:points:stop_multiple:no_signal_exit",
        genes=genes,
        combinations=10000,
    )
    folder = tmp_path / "limits ok"
    chunk = GoodRegionChunk(
        genes=np.asarray([[9999, 0, 0, 0]], dtype=np.int64),
        start=np.asarray([1440], dtype=np.int64),
        end=np.asarray([1440], dtype=np.int64),
        close=np.asarray([1440], dtype=np.int64),
        weekday_mask=np.asarray([127], dtype=np.int64),
        trades=np.asarray([7], dtype=np.int64),
        net=np.asarray([150.0], dtype=np.float64),
        drawdown=np.asarray([50.0], dtype=np.float64),
        fr=np.asarray([3.0], dtype=np.float64),
        weekday_trades=np.ones((1, 7), dtype=np.int64),
        weekday_net=np.zeros((1, 7), dtype=np.float64),
    )
    writer = RoundWriter(folder, round_item, (1, 2, 3, 4, 5, 6, 7))
    writer.on_good_regions(chunk)
    batch = writer.collect_batch()
    lines = build_lines(batch, **LINES)
    writer.commit(lines)
    stored = read_round(folder, round_item.key)
    assert stored.regions["gene_level"][0] == 9999
    assert stored.regions["position_level"][0] == 9999
    assert stored.regions["start"][0] == 1440
    assert stored.regions["weekday_mask"][0] == 127
    assert stored.regions["weekday_trades_7"][0] == 1


def test_round_with_float_genes_and_sparse_weekdays_round_trips(tmp_path):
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
        row(
            (1, 1, 0, 1),
            start=570,
            end=600,
            close=630,
            mask=5,
            weekday_trades=(120, 50, 290),
            weekday_net=(50.0, 60.5, 112.0),
        )
    ]
    folder = tmp_path / "percent"
    lines = write_rows(folder, round_item, rows, weekdays=(1, 3, 5))
    stored = read_round(folder, round_item.key)
    arrays = stored.regions
    assert arrays["gene_amount"].dtype == np.float64
    assert arrays["gene_amount"][0] == 0.25
    assert arrays["gene_stop"][0] == 0.1
    assert arrays["gene_target"][0] == 0.5
    assert arrays["weekday_mask"][0] == 0b10001
    assert arrays["trades"][0] == 410
    assert stored.lines == lines


def test_missing_gene_metadata_is_corrupted(tmp_path):
    round_item = probe_round()
    folder = tmp_path / "no genes"
    write_rows(folder, round_item, sample_rows())
    regions_path, _ = round_paths(folder, round_item.key)
    con = duckdb.connect(":memory:")
    try:
        temporary = regions_path.with_suffix(".nogenes.parquet")
        metadata = (
            "{"
            f"{FORMAT_KEY}: '2', "
            f"{KIND_KEY}: 'regions', "
            f"{ROUND_KEY_META}: '{round_item.key}'"
            "}"
        )
        con.execute(
            "COPY (SELECT * FROM read_parquet(?)) TO ? "
            f"(FORMAT PARQUET, COMPRESSION ZSTD, KV_METADATA {metadata})",
            [str(regions_path), str(temporary)],
        )
        temporary.replace(regions_path)
    finally:
        con.close()
    with pytest.raises(SlabError) as info:
        read_round(folder, round_item.key)
    assert info.value.code == "round_file_corrupted"


@pytest.mark.parametrize("field,match", [("fr", "fr"), ("trades", "trades")])
def test_non_derivable_region_values_are_refused(tmp_path, field, match):
    round_item = probe_round()
    rows = [row((0, 0, 0, 0))]
    if field == "fr":
        rows[0]["fr"] = 3.5
    else:
        rows[0]["trades"] = 999
    writer = RoundWriter(tmp_path / f"not derivable {field}", round_item, WEEKDAYS)
    with pytest.raises(ValueError, match=match):
        writer.on_good_regions(chunk_from(round_item, rows))
