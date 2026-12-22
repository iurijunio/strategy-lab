from collections.abc import Iterator
from contextlib import contextmanager
from tempfile import TemporaryDirectory

import duckdb


@contextmanager
def memory_connection() -> Iterator[duckdb.DuckDBPyConnection]:
    with TemporaryDirectory(prefix="slab-duckdb-") as temp:
        connection = duckdb.connect(":memory:", config={"temp_directory": temp})
        try:
            yield connection
        finally:
            connection.close()
