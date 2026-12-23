from argparse import Namespace
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from strategy_lab.config.instruments import instrument_names
from strategy_lab.config.load import load_config, model_for
from strategy_lab.errors import SlabError
from strategy_lab.importing import import_candles
from strategy_lab.platform.data_path import (
    check_data_path,
    prepare_data_path,
    resolve_data_path,
)
from strategy_lab.storage.candles.reader import holdout_cut_for
from strategy_lab.storage.candles.maintenance import (
    delete_candles,
    stored_entries,
    verify_candles,
)
from strategy_lab.storage.candles.catalog import CatalogEntry


def run_candles(args: Namespace, root: Path) -> dict[str, Any]:
    action = args.candles_command
    if action == "import":
        return import_command(root, args.instrument, getattr(args, "read_all", False))
    if action == "list":
        return list_command(root)
    if action == "verify":
        return verify_command(root, args.instrument)
    if action == "delete":
        return delete_command(root, args.instrument)
    raise SlabError(
        "usage_error",
        f"Unknown candles command '{action}'.",
        "Run 'slab candles --help' for available commands.",
    )


def import_command(root: Path, name: str, read_all: bool) -> dict[str, Any]:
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
    result = import_candles(
        data_path,
        source_path,
        name,
        instrument,
        read_all=read_all,
    )
    return {
        "instrument": result.instrument,
        "added": result.added,
        "corrected": result.corrected,
        "months_written": list(result.months_written),
        "total": result.total,
        "first_candle": _format_timestamp(result.first_ts),
        "last_candle": _format_timestamp(result.last_ts),
    }


def list_command(root: Path) -> dict[str, Any]:
    data_path = _data_path(root)
    grouped: dict[str, list[CatalogEntry]] = {}
    for entry in stored_entries(data_path):
        grouped.setdefault(entry.instrument, []).append(entry)
    names = sorted(set(instrument_names(root)) | set(grouped))
    items = [_list_item(root, data_path, name, grouped.get(name, [])) for name in names]
    return {"instruments": items}


def verify_command(root: Path, name: str) -> dict[str, Any]:
    _check_instrument_name(name)
    result = verify_candles(_data_path(root), name)
    return {
        "status": "ok",
        "instrument": result.instrument,
        "count": result.count,
        "months": result.months,
        "first_candle": _format_timestamp(result.first_ts),
        "last_candle": _format_timestamp(result.last_ts),
        "signature": result.signature,
    }


def delete_command(root: Path, name: str) -> dict[str, Any]:
    _check_instrument_name(name)
    result = delete_candles(_data_path(root), name)
    return {
        "instrument": result.instrument,
        "deleted_candles": result.deleted_candles,
        "deleted_months": result.deleted_months,
    }


def _check_instrument_name(name: str) -> None:
    model_for(f"instruments/{name}")


def _data_path(root: Path) -> Path:
    device_loaded = load_config(root, "device")
    data_value = device_loaded.fields["data_path"].value
    return check_data_path(resolve_data_path(root.absolute(), data_value))


def _list_item(
    root: Path,
    data_path: Path,
    name: str,
    entries: list[CatalogEntry],
) -> dict[str, Any]:
    count = sum(entry.candle_count for entry in entries)
    first_ts = min((entry.first_ts for entry in entries), default=None)
    last_ts = max((entry.last_ts for entry in entries), default=None)
    holdout_months = None
    cut = None
    error = None
    try:
        loaded = load_config(root, f"instruments/{name}")
        holdout_months = loaded.model.holdout_months
    except SlabError as exc:
        error = exc.code
    if error is None and entries:
        try:
            cut_value = holdout_cut_for(data_path, name, holdout_months)
        except SlabError as exc:
            error = exc.code
        else:
            cut = _format_cut(cut_value)
    return {
        "instrument": name,
        "count": count,
        "first_candle": _format_timestamp(first_ts),
        "last_candle": _format_timestamp(last_ts),
        "holdout_months": holdout_months,
        "cut": cut,
        "error": error,
    }


def _format_timestamp(micros: int | None) -> str | None:
    if micros is None:
        return None
    return _format_moment(np.datetime64(micros, "us"))


def _format_cut(value: datetime) -> str:
    return _format_moment(np.datetime64(value, "us"))


def _format_moment(value: np.datetime64) -> str:
    return str(np.datetime_as_string(value, unit="s"))
