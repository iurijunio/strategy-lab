import json
import math
import os
from pathlib import Path
import re
import tempfile

from strategy_lab.errors import SlabError
from strategy_lab.mining.files.line_ids import parse_line_id
from strategy_lab.mining.files.results_options import (
    DIRECTIONS,
    WEEKDAYS,
)
from strategy_lab.mining.planning.time_value import minutes_value

FAMILY_FORMAT_VERSION = 1
FAMILY_SUFFIX = ".families.json"
TOP_FIELDS = frozenset(
    {"schema_version", "timeframe", "min_equal_trades", "line_count", "families"}
)
FAMILY_FIELDS = frozenset(
    (
        "id",
        "timeframe",
        "rounds",
        "directions",
        "stop_types",
        "target_types",
        "exit_modes",
        "lines",
        "best_fr",
        "median_fr",
        "ranges_to_test",
        "windows",
        "weekday_groups",
        "cover_line_id",
        "line_ids",
    )
)
STOP_TYPES = ("points", "percent")
TARGET_TYPES = ("stop_multiple",)
EXIT_MODES = ("opposite_signal", "no_signal_exit", "reverse")
_TIMEFRAME = re.compile(r"M([1-9][0-9]{0,3})")
_NOT_FOUND_HINT = "Run the family join again."

def _validate_timeframe(timeframe):
    match = _TIMEFRAME.fullmatch(timeframe) if isinstance(timeframe, str) else None
    if match is None or not 1 <= int(match.group(1)) <= 1440:
        raise ValueError(f"invalid timeframe: {timeframe!r}")
    return timeframe

def family_file_path(folder, timeframe):
    _validate_timeframe(timeframe)
    return Path(folder) / f"{timeframe}{FAMILY_SUFFIX}"

def _not_found(path, timeframe):
    return SlabError(
        "family_file_not_found",
        f"Family file for timeframe '{timeframe}' was not found in '{path.parent}'.",
        _NOT_FOUND_HINT,
        file=str(path),
    )

def _corrupted(path, reason):
    return SlabError(
        "family_file_corrupted",
        f"Stored family file '{path}' {reason}.",
        _NOT_FOUND_HINT,
        file=str(path),
    )

def _unsupported(path, version):
    return SlabError(
        "family_format_unsupported",
        f"Stored family file '{path}' uses format version {version}, "
        f"expected {FAMILY_FORMAT_VERSION}.",
        "Use the program version that wrote the family file.",
        file=str(path),
    )

def _reject_constant(token):
    raise ValueError(f"invalid JSON constant: {token}")

def write_family_file(folder, timeframe, document):
    path = family_file_path(folder, timeframe)
    text = (
        json.dumps(
            document,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    )
    temp_path = None
    try:
        descriptor, temp_path = tempfile.mkstemp(
            dir=path.parent,
            prefix=f".tmp-family-{timeframe}-",
            suffix=".tmp",
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "internal_error",
            f"Could not write family file '{path}': {reason}.",
            "Check that the search folder is writable and try again.",
            file=str(path),
        ) from None
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
    return path

def _is_int(value):
    return type(value) is int

def _number(value, path, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _corrupted(path, f"has a non-numeric {label}")
    if isinstance(value, float) and not math.isfinite(value):
        raise _corrupted(path, f"has a non-finite {label}")
    return value

def _check_range(value, path, label):
    if not isinstance(value, dict) or set(value) != {"min", "max"}:
        raise _corrupted(path, f"has an invalid {label} range")
    minimum = _number(value["min"], path, label)
    maximum = _number(value["max"], path, label)
    if minimum > maximum:
        raise _corrupted(path, f"has an invalid {label} range")

def _check_options(value, allowed, path, label):
    if not isinstance(value, list) or not value:
        raise _corrupted(path, f"has invalid {label}")
    if any(not isinstance(item, str) or item not in allowed for item in value):
        raise _corrupted(path, f"has invalid {label}")
    if len(set(value)) != len(value):
        raise _corrupted(path, f"has repeated {label}")

_CLOCK = re.compile(r"^(\d{2}):(\d{2})$")

def _valid_time(text):
    match = _CLOCK.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        return False
    hours = int(match.group(1))
    minutes = int(match.group(2))
    return hours < 24 and minutes < 60 or hours == 24 and minutes == 0

def _check_window(value, path):
    if not isinstance(value, dict) or set(value) != {"start", "end", "close"}:
        raise _corrupted(path, "has an invalid window")
    for name in ("start", "end", "close"):
        if not _valid_time(value[name]):
            raise _corrupted(path, f"has an invalid window {name}")
    start = minutes_value(value["start"])
    end = minutes_value(value["end"])
    close = minutes_value(value["close"])
    if not start <= end <= close:
        raise _corrupted(path, "has an invalid window order")

def _check_weekdays(value, path):
    if not isinstance(value, list) or not value:
        raise _corrupted(path, "has an invalid weekday group")
    if any(not isinstance(day, str) or day not in WEEKDAYS for day in value):
        raise _corrupted(path, "has an invalid weekday group")
    if len(set(value)) != len(value):
        raise _corrupted(path, "has repeated weekdays")

def _check_family(family, index, timeframe, path, folders):
    if not isinstance(family, dict) or set(family) != FAMILY_FIELDS:
        raise _corrupted(path, f"has invalid fields in family {index}")
    expected_id = f"{timeframe}-{index}"
    if family["id"] != expected_id or family["timeframe"] != timeframe:
        raise _corrupted(path, f"has an invalid family id or timeframe at {index}")
    rounds = family["rounds"]
    if (
        not isinstance(rounds, list)
        or not rounds
        or any(not _is_int(item) or item < 1 for item in rounds)
        or rounds != sorted(set(rounds))
    ):
        raise _corrupted(path, f"has invalid rounds in family {expected_id}")
    _check_options(family["directions"], DIRECTIONS, path, "directions")
    _check_options(family["stop_types"], STOP_TYPES, path, "stop types")
    _check_options(family["target_types"], TARGET_TYPES, path, "target types")
    _check_options(family["exit_modes"], EXIT_MODES, path, "exit modes")
    line_ids = family["line_ids"]
    if not isinstance(line_ids, list) or not line_ids:
        raise _corrupted(path, f"has no lines in family {expected_id}")
    if not _is_int(family["lines"]) or family["lines"] != len(line_ids):
        raise _corrupted(path, f"has a wrong line count in family {expected_id}")
    if family["cover_line_id"] != line_ids[0]:
        raise _corrupted(path, f"has a wrong cover line in family {expected_id}")
    round_set = set(rounds)
    for line_id in line_ids:
        parsed = parse_line_id(line_id)
        if parsed is None or parsed[0] not in round_set:
            raise _corrupted(path, f"has an invalid line id in family {expected_id}")
        if line_id in folders:
            raise _corrupted(path, f"repeats line id '{line_id}'")
        folders[line_id] = expected_id
    _number(family["best_fr"], path, "best FR")
    _number(family["median_fr"], path, "median FR")
    _check_ranges(family, path, expected_id)
    windows = family["windows"]
    if not isinstance(windows, list) or not windows:
        raise _corrupted(path, f"has no windows in family {expected_id}")
    for window in windows:
        _check_window(window, path)
    groups = family["weekday_groups"]
    if not isinstance(groups, list) or not groups:
        raise _corrupted(path, f"has no weekday groups in family {expected_id}")
    for group in groups:
        _check_weekdays(group, path)
    return len(line_ids)

def _check_ranges(family, path, family_id):
    ranges = family["ranges_to_test"]
    if not isinstance(ranges, dict) or set(ranges) != {
        "parameters",
        "stop",
        "target",
    }:
        raise _corrupted(path, f"has invalid ranges in family {family_id}")
    parameters = ranges["parameters"]
    if not isinstance(parameters, dict):
        raise _corrupted(path, f"has invalid parameter ranges in family {family_id}")
    for name, value in parameters.items():
        if not isinstance(name, str) or not name:
            raise _corrupted(
                path, f"has an invalid parameter name in family {family_id}"
            )
        _check_range(value, path, f"parameter '{name}'")
    stops = ranges["stop"]
    if not isinstance(stops, dict) or set(stops) != set(family["stop_types"]):
        raise _corrupted(path, f"has invalid stop ranges in family {family_id}")
    for stop_type, value in stops.items():
        _check_range(value, path, f"stop '{stop_type}'")
    _check_range(ranges["target"], path, "target")

def _validate_document(document, timeframe, path):
    if not isinstance(document, dict):
        raise _corrupted(path, "does not contain an object")
    if "schema_version" not in document:
        raise _corrupted(path, "is not a stored family file")
    version = document["schema_version"]
    if not _is_int(version):
        raise _corrupted(path, "has an invalid format version")
    if version != FAMILY_FORMAT_VERSION:
        raise _unsupported(path, version)
    if set(document) != TOP_FIELDS:
        raise _corrupted(path, "has wrong or missing fields")
    if document["timeframe"] != timeframe:
        raise _corrupted(path, "belongs to another timeframe")
    limit = _number(document["min_equal_trades"], path, "minimum equal trades")
    if not 0 < limit <= 1:
        raise _corrupted(path, "has an invalid minimum equal trades")
    count = document["line_count"]
    if not _is_int(count) or count < 0:
        raise _corrupted(path, "has an invalid line count")
    families = document["families"]
    if not isinstance(families, list):
        raise _corrupted(path, "has an invalid family list")
    folders = {}
    total = 0
    for index, family in enumerate(families):
        total += _check_family(family, index, timeframe, path, folders)
    if total != count:
        raise _corrupted(path, "does not match its line count")
    return document

def read_family_file(folder, timeframe):
    path = family_file_path(folder, timeframe)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise _not_found(path, timeframe) from None
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise _corrupted(path, f"cannot be read: {reason}") from None
    try:
        document = json.loads(
            raw.decode("utf-8"),
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise _corrupted(path, f"is not valid JSON: {exc}") from None
    return _validate_document(document, timeframe, path)
