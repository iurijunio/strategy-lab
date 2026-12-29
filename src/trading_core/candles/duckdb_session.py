from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

DUCKDB_TEMP_PREFIX = "slab-duckdb-"


def open_memory(temp_directory: str) -> duckdb.DuckDBPyConnection:
    config = {"temp_directory": temp_directory, "async_threads": 1}
    return duckdb.connect(":memory:", config=config)


def open_file(database_path: Path, temp_directory: str) -> duckdb.DuckDBPyConnection:
    config = {"temp_directory": temp_directory, "async_threads": 1}
    return duckdb.connect(str(database_path), config=config)


@contextmanager
def memory_connection() -> Iterator[duckdb.DuckDBPyConnection]:
    with TemporaryDirectory(prefix=DUCKDB_TEMP_PREFIX) as temp:
        connection = open_memory(temp)
        try:
            yield connection
        finally:
            connection.close()
