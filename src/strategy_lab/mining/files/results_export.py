import csv
import json
import os
import tempfile
from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.mining.files.results_reader import iter_results

CSV_COLUMNS = (
    "round",
    "round_key",
    "median_fr",
    "best_fr",
    "parameters",
    "stop",
    "target",
    "window_start",
    "window_end",
    "window_close",
    "weekdays",
    "trades",
    "net",
    "drawdown",
    "members",
    "good_marker",
    "to_scan",
    "reason",
)
EXPORT_FAILED_HINT = (
    "Check that the destination folder exists and is writable, then try again."
)
EXISTS_HINT = "Choose another file name or pass --replace to overwrite it."


def _float_text(value: float) -> str:
    return repr(float(value))


def _bool_text(value: bool) -> str:
    return "true" if value else "false"


def _csv_row(line: dict) -> list[str]:
    window = line["window"]
    return [
        str(int(line["round"])),
        str(line["round_key"]),
        _float_text(line["median_fr"]),
        _float_text(line["best_fr"]),
        json.dumps(line["parameters"], ensure_ascii=False, separators=(",", ":")),
        json.dumps(line["stop"], ensure_ascii=False),
        json.dumps(line["target"], ensure_ascii=False),
        str(window["start"]),
        str(window["end"]),
        str(window["close"]),
        ";".join(line["weekdays"]),
        str(int(line["trades"])),
        _float_text(line["net"]),
        _float_text(line["drawdown"]),
        str(int(line["members"])),
        _bool_text(line["good_marker"]),
        _bool_text(line["to_scan"]),
        "" if line["reason"] is None else str(line["reason"]),
    ]


def _inside_data_path(target: Path, data_path: Path) -> bool:
    try:
        lexical = Path(os.path.abspath(target))
        lexical_base = Path(os.path.abspath(data_path))
        try:
            lexical.relative_to(lexical_base)
            return True
        except ValueError:
            pass
        base = Path(data_path)
        resolved = Path(os.path.realpath(target))
        if os.path.lexists(resolved) and os.path.samefile(resolved, base):
            return True
        ancestor = resolved.parent
        while True:
            if os.path.lexists(ancestor) and os.path.samefile(ancestor, base):
                return True
            parent = ancestor.parent
            if parent == ancestor:
                return False
            ancestor = parent
    except (OSError, ValueError, RuntimeError):
        return True


def validate_export_target(
    target: Path | str, data_path: Path, *, replace: bool
) -> bool:
    path = Path(target)
    if _inside_data_path(path, data_path):
        raise SlabError(
            "export_failed",
            f"Export target '{path}' is inside the data path '{data_path}'.",
            "Choose a destination outside data_path, such as the project folder.",
        )
    if path.is_dir():
        raise SlabError(
            "export_failed",
            f"Target '{path}' is a directory, not a file.",
            EXPORT_FAILED_HINT,
        )
    exists = os.path.lexists(path)
    if exists and not replace:
        raise SlabError(
            "export_file_exists",
            f"File '{path}' already exists.",
            EXISTS_HINT,
        )
    if not path.parent.is_dir():
        raise SlabError(
            "export_failed",
            f"Destination folder '{path.parent}' does not exist.",
            EXPORT_FAILED_HINT,
        )
    return exists


def export_results_csv(
    connection,
    target: Path | str,
    *,
    sweep_only: bool = False,
) -> int:
    path = Path(target)
    parent = path.parent
    temp_path: Path | None = None
    count = 0
    try:
        descriptor, name = tempfile.mkstemp(
            dir=parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        temp_path = Path(name)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(CSV_COLUMNS)
            for line in iter_results(connection, sweep_only=sweep_only):
                writer.writerow(_csv_row(line))
                count += 1
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    except SlabError:
        raise
    except OSError as exc:
        raise SlabError(
            "export_failed",
            f"Could not write '{path}': {exc}.",
            EXPORT_FAILED_HINT,
        ) from None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass
    return count
