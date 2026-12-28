from api_results_support import filter_options, reference_page
from results_reference import filter_lines

PUBLIC_FAMILY_FIELDS = (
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
)


def ready_timeframes(project, states=None):
    values = project.states if states is None else states
    return {timeframe for timeframe, state in values.items() if state == "ready"}


def expected_family_map(project, ready):
    mapping = {}
    for timeframe in ready:
        for family in project.docs[timeframe]["families"]:
            for line_id in family["line_ids"]:
                mapping[line_id] = family["id"]
    return mapping


def expected_line(line, family_map):
    value = dict(line)
    value["family_id"] = family_map.get(line["id"]) if line["to_scan"] else None
    return value


def reference_families(
    project,
    ready,
    query=None,
    *,
    sort="median_fr",
    order="desc",
    page=1,
    page_size=20,
):
    options = filter_options(query or {})
    options.pop("sweep", None)
    matching = {line["id"] for line in filter_lines(project.lines, **options)}
    family_map = expected_family_map(project, ready)
    items = []
    for timeframe in sorted(ready, key=lambda name: int(name[1:])):
        for family in project.docs[timeframe]["families"]:
            if not any(line_id in matching for line_id in family["line_ids"]):
                continue
            public = {name: family[name] for name in PUBLIC_FAMILY_FIELDS}
            cover = expected_line(
                project.lines_by_id[family["cover_line_id"]],
                family_map,
            )
            items.append({**public, "cover_line": cover})

    def sort_key(item):
        if sort == "timeframe":
            return int(item["timeframe"][1:])
        return item[sort]

    ordered = sorted(items, key=sort_key, reverse=order == "desc")
    total = len(ordered)
    pages = (total + page_size - 1) // page_size if total else 0
    start = (page - 1) * page_size
    return ordered[start : start + page_size], total, pages


def reference_family_lines(
    project,
    ready,
    family_id,
    query=None,
    *,
    sort="median_fr",
    order="desc",
    page=1,
    page_size=20,
):
    timeframe = family_id.split("-", 1)[0]
    family = next(
        item for item in project.docs[timeframe]["families"] if item["id"] == family_id
    )
    family_map = expected_family_map(project, ready)
    lines = [
        expected_line(project.lines_by_id[line_id], family_map)
        for line_id in family["line_ids"]
    ]
    return reference_page(
        lines,
        filter_options(query or {}),
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
    )
