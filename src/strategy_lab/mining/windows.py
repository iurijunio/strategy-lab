from strategy_lab.errors import SlabError


def _parse_time(text: str) -> int:
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes)


def _format_time(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return f"{hours:02d}:{rest:02d}"


def _window_error(
    message: str,
    hint: str,
    file: str | None,
    field: str,
) -> SlabError:
    return SlabError(
        "config_invalid_value",
        message,
        hint,
        file=file,
        field=field,
    )


def window_starts(
    first_entry_time: str,
    last_entry_time: str,
    step_minutes: int,
    *,
    file: str | None = None,
    field: str | None = None,
) -> list[str]:
    first = _parse_time(first_entry_time)
    last = _parse_time(last_entry_time)
    step = int(step_minutes)
    label = field if field is not None else "last_entry_time"
    if last - first < step:
        location = f" in '{file}'" if file is not None else ""
        raise _window_error(
            f"Invalid value for field '{label}'{location}: no window start fits "
            "at least one step before last_entry_time.",
            "Set last_entry_time at least one time step after first_entry_time "
            "or reduce time_step_minutes in the search configuration.",
            file,
            label,
        )
    if (last - first) % step != 0:
        location = f" in '{file}'" if file is not None else ""
        raise _window_error(
            f"Invalid value for field '{label}'{location}: must align with "
            "first_entry_time and time_step_minutes.",
            "Set last_entry_time to first_entry_time plus a multiple of "
            "time_step_minutes.",
            file,
            label,
        )
    return [_format_time(minute) for minute in range(first, last, step)]
