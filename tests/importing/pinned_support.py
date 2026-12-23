from datetime import datetime, timezone

from strategy_lab.importing import import_candles
from strategy_lab.storage.candles.pins import pin_task_candles
from strategy_lab.storage.queue.tasks import create_task

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def short_instrument(instrument):
    return instrument.model_copy(update={"holdout_months": 1})


def write_window(source, instrument, *, jan_volume=1, extra=()):
    symbol = instrument.source_symbol
    rows = [
        source.row(datetime(2026, 1, 5, 9, 0), volume=jan_volume, symbol=symbol),
        source.row(datetime(2026, 2, 15, 9, 0), volume=1, symbol=symbol),
        *extra,
    ]
    source.write(instrument, 2026, rows)
    return rows


def setup_pinned(source, data_path, instrument):
    inst = short_instrument(instrument)
    write_window(source, inst)
    import_candles(data_path, source.root, "alpha", inst, now=NOW)
    task = create_task(data_path, "search", "strategy", "alpha")
    pinned = pin_task_candles(data_path, task.id, inst.holdout_months)
    return inst, task, pinned
