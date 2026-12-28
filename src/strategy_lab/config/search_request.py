from collections.abc import Mapping
from pathlib import Path
from typing import Any

from strategy_lab.config import store
from strategy_lab.config.checks import INSTRUMENT_SEARCH_FIELDS
from strategy_lab.config.load import LoadedConfig
from strategy_lab.config.lock import config_lock
from strategy_lab.config.models import CONFIG_MODELS
from strategy_lab.config.selection import model_for
from strategy_lab.errors import SlabError

SEARCH_NOT_ACCEPTED_FIELDS = frozenset({"family_min_equal_trades"})


def search_configuration(
    root: Path,
    strategy: str,
    instrument: str,
    changes: Mapping[str, Any] | None = None,
    *,
    locked: bool = False,
) -> dict[str, LoadedConfig]:
    if locked:
        return _configuration(root, strategy, instrument, changes)
    with config_lock(root):
        return _configuration(root, strategy, instrument, changes)


def _configuration(
    root: Path,
    strategy: str,
    instrument: str,
    changes: Mapping[str, Any] | None,
) -> dict[str, LoadedConfig]:
    sections = _sections(strategy, instrument, changes)
    strategy_name = f"strategies/{strategy}"
    instrument_name = f"instruments/{instrument}"
    return {
        "strategy": _section(
            root, strategy_name, "strategy", sections.get("strategy", {})
        ),
        "search": _section(root, "search", "search", sections.get("search", {})),
        "instrument": _section(
            root,
            instrument_name,
            "instrument",
            sections.get("instrument", {}),
        ),
    }


def _sections(
    strategy: str,
    instrument: str,
    changes: Mapping[str, Any] | None,
) -> dict[str, Mapping[str, Any]]:
    if changes is None:
        return {}
    if not isinstance(changes, Mapping):
        raise _shape_error("Search request changes must be an object.")
    allowed = {
        f"instruments/{instrument}": "instrument",
        f"strategies/{strategy}": "strategy",
        "search": "search",
    }
    sections: dict[str, Mapping[str, Any]] = {}
    for name, fields in changes.items():
        if name not in allowed:
            raise _refused_section(name)
        if not isinstance(fields, Mapping):
            raise _shape_error(f"Changes for '{name}' must be an object.")
        sections[allowed[name]] = fields
    return sections


def _refused_section(name: object) -> SlabError:
    known = isinstance(name, str) and (
        name in CONFIG_MODELS
        or name.startswith("instruments/")
        or name.startswith("strategies/")
    )
    field = name if isinstance(name, str) else str(name)
    if known:
        return SlabError(
            "config_invalid_value",
            f"Field '{field}' is not accepted in this search request.",
            "Change only the request instrument, request strategy and search configurations.",
            file=f"configs/{field}.json",
            field=field,
        )
    return SlabError(
        "config_unknown_field",
        f"Unknown field '{field}' in the search request.",
        "Allowed sections: instruments/<instrument>, strategies/<strategy> and search.",
        field=field,
    )


def _shape_error(message: str) -> SlabError:
    return SlabError(
        "usage_error",
        message,
        "Send changes as an object from configuration names to field objects.",
    )


def _section(
    root: Path,
    name: str,
    kind: str,
    changes: Mapping[str, Any],
) -> LoadedConfig:
    model_cls = model_for(name)
    accepted = _accepted_fields(kind, model_cls)
    for field in changes:
        if field not in model_cls.model_fields:
            raise store.unknown_field_error(
                model_cls, field, file=f"configs/{name}.json"
            )
        if field not in accepted:
            raise SlabError(
                "config_invalid_value",
                f"Field '{field}' is not accepted in this search request for '{name}'.",
                _accepted_hint(kind),
                file=f"configs/{name}.json",
                field=field,
            )
    return store.preview_values(root, name, changes)


def _accepted_fields(kind: str, model_cls) -> frozenset[str]:
    fields = frozenset(model_cls.model_fields)
    if kind == "instrument":
        return frozenset(INSTRUMENT_SEARCH_FIELDS)
    if kind == "search":
        return fields - SEARCH_NOT_ACCEPTED_FIELDS
    return fields


def _accepted_hint(kind: str) -> str:
    if kind == "instrument":
        return "Accepted fields: " + ", ".join(INSTRUMENT_SEARCH_FIELDS) + "."
    return "Change this field in the configuration screen; it is not accepted in a search request."
