from collections.abc import Iterator
from contextlib import contextmanager
from tempfile import TemporaryDirectory

import duckdb

DUCKDB_TEMP_PREFIX = "slab-duckdb-"


@contextmanager
def memory_connection() -> Iterator[duckdb.DuckDBPyConnection]:
    with TemporaryDirectory(prefix=DUCKDB_TEMP_PREFIX) as temp:
        connection = duckdb.connect(":memory:", config={"temp_directory": temp})
        try:
            yield connection
        finally:
            connection.close()
