from collections.abc import Mapping
from copy import deepcopy
from typing import Any

_RANGE_KEYS = frozenset({"from", "to", "step", "test_zero"})


def merge_data(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in base.items():
        if key in override:
            result[key] = _merge_value(value, override[key])
        else:
            result[key] = deepcopy(value)
    for key, value in override.items():
        if key not in base:
            result[key] = deepcopy(value)
    return result


def _merge_value(base: Any, override: Any) -> Any:
    if _replaces(base, override):
        return deepcopy(override)
    if isinstance(base, Mapping) and isinstance(override, Mapping):
        return merge_data(base, override)
    return deepcopy(override)


def _replaces(base: Any, override: Any) -> bool:
    if isinstance(override, list):
        return True
    if not isinstance(base, Mapping) or not isinstance(override, Mapping):
        return True
    return _is_range(base) or _is_range(override)


def _is_range(value: Mapping[str, Any]) -> bool:
    return bool(_RANGE_KEYS.intersection(value.keys()))
