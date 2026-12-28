from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from strategy_lab.config.instruments import instrument_names
from strategy_lab.config.load import load_config, model_for
from strategy_lab.config.lock import config_lock
from strategy_lab.errors import SlabError
from strategy_lab.importing import import_candles
from strategy_lab.importing.result import ImportResult
from strategy_lab.platform.data_path import (
    check_data_path,
    prepare_data_path,
    resolve_data_path,
)
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.candles.catalog import CatalogEntry
from strategy_lab.storage.candles.maintenance import (
    DeleteResult,
    VerifyResult,
    delete_candles,
    stored_entries,
    verify_candles,
)
from strategy_lab.storage.candles.reader import holdout_cut_for


def list_candles(root: Path, *, data_path: Path | None = None) -> dict[str, Any]:
    root = Path(root)
    path = _data_path(root) if data_path is None else Path(data_path)
    grouped: dict[str, list[CatalogEntry]] = {}
    catalog_error: SlabError | None = None
    try:
        entries = stored_entries(path)
    except SlabError as exc:
        entries = []
        catalog_error = exc
    for entry in entries:
        grouped.setdefault(entry.instrument, []).append(entry)
    names = sorted(set(instrument_names(root)) | set(grouped))
    items = [
        _list_item(root, path, name, grouped.get(name, []), catalog_error)
        for name in names
    ]
    return {"instruments": items}


def import_candles_for(
    root: Path,
    name: str,
    *,
    read_all: bool = False,
    now: datetime | None = None,
) -> ImportResult:
    root = Path(root)
    config_cm = config_lock(root)
    config_cm.__enter__()
    try:
        instrument, data_path, source_path = _import_inputs(root, name)
        lock_cm = file_lock(data_path / "import.lock")
        lock_cm.__enter__()
    finally:
        config_cm.__exit__(None, None, None)
    try:
        return import_candles(
            data_path,
            source_path,
            name,
            instrument,
            read_all=read_all,
            now=now,
            lock_held=True,
        )
    finally:
        lock_cm.__exit__(None, None, None)


def verify_candles_for(
    root: Path,
    name: str,
    *,
    data_path: Path | None = None,
) -> VerifyResult:
    root = Path(root)
    model_for(f"instruments/{name}")
    path = _data_path(root) if data_path is None else Path(data_path)
    return verify_candles(path, name)


def delete_candles_for(
    root: Path,
    name: str,
    *,
    data_path: Path | None = None,
) -> DeleteResult:
    root = Path(root)
    model_for(f"instruments/{name}")
    path = _data_path(root) if data_path is None else Path(data_path)
    return delete_candles(path, name)


def format_import_result(result: ImportResult) -> dict[str, Any]:
    return {
        "added": result.added,
        "corrected": result.corrected,
        "months_written": list(result.months_written),
        "total": result.total,
        "first_candle": format_timestamp(result.first_ts),
        "last_candle": format_timestamp(result.last_ts),
    }


def format_verify_result(result: VerifyResult) -> dict[str, Any]:
    return {
        "count": result.count,
        "months": result.months,
        "first_candle": format_timestamp(result.first_ts),
        "last_candle": format_timestamp(result.last_ts),
        "signature": result.signature,
    }


def format_delete_result(result: DeleteResult) -> dict[str, Any]:
    return {
        "instrument": result.instrument,
        "deleted_candles": result.deleted_candles,
        "deleted_months": result.deleted_months,
    }


def format_timestamp(micros: int | None) -> str | None:
    if micros is None:
        return None
    return _format_moment(np.datetime64(micros, "us"))


def format_cut(value: datetime) -> str:
    return _format_moment(np.datetime64(value, "us"))


def _format_moment(value: np.datetime64) -> str:
    return str(np.datetime_as_string(value, unit="s"))


def _import_inputs(root: Path, name: str):
    sheet_name = f"instruments/{name}"
    model_for(sheet_name)
    instrument = load_config(root, sheet_name).model
    import_loaded = load_config(root, "import")
    device_loaded = load_config(root, "device")
    base = root.absolute()
    source_value = import_loaded.fields["source_path"].value
    data_value = device_loaded.fields["data_path"].value
    data_path = prepare_data_path(resolve_data_path(base, data_value))
    source_path = resolve_data_path(base, source_value)
    return instrument, data_path, source_path


def _data_path(root: Path) -> Path:
    device_loaded = load_config(root, "device")
    data_value = device_loaded.fields["data_path"].value
    return check_data_path(resolve_data_path(Path(root).absolute(), data_value))


def _list_item(
    root: Path,
    data_path: Path,
    name: str,
    entries: list[CatalogEntry],
    catalog_error: SlabError | None = None,
) -> dict[str, Any]:
    count = sum(entry.candle_count for entry in entries)
    first_ts = min((entry.first_ts for entry in entries), default=None)
    last_ts = max((entry.last_ts for entry in entries), default=None)
    holdout_months = None
    cut = None
    error: SlabError | None = None
    try:
        loaded = load_config(root, f"instruments/{name}")
        holdout_months = loaded.model.holdout_months
    except SlabError as exc:
        error = exc
    if error is None and catalog_error is not None:
        error = catalog_error
    if error is None and entries:
        try:
            cut_value = holdout_cut_for(data_path, name, holdout_months)
        except SlabError as exc:
            error = exc
        else:
            cut = format_cut(cut_value)
    return {
        "instrument": name,
        "count": count,
        "first_candle": format_timestamp(first_ts),
        "last_candle": format_timestamp(last_ts),
        "holdout_months": holdout_months,
        "cut": cut,
        "error": error,
    }
