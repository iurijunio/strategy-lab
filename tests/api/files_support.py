import hashlib
import tempfile
from pathlib import Path

import duckdb

UPLOAD_HEADERS = {
    "X-Slab-Client": "1",
    "Content-Type": "application/vnd.apache.parquet",
}
DELETE_HEADERS = {"X-Slab-Client": "1"}
WRITE_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}
COLUMNS = [
    ("symbol", "VARCHAR"),
    ("ts", "TIMESTAMP"),
    ("open", "BIGINT"),
    ("high", "BIGINT"),
    ("low", "BIGINT"),
    ("close", "BIGINT"),
    ("volume", "BIGINT"),
]


def row(
    ts,
    symbol="WIN$N",
    open_=100000,
    high=None,
    low=None,
    close=None,
    volume=1,
):
    high = open_ + 5 if high is None else high
    low = open_ - 5 if low is None else low
    close = open_ if close is None else close
    return (symbol, ts, open_, high, low, close, volume)


def write_parquet(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    definitions = ", ".join(f'"{name}" {sql_type}' for name, sql_type in COLUMNS)
    columns = [[item[index] for item in rows] for index in range(len(COLUMNS))]
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        connection = duckdb.connect(":memory:", config={"temp_directory": temp})
        try:
            connection.execute(f"CREATE TABLE data ({definitions})")
            with connection.appender("data") as appender:
                for item in rows:
                    appender.append_row(*item)
            connection.sql("SELECT * FROM data").write_parquet(
                str(path), compression="zstd"
            )
        finally:
            connection.close()
    return path


def parquet_bytes(rows):
    with tempfile.TemporaryDirectory() as temp:
        path = write_parquet(Path(temp) / "upload.parquet", rows)
        return path.read_bytes()


def upload(client, name="data", rows=None, instrument="win", headers=None):
    if rows is None:
        from datetime import datetime

        rows = [row(datetime(2026, 12, 18, 9, 0))]
    return client.post(
        f"/api/v1/instruments/{instrument}/files",
        params={"name": name},
        content=parquet_bytes(rows),
        headers=UPLOAD_HEADERS if headers is None else headers,
    )


def snapshot(root):
    root = Path(root)
    if not root.exists():
        return {}
    result = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_file():
            result[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
        elif path.is_dir():
            result[relative] = "dir"
    return result


def source_snapshot(project):
    return snapshot(Path(project) / "data" / "source")


def leftovers(project):
    data = Path(project) / "data"
    if not data.exists():
        return []
    return sorted(path.name for path in data.glob(".upload-tmp-*"))


def assert_error(response, status, code, field=None):
    assert response.status_code == status, response.text
    payload = response.json()
    assert payload["code"] == code
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    if field is not None:
        assert payload.get("field") == field
    return payload


def assert_unchanged(project, before):
    assert source_snapshot(project) == before
    assert leftovers(project) == []
