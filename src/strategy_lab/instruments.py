from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from strategy_lab.config.create import build_strategy_candidate
from strategy_lab.config.files import atomic_write, delete_file
from strategy_lab.config.instruments import (
    factory_path,
    instrument_exists,
    instrument_file_exists,
    instrument_in_use,
    instrument_is_factory,
    instrument_names,
    instrument_not_found,
    is_valid_instrument_name,
    require_new_instrument_name,
    require_origin_instrument_name,
)
from strategy_lab.config.load import load_config, load_factory_model
from strategy_lab.config.lock import config_lock
from strategy_lab.config.paths import user_path
from strategy_lab.config.read import read_config_file
from strategy_lab.config.strategies import (
    strategy_config_name,
    strategy_config_names,
)
from strategy_lab.config.validate import validate_config, validate_user_data
from strategy_lab.errors import SlabError
from strategy_lab.platform.data_path import resolve_data_path
from strategy_lab.storage.database import DATABASE_FILENAME
from strategy_lab.storage.queue.task_refs import task_ids_for_instrument

CREATE_WARNING = (
    "Ranges in points were copied from the origin instrument; "
    "review the values for the new instrument."
)


def list_instruments(root: Path) -> dict[str, Any]:
    names = instrument_names(root)
    strategy_error = _strategy_error(root)
    try:
        data_path = _resolve_data_path(root)
        data_error = None
    except SlabError as exc:
        data_path = None
        data_error = exc.code
    items = []
    for name in names:
        config_name = f"instruments/{name}"
        origin = "factory" if factory_path(root, config_name).is_file() else "user"
        item: dict[str, Any] = {
            "instrument": name,
            "origin": origin,
            "searches": [],
            "error": None,
        }
        try:
            load_config(root, config_name)
        except SlabError as exc:
            item["error"] = exc.code
        else:
            item["error"] = strategy_error
        if data_path is None:
            item["error"] = item["error"] or data_error
        else:
            try:
                item["searches"] = _search_ids(data_path, name)
            except SlabError as exc:
                item["error"] = item["error"] or exc.code
        items.append(item)
    return {"instruments": items}


def create_instrument(
    root: Path,
    instrument: str,
    sheet: Mapping[str, Any],
    ranges_from: str,
) -> dict[str, Any]:
    require_new_instrument_name(instrument)
    require_origin_instrument_name(ranges_from)
    if not isinstance(sheet, Mapping):
        raise SlabError(
            "usage_error",
            "Field 'sheet' must be an object.",
            "Send every instrument sheet field.",
            field="sheet",
        )
    data = deepcopy(dict(sheet))
    _prepare_create(root, instrument, data, ranges_from)
    with config_lock(root):
        targets, changed = _prepare_create(root, instrument, data, ranges_from)
        _write_all(targets)
    return {
        "instrument": instrument,
        "origin": "user",
        "strategies": changed,
        "warnings": [CREATE_WARNING],
    }


def delete_instrument(root: Path, instrument: str) -> dict[str, Any]:
    if not isinstance(instrument, str) or not is_valid_instrument_name(instrument):
        raise instrument_not_found(f"instruments/{instrument}")
    config_name = f"instruments/{instrument}"
    if not instrument_file_exists(root, config_name):
        raise instrument_not_found(config_name)
    if factory_path(root, config_name).is_file():
        raise instrument_is_factory(instrument)
    data_path = _resolve_data_path(root)
    searches = _search_ids(data_path, instrument)
    if searches:
        raise instrument_in_use(instrument, searches)
    with config_lock(root):
        if not instrument_file_exists(root, config_name):
            raise instrument_not_found(config_name)
        if factory_path(root, config_name).is_file():
            raise instrument_is_factory(instrument)
        searches = _search_ids(data_path, instrument)
        if searches:
            raise instrument_in_use(instrument, searches)
        deleted_candles, deleted_months = _remove_candles(data_path, instrument)
        changed = _remove_strategy_ranges(root, instrument)
        _remove_uploaded_files(root, data_path, instrument)
        _remove_import_day(data_path, instrument)
        _delete_sheet(root, instrument)
    return {
        "instrument": instrument,
        "deleted_candles": deleted_candles,
        "deleted_months": deleted_months,
        "strategies": changed,
        "sheet_deleted": True,
    }


def _prepare_create(
    root: Path,
    instrument: str,
    sheet_data: dict[str, Any],
    ranges_from: str,
) -> tuple[list[tuple[Path, Mapping[str, Any], str]], list[str]]:
    config_name = f"instruments/{instrument}"
    user_label = f"configs/{config_name}.json"
    if instrument_file_exists(root, config_name):
        raise instrument_exists(instrument, user_label)
    model = validate_config(config_name, sheet_data, file=user_label)
    _ensure_source_folder_free(root, instrument, model.source_folder, user_label)
    if not instrument_file_exists(root, f"instruments/{ranges_from}"):
        raise instrument_not_found(f"instruments/{ranges_from}")
    targets: list[tuple[Path, Mapping[str, Any], str]] = []
    changed: list[str] = []
    for strategy in strategy_config_names(root):
        config = strategy_config_name(strategy)
        built = build_strategy_candidate(
            root,
            config,
            instrument,
            ranges_from,
            skip_missing_origin=True,
        )
        if built is None:
            continue
        candidate, label = built
        targets.append((user_path(root, config), candidate, label))
        changed.append(config)
    targets.append((user_path(root, config_name), sheet_data, user_label))
    return targets, changed


def _write_all(targets: list[tuple[Path, Mapping[str, Any], str]]) -> None:
    previous = []
    for path, _, label in targets:
        old = path.read_bytes() if path.exists() else None
        previous.append((path, old, label))
    written = []
    try:
        for (path, data, label), (_, old, _) in zip(targets, previous):
            atomic_write(path, data, file=label)
            written.append((path, old, label))
    except BaseException:
        for path, old, label in reversed(written):
            try:
                if old is None:
                    delete_file(path, file=label)
                else:
                    path.write_bytes(old)
            except Exception:
                pass
        raise


def _ensure_source_folder_free(
    root: Path, instrument: str, source_folder: str, file: str
) -> None:
    target = source_folder.casefold()
    for other in instrument_names(root):
        if other == instrument:
            continue
        try:
            loaded = load_config(root, f"instruments/{other}")
        except SlabError:
            continue
        folder = getattr(loaded.model, "source_folder", None)
        if isinstance(folder, str) and folder.casefold() == target:
            raise SlabError(
                "config_invalid_value",
                f"Source folder is already used by instrument '{other}'.",
                "Use a different source_folder for the new instrument.",
                file=file,
                field="source_folder",
            )


def _remove_candles(data_path: Path, instrument: str) -> tuple[int, int]:
    from strategy_lab.storage.candles.maintenance import delete_candles

    try:
        result = delete_candles(data_path, instrument)
    except SlabError as exc:
        if exc.code == "candles_not_found":
            return 0, 0
        raise
    return result.deleted_candles, result.deleted_months


def _remove_import_day(data_path: Path, instrument: str) -> None:
    from strategy_lab.jobs.prepare.import_guard import remove_import_day

    remove_import_day(data_path, instrument)


def _remove_strategy_ranges(root: Path, instrument: str) -> list[str]:
    changed = []
    for strategy in strategy_config_names(root):
        config_name = strategy_config_name(strategy)
        path = user_path(root, config_name)
        if not path.is_file():
            continue
        label = f"configs/{config_name}.json"
        data = read_config_file(path, file=label, missing_ok=True)
        if not data:
            continue
        instruments = data.get("instruments")
        if not isinstance(instruments, dict) or instrument not in instruments:
            continue
        del instruments[instrument]
        if not instruments:
            data.pop("instruments", None)
        if data:
            factory_model = load_factory_model(root, config_name)
            validate_user_data(config_name, factory_model, data, file=label)
            atomic_write(path, data, file=label)
        else:
            delete_file(path, file=label)
        changed.append(config_name)
    return changed


def _delete_sheet(root: Path, instrument: str) -> None:
    config_name = f"instruments/{instrument}"
    delete_file(user_path(root, config_name), file=f"configs/{config_name}.json")


def _search_ids(data_path: Path, instrument: str) -> list[int]:
    if not (data_path / DATABASE_FILENAME).is_file():
        return []
    return task_ids_for_instrument(data_path, instrument)


def _resolve_data_path(root: Path) -> Path:
    device = load_config(root, "device").model
    return resolve_data_path(Path(root).absolute(), device.data_path)


def _remove_uploaded_files(root: Path, data_path: Path, instrument: str) -> None:
    from strategy_lab import uploads

    try:
        loaded = load_config(root, f"instruments/{instrument}")
    except SlabError:
        return
    folder = getattr(loaded.model, "source_folder", None)
    if not isinstance(folder, str):
        return
    if _source_folder_shared(root, instrument, folder):
        return
    uploads.delete_instrument_uploads(root, data_path, folder)


def _source_folder_shared(root: Path, instrument: str, folder: str) -> bool:
    target = folder.casefold()
    for other in instrument_names(root):
        if other == instrument:
            continue
        try:
            loaded = load_config(root, f"instruments/{other}")
        except SlabError:
            return True
        other_folder = getattr(loaded.model, "source_folder", None)
        if isinstance(other_folder, str) and other_folder.casefold() == target:
            return True
    return False


def _strategy_error(root: Path) -> str | None:
    try:
        for strategy in strategy_config_names(root):
            load_config(root, strategy_config_name(strategy))
    except SlabError as exc:
        return exc.code
    return None
