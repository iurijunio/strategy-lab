from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from strategy_lab.config.files import atomic_write, read_user
from strategy_lab.config.instruments import (
    instrument_file_exists,
    instrument_not_found,
    is_valid_instrument_name,
)
from strategy_lab.config.load import (
    LoadedConfig,
    load_config,
    load_factory_model,
)
from strategy_lab.config.lock import config_lock
from strategy_lab.config.paths import user_path
from strategy_lab.config.selection import model_for
from strategy_lab.config.strategies import is_strategy_config
from strategy_lab.config.validate import validate_user_data
from strategy_lab.errors import SlabError


def build_strategy_candidate(
    root: Path,
    name: str,
    instrument: str,
    origin: str,
    *,
    skip_missing_origin: bool = False,
) -> tuple[dict[str, Any], str] | None:
    user_label = f"configs/{name}.json"
    if not is_strategy_config(name):
        raise _not_strategy(name, user_label)
    if not is_valid_instrument_name(instrument):
        raise SlabError(
            "config_invalid_value",
            f"Invalid instrument name '{instrument}'.",
            "Use lowercase letters, digits and underscore.",
            file=user_label,
            field=f"instruments.{instrument}",
        )
    model_for(name)
    loaded = load_config(root, name)
    factory_model = load_factory_model(root, name)
    user_data = read_user(root, name, user_label)
    model = loaded.model
    if instrument in model.instruments:
        source = (
            user_label
            if isinstance(user_data.get("instruments"), Mapping)
            and instrument in user_data["instruments"]
            else f"configs/defaults/{name}.json"
        )
        raise SlabError(
            "config_invalid_value",
            f"Instrument '{instrument}' already has ranges in '{name}'.",
            "Reset or edit the existing ranges before creating the asset again.",
            file=source,
            field=f"instruments.{instrument}",
        )
    if origin not in model.instruments:
        if skip_missing_origin:
            return None
        raise SlabError(
            "config_invalid_value",
            f"Origin instrument '{origin}' has no ranges in '{name}'.",
            "Add ranges for the origin asset or choose another --from value.",
            file=f"configs/defaults/{name}.json",
            field=f"instruments.{origin}",
        )
    origin_ranges = {
        param: {slot: item.model_dump(by_alias=True) for slot, item in slots.items()}
        for param, slots in model.instruments[origin].items()
    }
    candidate = deepcopy(user_data)
    instruments = candidate.get("instruments")
    if not isinstance(instruments, dict):
        instruments = {}
        candidate["instruments"] = instruments
    instruments[instrument] = origin_ranges
    validate_user_data(name, factory_model, candidate, file=user_label)
    return candidate, user_label


def create_strategy_config(
    root: Path, name: str, instrument: str, origin: str
) -> LoadedConfig:
    user_label = f"configs/{name}.json"
    if not is_strategy_config(name):
        raise _not_strategy(name, user_label)
    if not is_valid_instrument_name(instrument):
        raise SlabError(
            "config_invalid_value",
            f"Invalid instrument name '{instrument}'.",
            "Use lowercase letters, digits and underscore.",
            file=user_label,
            field=f"instruments.{instrument}",
        )
    model_for(name)
    if not instrument_file_exists(root, f"instruments/{instrument}"):
        raise instrument_not_found(f"instruments/{instrument}")
    with config_lock(root):
        if not instrument_file_exists(root, f"instruments/{instrument}"):
            raise instrument_not_found(f"instruments/{instrument}")
        candidate = build_strategy_candidate(root, name, instrument, origin)
        data, label = candidate
        atomic_write(user_path(root, name), data, file=label)
        return load_config(root, name)


def _not_strategy(name: str, user_label: str) -> SlabError:
    return SlabError(
        "config_invalid_value",
        f"Configuration '{name}' is not a strategy configuration.",
        f"Use 'slab config create strategies/<strategy> --instrument <asset> --from <asset>'.",
        file=user_label,
    )
