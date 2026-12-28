from dataclasses import replace
from pathlib import Path
import re
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.common import require_data_path, require_task
from strategy_lab.jobs.manage.family_store import load_ready_document
from strategy_lab.jobs.manage.results import _select_rounds, _total_pages, search_lines
from strategy_lab.jobs.state.folders import resolve_task_folder
from strategy_lab.mining.files.line_ids import format_line_id, parse_line_id
from strategy_lab.mining.files.results_cache import cached_results_connection
from strategy_lab.mining.files.results_options import (
    LineQuery,
    parse_line_query,
    usage_error,
)
from strategy_lab.mining.files.results_query_sql import where_clause
from strategy_lab.mining.files.results_reader import fetch_results_page
from strategy_lab.mining.files.round_decode import (
    MEMORY_ERRORS,
    query_memory_error,
)
from strategy_lab.storage.queue.family_joins import list_family_joins

FAMILY_SORTS = frozenset({"timeframe", "lines", "best_fr", "median_fr"})
INT64_MAX = 2**63 - 1
_FAMILY_ID = re.compile(r"(M([1-9][0-9]{0,3}))-(0|[1-9][0-9]{0,18})")


def _safe_text(text: str) -> str:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return text.encode("utf-8", "backslashreplace").decode("utf-8")
    return text


def parse_family_id(text: str) -> tuple[str, int] | None:
    if not isinstance(text, str):
        return None
    match = _FAMILY_ID.fullmatch(text)
    if match is None:
        return None
    if int(match.group(2)) > 1440:
        return None
    index = int(match.group(3))
    if index > INT64_MAX:
        return None
    return match.group(1), index


def _family_not_found(family_id: str, task_id: int) -> SlabError:
    label = _safe_text(family_id)
    return SlabError(
        "family_not_found",
        f"Family '{label}' was not found in task {task_id}.",
        "List the families of the task and use one of their ids.",
    )


def _family_sort_error(sort: str) -> SlabError:
    return usage_error(
        "sort",
        f"Unknown sort column '{sort}' in parameter 'sort' for families.",
    )


def _needs_line_query(options: LineQuery) -> bool:
    return any(
        value is not None
        for value in (
            options.round_number,
            options.direction,
            options.weekday_mask,
            options.start_from,
            options.end_until,
            options.min_fr,
            options.min_trades,
            options.min_net,
        )
    )


def _family_key(public: dict[str, Any], sort: str):
    if sort == "timeframe":
        return int(public["timeframe"][1:])
    return public[sort]


def _matching_line_ids(data_path, task, finished, selected, options):
    folder = resolve_task_folder(data_path, task.id, task.result_folder)
    rounds = [(row.round_number, row.round_key) for row in finished]
    loaded = selected if options.round_number is not None else finished
    wanted = [(row.round_number, row.round_key) for row in loaded]
    where, params = where_clause(options)
    try:
        with cached_results_connection(
            data_path, task.id, folder, rounds, wanted
        ) as connection:
            rows = connection.execute(
                f"SELECT round_number, line_index FROM results{where}",
                params,
            ).fetchall()
    except SlabError:
        raise
    except MEMORY_ERRORS:
        raise query_memory_error(
            f"The results query for task {task.id} ran out of memory."
        ) from None
    return {format_line_id(int(row[0]), int(row[1])) for row in rows}


def _fetch_lines_by_keys(data_path, task, finished, keys):
    if not keys:
        return {}
    folder = resolve_task_folder(data_path, task.id, task.result_folder)
    rounds = [(row.round_number, row.round_key) for row in finished]
    wanted_rounds = {round_number for round_number, _ in keys}
    wanted = [
        (row.round_number, row.round_key)
        for row in finished
        if row.round_number in wanted_rounds
    ]
    try:
        with cached_results_connection(
            data_path, task.id, folder, rounds, wanted
        ) as connection:
            lines = fetch_results_page(
                connection,
                options=LineQuery(),
                line_keys=keys,
                limit=len(keys),
                offset=0,
            )
    except SlabError:
        raise
    except MEMORY_ERRORS:
        raise query_memory_error(
            f"The results query for task {task.id} ran out of memory."
        ) from None
    return {line["id"]: line for line in lines}


def _cover_payload(data_path, task, finished, page_items):
    if not page_items:
        return []
    keys = []
    family_by_cover = {}
    for public, entry, index in page_items:
        cover_id = entry.cover_ids[index]
        keys.append(parse_line_id(cover_id))
        family_by_cover[cover_id] = public["id"]
    fetched = _fetch_lines_by_keys(data_path, task, finished, keys)
    families = []
    for public, entry, index in page_items:
        cover_id = entry.cover_ids[index]
        line = fetched.get(cover_id)
        if line is None:
            raise SlabError(
                "family_file_corrupted",
                f"Family file for timeframe '{entry.timeframe}' has a cover"
                f" line '{cover_id}' that is missing from the rounds.",
                "Run the family join again.",
            )
        cover = dict(line)
        cover["family_id"] = family_by_cover[cover_id] if cover["to_scan"] else None
        families.append({**public, "cover_line": cover})
    return families


def search_families(
    root: Path,
    task_id: int,
    *,
    params=(),
) -> dict[str, Any]:
    options = parse_line_query(params, extra_sorts=("lines",))
    if options.sort not in FAMILY_SORTS:
        raise _family_sort_error(options.sort)
    data_path = require_data_path(root, task_id)
    task, _, finished, selected = _select_rounds(
        data_path,
        task_id,
        options.round_number,
    )
    ready = [
        row.timeframe
        for row in list_family_joins(data_path, task.id)
        if row.state == "ready"
    ]
    if options.timeframes:
        chosen = set(options.timeframes)
        ready = [timeframe for timeframe in ready if timeframe in chosen]
    ready.sort(key=lambda name: int(name[1:]))
    entries = []
    for timeframe in ready:
        entry = load_ready_document(data_path, task, timeframe)
        if entry is not None:
            entries.append(entry)
    matching = None
    if _needs_line_query(options):
        matching = _matching_line_ids(
            data_path,
            task,
            finished,
            selected,
            replace(options, sweep=False),
        )
    items = []
    for entry in entries:
        for index, public in enumerate(entry.families):
            if matching is not None:
                line_ids = entry.line_ids[index]
                if not any(line_id in matching for line_id in line_ids):
                    continue
            items.append((public, entry, index))
    items.sort(
        key=lambda item: _family_key(item[0], options.sort),
        reverse=options.order == "desc",
    )
    total = len(items)
    pages = _total_pages(total, options.page_size)
    start = (options.page - 1) * options.page_size
    page_items = (
        items[start : start + options.page_size] if options.page <= pages else []
    )
    families = _cover_payload(data_path, task, finished, page_items)
    return {
        "task_id": task.id,
        "strategy": task.strategy,
        "instrument": task.instrument,
        "rounds_finished": len(finished),
        "rounds_total": task.total_rounds,
        "total_families": total,
        "page": options.page,
        "page_size": options.page_size,
        "total_pages": pages,
        "families": families,
    }


def family_lines(
    root: Path,
    task_id: int,
    family_id: str,
    *,
    params=(),
) -> dict[str, Any]:
    parsed = parse_family_id(family_id)
    if parsed is None:
        raise _family_not_found(family_id, task_id)
    data_path = require_data_path(root, task_id)
    task = require_task(data_path, task_id)
    timeframe, index = parsed
    entry = load_ready_document(data_path, task, timeframe)
    if entry is None or index >= len(entry.families):
        raise _family_not_found(family_id, task_id)
    keys = tuple(parse_line_id(line_id) for line_id in entry.line_ids[index])
    return search_lines(root, task_id, params=params, line_keys=keys)
