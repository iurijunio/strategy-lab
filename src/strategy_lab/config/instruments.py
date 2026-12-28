import re
from pathlib import Path

from strategy_lab.config.names import is_valid_name
from strategy_lab.config.paths import (
    CONFIGS_DIR,
    DEFAULTS_DIR,
    factory_path,
    user_path,
)
from strategy_lab.errors import SlabError

INSTRUMENT_PREFIX = "instruments/"
_NAME = re.compile(r"[a-z0-9_]+")
_FOLDER = "instruments"
MAX_INSTRUMENT_NAME_LENGTH = 64
RESERVED_INSTRUMENT_NAMES = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{index}" for index in range(1, 10)),
        *(f"lpt{index}" for index in range(1, 10)),
    }
)


def is_instrument_config(name: str) -> bool:
    return name.startswith(INSTRUMENT_PREFIX)


def is_valid_instrument_name(name: str) -> bool:
    return is_valid_name(name)


def is_valid_new_instrument_name(name: object) -> bool:
    return (
        isinstance(name, str)
        and len(name) <= MAX_INSTRUMENT_NAME_LENGTH
        and is_valid_instrument_name(name)
        and name not in RESERVED_INSTRUMENT_NAMES
    )


def require_new_instrument_name(name: object) -> None:
    if not is_valid_new_instrument_name(name):
        raise SlabError(
            "config_invalid_value",
            "Invalid instrument name.",
            "Use lowercase letters, digits and underscore, at most 64 characters, "
            "and no Windows reserved names such as con, nul, prn, aux, com1 or lpt1.",
            field="instrument",
        )


def require_origin_instrument_name(name: object) -> None:
    if not is_valid_instrument_name(name):
        raise SlabError(
            "config_invalid_value",
            f"Invalid origin instrument name '{_display(name)}'.",
            "Use lowercase letters, digits and underscore.",
            field="ranges_from",
        )


def instrument_name(config_name: str) -> str:
    return config_name[len(INSTRUMENT_PREFIX) :]


def factory_instruments_dir(root: Path) -> Path:
    return root / DEFAULTS_DIR / _FOLDER


def user_instruments_dir(root: Path) -> Path:
    return root / CONFIGS_DIR / _FOLDER


def instrument_file_exists(root: Path, config_name: str) -> bool:
    return (
        factory_path(root, config_name).is_file()
        or user_path(root, config_name).is_file()
    )


def instrument_names(root: Path) -> list[str]:
    names: set[str] = set()
    for folder in (factory_instruments_dir(root), user_instruments_dir(root)):
        if not folder.is_dir():
            continue
        for item in folder.iterdir():
            if (
                item.is_file()
                and item.suffix == ".json"
                and is_valid_instrument_name(item.stem)
            ):
                names.add(item.stem)
    return sorted(names)


def instrument_not_found(config_name: str) -> SlabError:
    name = _display(instrument_name(config_name))
    return SlabError(
        "instrument_not_found",
        f"Instrument '{name}' was not found.",
        f"Create 'configs/instruments/{name}.json' with every field, or restore 'configs/defaults/instruments/{name}.json' from git.",
    )


def instrument_exists(instrument: str, file: str) -> SlabError:
    return SlabError(
        "instrument_exists",
        f"Instrument '{instrument}' already exists.",
        "Change or delete the existing instrument instead.",
        file=file,
    )


def instrument_is_factory(instrument: str) -> SlabError:
    return SlabError(
        "instrument_is_factory",
        f"Instrument '{instrument}' is a factory instrument.",
        "Factory instruments cannot be deleted; reset its fields to return to factory values.",
    )


def instrument_in_use(instrument: str, searches: list[int]) -> SlabError:
    listed = ", ".join(str(search_id) for search_id in searches)
    return SlabError(
        "instrument_in_use",
        f"Instrument '{instrument}' is used by searches: {listed}.",
        "Delete the searches that use this instrument first.",
        details={"searches": list(searches)},
    )


def _display(value: object) -> str:
    if not isinstance(value, str):
        return "<invalid>"
    text = value.encode("utf-8", "backslashreplace").decode("utf-8")
    return text[:64]
