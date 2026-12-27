WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def minute_of_day(text):
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes)


def line_index(line):
    return int(line["id"].split("-")[1])


def sort_key(line, column):
    if column == "round":
        return line["round"]
    if column == "timeframe":
        return int(line["timeframe"][1:])
    if column in ("direction", "stop_type", "exit_mode"):
        return line[column]
    if column == "stop":
        rank = 0 if line["stop_type"] == "points" else 1
        return (rank, float(line["stop"]))
    if column == "target":
        return float(line["target"])
    if column == "window.start":
        return minute_of_day(line["window"]["start"])
    if column == "window.end":
        return minute_of_day(line["window"]["end"])
    if column == "weekdays":
        return tuple(day in line["weekdays"] for day in WEEKDAYS)
    if column in (
        "trades",
        "net",
        "drawdown",
        "best_fr",
        "median_fr",
        "members",
    ):
        return line[column]
    if column.startswith("parameters."):
        return line["parameters"][column.split(".", 1)[1]]
    raise AssertionError(column)


def filter_lines(
    lines,
    *,
    round_number=None,
    timeframes=None,
    direction=None,
    weekdays=None,
    start_from=None,
    end_until=None,
    min_fr=None,
    min_trades=None,
    min_net=None,
    sweep=None,
):
    result = []
    for line in lines:
        if round_number is not None and line["round"] != round_number:
            continue
        if timeframes is not None and line["timeframe"] not in timeframes:
            continue
        if direction is not None and line["direction"] != direction:
            continue
        if weekdays is not None and not set(weekdays) <= set(line["weekdays"]):
            continue
        if start_from is not None:
            start = minute_of_day(line["window"]["start"])
            if start < minute_of_day(start_from):
                continue
        if end_until is not None:
            end = minute_of_day(line["window"]["end"])
            if end > minute_of_day(end_until):
                continue
        if min_fr is not None and line["best_fr"] < min_fr:
            continue
        if min_trades is not None and line["trades"] < min_trades:
            continue
        if min_net is not None and line["net"] < min_net:
            continue
        if sweep is True and not line["to_scan"]:
            continue
        result.append(line)
    return result


def reference_page(
    lines,
    options,
    *,
    sort="median_fr",
    order="desc",
    page=1,
    page_size=20,
):
    filtered = filter_lines(lines, **options)
    ordered = sorted(filtered, key=lambda line: (line["round"], line_index(line)))
    descending = order == "desc"
    if sort.startswith("parameters."):
        name = sort.split(".", 1)[1]
        present = [line for line in ordered if name in line["parameters"]]
        missing = [line for line in ordered if name not in line["parameters"]]
        present.sort(key=lambda line: line["parameters"][name], reverse=descending)
        ordered = present + missing
    else:
        ordered.sort(key=lambda line: sort_key(line, sort), reverse=descending)
    total = len(ordered)
    pages = (total + page_size - 1) // page_size if total else 0
    start = (page - 1) * page_size
    return ordered[start : start + page_size], total, pages


def query_items(**values):
    items = []
    for name in (
        "round",
        "timeframe",
        "direction",
        "weekdays",
        "start_from",
        "end_until",
        "min_fr",
        "min_trades",
        "min_net",
        "sweep",
        "sort",
        "order",
        "page",
        "page_size",
    ):
        if name in values and values[name] is not None:
            items.append((name, str(values[name])))
    return items
