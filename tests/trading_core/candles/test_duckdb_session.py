import psutil

from trading_core.candles.duckdb_session import memory_connection


def test_connection_opens_no_idle_threads_beyond_the_cores():
    process = psutil.Process()
    before = process.num_threads()
    with memory_connection() as connection:
        assert connection.execute("SELECT 1").fetchone() == (1,)
        opened = process.num_threads() - before
    assert opened <= psutil.cpu_count()
