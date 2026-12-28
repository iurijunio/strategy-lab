import json
from typing import Any

from strategy_lab.errors import SlabError


class DuplicateField(Exception):
    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


class InvalidConstant(Exception):
    def __init__(self, token: str) -> None:
        super().__init__(token)
        self.token = token


def strict_json_loads(text: str) -> Any:
    return json.loads(
        text,
        object_pairs_hook=_object_from_pairs,
        parse_constant=_reject_constant,
    )


def read_config_file(
    path,
    *,
    file: str | None = None,
    missing_ok: bool = False,
) -> dict[str, Any] | None:
    label = file or str(path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        if missing_ok:
            return None
        raise SlabError(
            "config_not_found",
            f"Configuration file '{label}' was not found.",
            "Check the configuration name and that the file exists.",
            file=label,
        ) from None
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "config_invalid_json",
            f"Could not read configuration file '{label}': {reason}.",
            "Check that the file is readable and try again.",
            file=label,
        ) from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SlabError(
            "config_invalid_json",
            f"Configuration file '{label}' is not valid UTF-8.",
            "Save the file with UTF-8 encoding and try again.",
            file=label,
        ) from None
    return parse_config_text(text, file=label)


def parse_config_text(text: str, *, file: str) -> dict[str, Any]:
    if not text.strip():
        raise SlabError(
            "config_invalid_json",
            f"Configuration file '{file}' is empty.",
            "Write a JSON object with at least the fields to override.",
            file=file,
            line=1,
        )
    try:
        data = strict_json_loads(text)
    except DuplicateField as duplicate:
        raise SlabError(
            "config_duplicate_field",
            f"Field '{duplicate.field}' appears more than once in '{file}'.",
            "Remove the repeated field and keep a single value.",
            file=file,
            field=duplicate.field,
        ) from None
    except InvalidConstant as invalid:
        raise SlabError(
            "config_invalid_json",
            f"Invalid JSON constant '{invalid.token}' in '{file}'.",
            "Use standard JSON values only; NaN and Infinity are not allowed.",
            file=file,
        ) from None
    except json.JSONDecodeError as exc:
        raise SlabError(
            "config_invalid_json",
            f"Malformed JSON in '{file}' at line {exc.lineno}, column {exc.colno}: {exc.msg}.",
            "Fix the JSON syntax near the reported position.",
            file=file,
            line=exc.lineno,
        ) from None
    except RecursionError:
        raise SlabError(
            "config_invalid_json",
            f"JSON in '{file}' is nested too deeply.",
            "Reduce the nesting depth of the file.",
            file=file,
        ) from None
    except ValueError as exc:
        raise SlabError(
            "config_invalid_json",
            f"JSON in '{file}' contains an invalid value: {exc}.",
            "Use standard JSON values within usual size limits.",
            file=file,
        ) from None
    if not isinstance(data, dict):
        raise SlabError(
            "config_invalid_json",
            f"Top-level JSON value in '{file}' must be an object.",
            "Wrap the configuration fields in curly braces.",
            file=file,
        )
    return data


def _object_from_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateField(key)
        result[key] = value
    return result


def _reject_constant(token: str) -> Any:
    raise InvalidConstant(token)
