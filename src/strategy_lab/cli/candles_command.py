from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab import candles as candle_ops
from strategy_lab.config.load import load_config, model_for
from strategy_lab.errors import SlabError
from strategy_lab.platform.data_path import check_data_path, resolve_data_path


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
    result = candle_ops.import_candles_for(root, name, read_all=read_all)
    return {
        "instrument": result.instrument,
        **candle_ops.format_import_result(result),
    }


def list_command(root: Path) -> dict[str, Any]:
    payload = candle_ops.list_candles(root, data_path=_data_path(root))
    for item in payload["instruments"]:
        error = item["error"]
        item["error"] = None if error is None else error.code
    return payload


def verify_command(root: Path, name: str) -> dict[str, Any]:
    _check_instrument_name(name)
    result = candle_ops.verify_candles_for(root, name, data_path=_data_path(root))
    return {
        "status": "ok",
        "instrument": result.instrument,
        **candle_ops.format_verify_result(result),
    }


def delete_command(root: Path, name: str) -> dict[str, Any]:
    _check_instrument_name(name)
    result = candle_ops.delete_candles_for(root, name, data_path=_data_path(root))
    return candle_ops.format_delete_result(result)


def _check_instrument_name(name: str) -> None:
    model_for(f"instruments/{name}")


def _data_path(root: Path) -> Path:
    device_loaded = load_config(root, "device")
    data_value = device_loaded.fields["data_path"].value
    return check_data_path(resolve_data_path(root.absolute(), data_value))
