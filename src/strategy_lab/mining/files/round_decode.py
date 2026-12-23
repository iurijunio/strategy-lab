import json

import duckdb
import numpy as np

from strategy_lab.errors import SlabError
from strategy_lab.mining.files.round_files import (
    FIXED_STORED_REGION_COLUMNS,
    FORMAT_KEY,
    FORMAT_VERSION,
    GENES_KEY,
    KIND_KEY,
    LINE_COLUMNS,
    ROUND_KEY_META,
    SMALLINT_SQL,
    TRADES_MAX,
    WEEKDAY_MASK_MAX,
    derived_fr,
    region_problem,
    sql_identifier,
)

CORRUPTED_HINT = "Delete the round files and run the round again."
NOT_FOUND_HINT = "Run the round again to store its files."
VERSION_HINT = "Use the program version that wrote the round."


def missing(path, label):
    return SlabError(
        "round_file_not_found",
        f"Stored {label} file not found: '{path}'.",
        NOT_FOUND_HINT,
        file=str(path),
    )


def corrupted(path, reason):
    return SlabError(
        "round_file_corrupted",
        f"Stored round file '{path}' {reason}.",
        CORRUPTED_HINT,
        file=str(path),
    )


def unsupported(path, version):
    return SlabError(
        "round_format_unsupported",
        f"Stored round file '{path}' uses format version {version}, "
        f"expected {FORMAT_VERSION}.",
        VERSION_HINT,
        file=str(path),
    )


def decode(value):
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


def metadata(connection, path, kind, round_key):
    try:
        rows = connection.execute(
            "SELECT key, value FROM parquet_kv_metadata(?)", [str(path)]
        ).fetchall()
    except (duckdb.Error, OSError) as exc:
        raise corrupted(path, f"cannot be read: {exc}") from None
    values = {}
    try:
        for key, value in rows:
            values[decode(key)] = decode(value)
    except UnicodeDecodeError:
        raise corrupted(path, "has invalid metadata text") from None
    if FORMAT_KEY not in values or KIND_KEY not in values:
        raise corrupted(path, "is not a stored round file")
    try:
        version = int(values[FORMAT_KEY])
    except ValueError:
        raise corrupted(path, "has an invalid format version") from None
    if version != FORMAT_VERSION:
        raise unsupported(path, values[FORMAT_KEY])
    if values[KIND_KEY] != kind:
        raise corrupted(path, f"is not a stored {kind} file")
    if values.get(ROUND_KEY_META) != round_key:
        raise corrupted(path, "belongs to another round")
    return version, values


def relation_schema(connection, path):
    try:
        relation = connection.read_parquet(str(path))
    except (duckdb.Error, OSError) as exc:
        raise corrupted(path, f"cannot be read: {exc}") from None
    try:
        columns = tuple(str(name) for name in relation.columns)
        types = tuple(str(item) for item in relation.types)
    finally:
        relation.close()
    return columns, types


def read_table(connection, path, columns, order_by):
    selected = ", ".join(sql_identifier(name) for name in columns)
    try:
        raw = connection.execute(
            f"SELECT {selected} FROM read_parquet(?, filename=true, "
            f"file_row_number=true) ORDER BY {order_by}",
            [str(path)],
        ).fetchnumpy()
    except (duckdb.Error, OSError) as exc:
        raise corrupted(path, f"cannot be read: {exc}") from None
    return raw


def plain_array(path, raw, name):
    data = raw[name]
    if np.ma.isMaskedArray(data):
        mask = np.ma.getmaskarray(data)
        if np.any(mask):
            raise corrupted(path, f"has null values in '{name}'")
        return np.asarray(data.filled(None))
    return np.asarray(data)


def parse_genes(path, metadata_values):
    text = metadata_values.get(GENES_KEY)
    if text is None:
        raise corrupted(path, "has no gene metadata")
    try:
        items = json.loads(text)
    except (ValueError, RecursionError):
        raise corrupted(path, "has invalid gene metadata") from None
    if not isinstance(items, list):
        raise corrupted(path, "has invalid gene metadata")
    genes = []
    names = set()
    for item in items:
        if not isinstance(item, dict):
            raise corrupted(path, "has invalid gene metadata")
        name = item.get("name")
        dtype = item.get("dtype")
        values = item.get("values")
        valid = (
            isinstance(name, str)
            and name
            and name not in names
            and dtype in ("int64", "float64")
            and isinstance(values, list)
            and values
        )
        if not valid:
            raise corrupted(path, "has invalid gene metadata")
        names.add(name)
        try:
            target = np.float64 if dtype == "float64" else np.int64
            table = np.asarray(values, dtype=target)
        except (TypeError, ValueError, OverflowError):
            raise corrupted(path, "has invalid gene metadata") from None
        genes.append((name, table))
    return genes


def region_schema(path, columns, types, genes):
    expected = {column.name: column.sql_type for column in FIXED_STORED_REGION_COLUMNS}
    found = dict(zip(columns, types))
    if len(found) != len(columns):
        raise corrupted(path, "has repeated columns")
    for name, sql_type in expected.items():
        if found.get(name) != sql_type:
            raise corrupted(path, f"has a wrong or missing column '{name}'")
    gene_names = {name for name, _ in genes}
    expected_positions = {f"position_{name}" for name in gene_names}
    found_positions = {name for name in found if name not in expected}
    if found_positions != expected_positions:
        raise corrupted(path, "has unmatched gene and position columns")
    for name in found_positions:
        if found[name] != SMALLINT_SQL:
            raise corrupted(path, f"has a wrong type for '{name}'")
    return found


def line_schema(path, columns, types):
    expected = {column.name: column.sql_type for column in LINE_COLUMNS}
    if set(columns) != set(expected):
        raise corrupted(path, "has wrong or missing columns")
    for name, sql_type in zip(columns, types):
        if expected.get(name) != sql_type:
            raise corrupted(path, f"has a wrong type for '{name}'")


def read_regions(connection, path, round_key):
    version, metadata_values = metadata(connection, path, "regions", round_key)
    genes = parse_genes(path, metadata_values)
    columns, types = relation_schema(connection, path)
    region_schema(path, columns, types, genes)
    raw = read_table(connection, path, columns, "file_row_number")
    start = np.ascontiguousarray(plain_array(path, raw, "start"), dtype=np.int64)
    end = np.ascontiguousarray(plain_array(path, raw, "end"), dtype=np.int64)
    close = np.ascontiguousarray(plain_array(path, raw, "close"), dtype=np.int64)
    mask = np.ascontiguousarray(plain_array(path, raw, "weekday_mask"), dtype=np.int64)
    if mask.size and (mask.min() < 0 or mask.max() > WEEKDAY_MASK_MAX):
        raise corrupted(path, "has out of range values in 'weekday_mask'")
    net = np.ascontiguousarray(plain_array(path, raw, "net"), dtype=np.float64)
    drawdown = np.ascontiguousarray(
        plain_array(path, raw, "drawdown"), dtype=np.float64
    )
    weekday_trades = {}
    for day in range(1, 8):
        values = np.ascontiguousarray(
            plain_array(path, raw, f"weekday_trades_{day}"), dtype=np.int64
        )
        if values.size and (values.min() < 0 or values.max() > TRADES_MAX):
            raise corrupted(path, f"has out of range values in 'weekday_trades_{day}'")
        weekday_trades[day] = values
    weekday_net = {}
    for day in range(1, 8):
        weekday_net[day] = np.ascontiguousarray(
            plain_array(path, raw, f"weekday_net_{day}"), dtype=np.float64
        )
    trades = np.zeros(start.shape[0], dtype=np.int64)
    for day in range(1, 8):
        included = ((mask >> (day - 1)) & 1).astype(np.bool_)
        trades += np.where(included, weekday_trades[day], 0)
    fr = derived_fr(net, drawdown)
    problem = region_problem(
        start,
        end,
        close,
        net,
        drawdown,
        fr,
        tuple((f"weekday_net_{day}", weekday_net[day]) for day in range(1, 8)),
    )
    if problem is not None:
        raise corrupted(path, problem)
    regions = {
        "start": start,
        "end": end,
        "close": close,
        "weekday_mask": mask,
        "trades": trades,
        "net": net,
        "drawdown": drawdown,
        "fr": fr,
    }
    for day in range(1, 8):
        regions[f"weekday_trades_{day}"] = weekday_trades[day]
    for day in range(1, 8):
        regions[f"weekday_net_{day}"] = weekday_net[day]
    for name, table in genes:
        positions = np.ascontiguousarray(
            plain_array(path, raw, f"position_{name}"), dtype=np.int64
        )
        if positions.size and (positions.min() < 0 or positions.max() >= table.size):
            raise corrupted(path, f"has out of range positions in 'position_{name}'")
        regions[f"gene_{name}"] = np.ascontiguousarray(table[positions])
        regions[f"position_{name}"] = positions
    return version, tuple(regions), regions
