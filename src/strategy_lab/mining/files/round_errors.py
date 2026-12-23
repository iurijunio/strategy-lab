from pathlib import Path

import duckdb

from strategy_lab.errors import SlabError
from strategy_lab.mining.files.round_files import (
    FORMAT_VERSION,
    LINES_SUFFIX,
    REGIONS_SUFFIX,
)

CORRUPTED_HINT = "Delete the round files and run the round again."
NOT_FOUND_HINT = "Run the round again to store its files."
VERSION_HINT = "Use the program version that wrote the round."
QUERY_MEMORY_HINT = (
    "Close other programs using memory, narrow the query with --round or --sweep,"
    " or free space in the system temp folder."
)
DUCKDB_READ_ERRORS = (duckdb.Error, OSError, MemoryError, RuntimeError)
MEMORY_ERRORS = (duckdb.OutOfMemoryException, MemoryError)
PROGRAMMING_DUCKDB_ERRORS = tuple(
    getattr(duckdb, name)
    for name in (
        "ParserException",
        "BinderException",
        "CatalogException",
        "SyntaxException",
    )
    if hasattr(duckdb, name)
)
DAMAGED_IO_MARKERS = (
    "could not read",
    "failed to read",
    "out of buffer",
    "magic bytes",
    "too small",
    "invalid",
    "corrupt",
    "decompress",
    "zstd",
    "unexpected end",
    "end of file",
    "eof",
    "wanted=",
)
MISSING_IO_MARKERS = (
    "no files found",
    "no such file",
    "cannot find the file",
    "does not exist",
    "not found",
)


def programming_error(exc):
    return isinstance(exc, PROGRAMMING_DUCKDB_ERRORS)


def safe_error_text(exc):
    try:
        return str(exc) or type(exc).__name__
    except Exception:
        return type(exc).__name__


def query_memory_error(message="The results query ran out of memory."):
    return SlabError("query_memory_limit", message, QUERY_MEMORY_HINT)


def missing(path, label):
    return SlabError(
        "round_file_not_found",
        f"Stored {label} file not found: '{path}'.",
        NOT_FOUND_HINT,
        file=str(path),
    )


def corrupted(path, reason):
    return SlabError(
        "round_file_corrupted",
        f"Stored round file '{path}' {reason}.",
        CORRUPTED_HINT,
        file=str(path),
    )


def unsupported(path, version):
    return SlabError(
        "round_format_unsupported",
        f"Stored round file '{path}' uses format version {version}, "
        f"expected {FORMAT_VERSION}.",
        VERSION_HINT,
        file=str(path),
    )


def _label_for_path(path):
    name = Path(path).name
    if name.endswith(REGIONS_SUFFIX):
        return "regions"
    if name.endswith(LINES_SUFFIX):
        return "lines"
    return "file"


def raise_read_error(path, exc):
    if isinstance(exc, MEMORY_ERRORS):
        raise query_memory_error() from None
    if isinstance(exc, duckdb.IOException):
        if not Path(path).is_file():
            raise missing(path, _label_for_path(path)) from None
        text = safe_error_text(exc)
        lowered = text.lower()
        if any(marker in lowered for marker in DAMAGED_IO_MARKERS):
            raise corrupted(path, f"cannot be read: {text}") from None
        if any(marker in lowered for marker in MISSING_IO_MARKERS):
            raise missing(path, _label_for_path(path)) from None
        raise exc
    if isinstance(exc, duckdb.Error):
        if programming_error(exc):
            raise exc
        raise corrupted(path, f"cannot be read: {safe_error_text(exc)}") from None
    if isinstance(exc, RuntimeError):
        raise corrupted(path, f"cannot be read: {safe_error_text(exc)}") from None
    if isinstance(exc, FileNotFoundError):
        raise missing(path, _label_for_path(path)) from None
    raise exc
