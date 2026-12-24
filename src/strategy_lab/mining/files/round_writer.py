from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

import numpy as np

from strategy_lab.mining.files.round_files import (
    KIND_LINES,
    KIND_REGIONS,
    LINE_COLUMNS,
    TEMP_PREFIX,
    cast_columns,
    copy_to_parquet,
    prepare_round_folder,
    quote_columns,
    remove_if_present,
    round_metadata,
    round_paths,
    sql_identifier,
    stored_region_columns,
    sync_and_replace,
)
from strategy_lab.mining.files.round_parquet import (
    chunk_arrays,
    collect_parts,
    gene_metadata,
)
from trading_core.candles.duckdb_session import memory_connection


class RoundWriter:
    def __init__(self, folder, round_item, weekdays):
        self.folder = Path(folder)
        self.round_item = round_item
        self.weekdays = tuple(int(day) for day in weekdays)
        if not self.weekdays:
            raise ValueError("weekdays must not be empty")
        if len(set(self.weekdays)) != len(self.weekdays):
            raise ValueError("weekdays must not repeat")
        if any(day < 1 or day > 7 for day in self.weekdays):
            raise ValueError("weekdays must be between 1 and 7")
        self.columns = stored_region_columns(round_item)
        self.output_folder = prepare_round_folder(self.folder, round_item.key)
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
        path = self.output_folder / f"{TEMP_PREFIX}{self._identifier}-{label}"
        self._temps.add(path)
        return path

    def _close(self):
        self._stack.close()
        self._connection = None

    def on_good_regions(self, chunk):
        if self._closed:
            raise RuntimeError("round writer is closed")
        if chunk.size == 0:
            return
        arrays = chunk_arrays(self.round_item, self.weekdays, chunk)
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
                compression_level=None,
            )
        finally:
            connection.unregister(source)
        self._parts.append(part)
        self._rows += chunk.size

    def collect_batch(self):
        return collect_parts(self._connect(), self._parts, self.round_item, self._rows)

    def _empty_arrays(self, columns):
        return {
            column.name: np.empty(0, dtype=column.numpy_dtype) for column in columns
        }

    def _write_regions(self, target):
        connection = self._connect()
        metadata = round_metadata(
            self.round_item.key, KIND_REGIONS, gene_metadata(self.round_item)
        )
        if self._parts:
            connection.execute("SET threads = 1")
            connection.execute("SET preserve_insertion_order = true")
            query = f"SELECT {quote_columns(self.columns)} FROM read_parquet(?)"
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
            for member in line.members:
                arrays["line_index"][cursor] = line_index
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
