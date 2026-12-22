from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

import numpy as np

from strategy_lab.mining.planning.genes import WINDOW_START_GENE
from strategy_lab.mining.files.round_files import (
    KIND_LINES,
    KIND_REGIONS,
    LINE_COLUMNS,
    TEMP_PREFIX,
    cast_columns,
    copy_to_parquet,
    gene_sql_type,
    quote_columns,
    region_columns,
    remove_if_present,
    round_metadata,
    round_paths,
    sql_identifier,
    sync_and_replace,
)
from strategy_lab.mining.planning.time_value import minutes_value
from strategy_lab.mining.regions.region_batch import RegionBatch
from trading_core.candles.duckdb_session import memory_connection


class RoundWriter:
    def __init__(self, folder, round_item, weekdays):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.round_item = round_item
        self.weekdays = tuple(int(day) for day in weekdays)
        if not self.weekdays:
            raise ValueError("weekdays must not be empty")
        if len(set(self.weekdays)) != len(self.weekdays):
            raise ValueError("weekdays must not repeat")
        if any(day < 1 or day > 7 for day in self.weekdays):
            raise ValueError("weekdays must be between 1 and 7")
        self.columns = region_columns(round_item)
        self.regions_path, self.lines_path = round_paths(self.folder, round_item.key)
        self._identifier = uuid4().hex
        self._stack = ExitStack()
        self._connection = None
        self._parts = []
        self._temps = set()
        self._rows = 0
        self._closed = False

    def _connect(self):
        if self._connection is None:
            self._connection = self._stack.enter_context(memory_connection())
        return self._connection

    def _temp_path(self, label):
        path = self.folder / f"{TEMP_PREFIX}{self._identifier}-{label}"
        self._temps.add(path)
        return path

    def _close(self):
        self._stack.close()
        self._connection = None

    def _gene_table(self, gene):
        if gene.name == WINDOW_START_GENE:
            return np.asarray(
                [minutes_value(value) for value in gene.values], dtype=np.int64
            )
        if gene_sql_type(gene) == "BIGINT":
            return np.asarray(gene.values, dtype=np.int64)
        return np.asarray(gene.values, dtype=np.float64)

    def _chunk_arrays(self, chunk):
        count = chunk.size
        if chunk.genes.shape[1] != len(self.round_item.genes):
            raise ValueError("chunk genes do not match the round genes")
        if chunk.weekday_trades.shape[1] != len(self.weekdays):
            raise ValueError("chunk weekday columns do not match the round weekdays")
        weekday_trades = np.zeros((count, 7), dtype=np.int64)
        weekday_net = np.zeros((count, 7), dtype=np.float64)
        weekday_mask = np.zeros(count, dtype=np.int64)
        for slot, day in enumerate(self.weekdays):
            weekday_mask |= ((chunk.weekday_mask >> slot) & 1) << (day - 1)
            weekday_trades[:, day - 1] = chunk.weekday_trades[:, slot]
            weekday_net[:, day - 1] = chunk.weekday_net[:, slot]
        arrays = {
            "start": np.ascontiguousarray(chunk.start, dtype=np.int64),
            "end": np.ascontiguousarray(chunk.end, dtype=np.int64),
            "close": np.ascontiguousarray(chunk.close, dtype=np.int64),
            "weekday_mask": weekday_mask,
            "trades": np.ascontiguousarray(chunk.trades, dtype=np.int64),
            "net": np.ascontiguousarray(chunk.net, dtype=np.float64),
            "drawdown": np.ascontiguousarray(chunk.drawdown, dtype=np.float64),
            "fr": np.ascontiguousarray(chunk.fr, dtype=np.float64),
        }
        for day in range(1, 8):
            arrays[f"weekday_trades_{day}"] = np.ascontiguousarray(
                weekday_trades[:, day - 1]
            )
        for day in range(1, 8):
            arrays[f"weekday_net_{day}"] = np.ascontiguousarray(weekday_net[:, day - 1])
        for index, gene in enumerate(self.round_item.genes):
            positions = np.ascontiguousarray(chunk.genes[:, index], dtype=np.int64)
            table = self._gene_table(gene)
            arrays[f"gene_{gene.name}"] = np.ascontiguousarray(
                table[positions], dtype=table.dtype
            )
            arrays[f"position_{gene.name}"] = positions
        return arrays

    def on_good_regions(self, chunk):
        if self._closed:
            raise RuntimeError("round writer is closed")
        if chunk.size == 0:
            return
        arrays = self._chunk_arrays(chunk)
        if set(arrays) != {column.name for column in self.columns}:
            raise ValueError("chunk columns do not match the round columns")
        connection = self._connect()
        source = f"chunk_{len(self._parts)}"
        connection.register(source, arrays)
        query = f"SELECT {cast_columns(self.columns)} FROM {sql_identifier(source)}"
        part = self._temp_path(f"part-{len(self._parts):08d}.parquet")
        try:
            copy_to_parquet(
                connection,
                query,
                (),
                part,
                metadata=None,
                compression="UNCOMPRESSED",
            )
        finally:
            connection.unregister(source)
        self._parts.append(part)
        self._rows += chunk.size

    def collect_batch(self):
        gene_count = len(self.round_item.genes)
        if self._rows == 0:
            return RegionBatch(
                genes=np.empty((0, gene_count), dtype=np.int64),
                start=np.empty(0, dtype=np.int64),
                end=np.empty(0, dtype=np.int64),
                close=np.empty(0, dtype=np.int64),
                weekday_mask=np.empty(0, dtype=np.int64),
                trades=np.empty(0, dtype=np.int64),
                fr=np.empty(0, dtype=np.float64),
            )
        connection = self._connect()
        position_names = [f"position_{gene.name}" for gene in self.round_item.genes]
        selected = position_names + [
            "start",
            "end",
            "close",
            "weekday_mask",
            "trades",
            "fr",
        ]
        query = (
            f"SELECT {', '.join(sql_identifier(name) for name in selected)} "
            "FROM read_parquet(?, filename=true, file_row_number=true) "
            "ORDER BY filename, file_row_number"
        )
        raw = connection.execute(
            query, [[str(part) for part in self._parts]]
        ).fetchnumpy()
        genes = np.column_stack(
            [np.asarray(raw[name], dtype=np.int64) for name in position_names]
        )
        return RegionBatch(
            genes=np.ascontiguousarray(genes, dtype=np.int64),
            start=np.asarray(raw["start"], dtype=np.int64),
            end=np.asarray(raw["end"], dtype=np.int64),
            close=np.asarray(raw["close"], dtype=np.int64),
            weekday_mask=np.asarray(raw["weekday_mask"], dtype=np.int64),
            trades=np.asarray(raw["trades"], dtype=np.int64),
            fr=np.asarray(raw["fr"], dtype=np.float64),
        )

    def _empty_arrays(self, columns):
        return {
            column.name: np.empty(0, dtype=column.numpy_dtype) for column in columns
        }

    def _write_regions(self, target):
        connection = self._connect()
        metadata = round_metadata(self.round_item.key, KIND_REGIONS)
        if self._parts:
            query = (
                f"SELECT {quote_columns(self.columns)} "
                "FROM read_parquet(?, filename=true, file_row_number=true) "
                "ORDER BY filename, file_row_number"
            )
            copy_to_parquet(
                connection,
                query,
                [[str(part) for part in self._parts]],
                target,
                metadata=metadata,
            )
            return
        connection.register("empty_regions", self._empty_arrays(self.columns))
        query = f"SELECT {cast_columns(self.columns)} FROM empty_regions"
        try:
            copy_to_parquet(connection, query, (), target, metadata=metadata)
        finally:
            connection.unregister("empty_regions")

    def _line_arrays(self, lines):
        count = sum(len(line.members) for line in lines)
        arrays = {
            "line_index": np.empty(count, dtype=np.int64),
            "member_order": np.empty(count, dtype=np.int64),
            "member_index": np.empty(count, dtype=np.int64),
            "leader": np.empty(count, dtype=np.int64),
            "median_fr": np.empty(count, dtype=np.float64),
            "best_fr": np.empty(count, dtype=np.float64),
            "member_count": np.empty(count, dtype=np.int64),
            "good_marker": np.empty(count, dtype=np.bool_),
            "to_scan": np.empty(count, dtype=np.bool_),
            "reason": np.empty(count, dtype=object),
        }
        cursor = 0
        for line_index, line in enumerate(lines):
            for member_order, member in enumerate(line.members):
                arrays["line_index"][cursor] = line_index
                arrays["member_order"][cursor] = member_order
                arrays["member_index"][cursor] = member
                arrays["leader"][cursor] = line.leader
                arrays["median_fr"][cursor] = line.median_fr
                arrays["best_fr"][cursor] = line.best_fr
                arrays["member_count"][cursor] = line.member_count
                arrays["good_marker"][cursor] = line.good_marker
                arrays["to_scan"][cursor] = line.to_scan
                arrays["reason"][cursor] = line.reason
                cursor += 1
        if count == 0:
            arrays["reason"] = np.empty(0, dtype="U1")
        return arrays

    def _write_lines(self, target, lines):
        connection = self._connect()
        arrays = self._line_arrays(lines)
        connection.register("round_lines", arrays)
        query = f"SELECT {cast_columns(LINE_COLUMNS)} FROM round_lines"
        try:
            copy_to_parquet(
                connection,
                query,
                (),
                target,
                metadata=round_metadata(self.round_item.key, KIND_LINES),
            )
        finally:
            connection.unregister("round_lines")

    def _cleanup_parts(self):
        for part in self._parts:
            remove_if_present(part)
            self._temps.discard(part)
        self._parts = []

    def commit(self, lines):
        if self._closed:
            raise RuntimeError("round writer is closed")
        regions_temp = self._temp_path("regions.parquet")
        lines_temp = self._temp_path("lines.parquet")
        regions_replaced = False
        try:
            self._write_regions(regions_temp)
            self._write_lines(lines_temp, lines)
            remove_if_present(self.lines_path)
            sync_and_replace(regions_temp, self.regions_path)
            regions_replaced = True
            sync_and_replace(lines_temp, self.lines_path)
        except BaseException:
            remove_if_present(regions_temp)
            remove_if_present(lines_temp)
            if regions_replaced:
                remove_if_present(self.regions_path)
            self._cleanup_parts()
            self._close()
            self._closed = True
            raise
        self._cleanup_parts()
        self._temps.clear()
        self._close()
        self._closed = True

    def abort(self):
        if self._closed:
            return
        self._cleanup_parts()
        for path in list(self._temps):
            remove_if_present(path)
        self._temps.clear()
        self._close()
        self._closed = True
