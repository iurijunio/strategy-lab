import numpy as np

from strategy_lab.mining.files.round_files import (
    INTEGER_SQL,
    POSITION_MAX,
    TRADES_MAX,
    WEEKDAY_MASK_MAX,
    check_int_range,
    derived_fr,
    gene_sql_type,
    region_problem,
    sql_identifier,
)
from strategy_lab.mining.planning.genes import WINDOW_START_GENE
from strategy_lab.mining.planning.time_value import minutes_value
from strategy_lab.mining.regions.region_batch import RegionBatch, empty_batch


def gene_table(gene):
    if gene.name == WINDOW_START_GENE:
        return np.asarray(
            [minutes_value(value) for value in gene.values], dtype=np.int64
        )
    if gene_sql_type(gene) == INTEGER_SQL:
        return np.asarray(gene.values, dtype=np.int64)
    return np.asarray(gene.values, dtype=np.float64)


def gene_metadata(round_item):
    metadata = []
    for gene in round_item.genes:
        table = gene_table(gene)
        dtype = "int64" if table.dtype == np.int64 else "float64"
        metadata.append({"name": gene.name, "dtype": dtype, "values": table.tolist()})
    return metadata


def chunk_arrays(round_item, weekdays, chunk):
    count = chunk.size
    if chunk.genes.shape[1] != len(round_item.genes):
        raise ValueError("chunk genes do not match the round genes")
    if chunk.weekday_trades.shape[1] != len(weekdays):
        raise ValueError("chunk weekday columns do not match the round weekdays")
    check_int_range("weekday_mask", chunk.weekday_mask, (1 << len(weekdays)) - 1)
    check_int_range("weekday_trades", chunk.weekday_trades, TRADES_MAX)
    trades = np.zeros(count, dtype=np.int64)
    for slot in range(len(weekdays)):
        included = ((chunk.weekday_mask >> slot) & 1).astype(np.bool_)
        values = np.asarray(chunk.weekday_trades[:, slot], dtype=np.int64)
        trades += np.where(included, values, 0)
    if not np.array_equal(trades, np.asarray(chunk.trades, dtype=np.int64)):
        raise ValueError(
            "trades must equal the sum of weekday_trades for the selected days"
        )
    start = np.ascontiguousarray(chunk.start, dtype=np.int64)
    end = np.ascontiguousarray(chunk.end, dtype=np.int64)
    close = np.ascontiguousarray(chunk.close, dtype=np.int64)
    net = np.ascontiguousarray(chunk.net, dtype=np.float64)
    drawdown = np.ascontiguousarray(chunk.drawdown, dtype=np.float64)
    weekday_net_values = np.ascontiguousarray(chunk.weekday_net, dtype=np.float64)
    derived = derived_fr(net, drawdown)
    fr = np.ascontiguousarray(chunk.fr, dtype=np.float64)
    problem = region_problem(
        start,
        end,
        close,
        net,
        drawdown,
        derived,
        (("weekday_net", weekday_net_values),),
    )
    if problem is not None:
        raise ValueError(f"region chunk {problem}")
    if not np.array_equal(fr.view(np.int64), derived.view(np.int64)):
        raise ValueError("fr must equal net divided by drawdown")
    weekday_trades = np.zeros((count, 7), dtype=np.int64)
    weekday_net = np.zeros((count, 7), dtype=np.float64)
    weekday_mask = np.zeros(count, dtype=np.int64)
    for slot, day in enumerate(weekdays):
        weekday_mask |= ((chunk.weekday_mask >> slot) & 1) << (day - 1)
        weekday_trades[:, day - 1] = chunk.weekday_trades[:, slot]
        weekday_net[:, day - 1] = chunk.weekday_net[:, slot]
    check_int_range("weekday_mask", weekday_mask, WEEKDAY_MASK_MAX)
    arrays = {
        "start": start,
        "end": end,
        "close": close,
        "weekday_mask": weekday_mask,
        "net": net,
        "drawdown": drawdown,
    }
    for day in range(1, 8):
        arrays[f"weekday_trades_{day}"] = np.ascontiguousarray(
            weekday_trades[:, day - 1]
        )
    for day in range(1, 8):
        arrays[f"weekday_net_{day}"] = np.ascontiguousarray(weekday_net[:, day - 1])
    for index, gene in enumerate(round_item.genes):
        positions = np.ascontiguousarray(chunk.genes[:, index], dtype=np.int64)
        limit = min(POSITION_MAX, len(gene.values) - 1)
        check_int_range(f"position_{gene.name}", positions, limit)
        arrays[f"position_{gene.name}"] = positions
    return arrays


def collect_parts(connection, parts, round_item, total_rows):
    gene_count = len(round_item.genes)
    if total_rows == 0:
        return empty_batch(gene_count)
    position_names = [f"position_{gene.name}" for gene in round_item.genes]
    derived_names = [
        "start",
        "end",
        "close",
        "weekday_mask",
        "net",
        "drawdown",
    ] + [f"weekday_trades_{day}" for day in range(1, 8)]
    selected = position_names + derived_names
    query = (
        f"SELECT {', '.join(sql_identifier(name) for name in selected)} "
        "FROM read_parquet(?, file_row_number=true) ORDER BY file_row_number"
    )
    genes = np.empty((total_rows, len(position_names)), dtype=np.int64)
    integer_names = ("start", "end", "close", "weekday_mask", "trades")
    arrays = {name: np.empty(total_rows, dtype=np.int64) for name in integer_names}
    arrays["fr"] = np.empty(total_rows, dtype=np.float64)
    offset = 0
    for part in parts:
        raw = connection.execute(query, [str(part)]).fetchnumpy()
        count = len(raw[selected[0]])
        end = offset + count
        if end > total_rows:
            raise ValueError("round parts contain more rows than expected")
        for index, name in enumerate(position_names):
            genes[offset:end, index] = raw[name]
        for name in ("start", "end", "close", "weekday_mask"):
            arrays[name][offset:end] = raw[name]
        mask = np.asarray(raw["weekday_mask"], dtype=np.int64)
        trades = np.zeros(count, dtype=np.int64)
        for day in range(1, 8):
            included = ((mask >> (day - 1)) & 1).astype(np.bool_)
            values = np.asarray(raw[f"weekday_trades_{day}"], dtype=np.int64)
            trades += np.where(included, values, 0)
        arrays["trades"][offset:end] = trades
        net = np.asarray(raw["net"], dtype=np.float64)
        drawdown = np.asarray(raw["drawdown"], dtype=np.float64)
        arrays["fr"][offset:end] = derived_fr(net, drawdown)
        offset = end
    if offset != total_rows:
        raise ValueError("round parts contain fewer rows than expected")
    return RegionBatch(
        genes=genes,
        start=arrays["start"],
        end=arrays["end"],
        close=arrays["close"],
        weekday_mask=arrays["weekday_mask"],
        trades=arrays["trades"],
        fr=arrays["fr"],
    )
