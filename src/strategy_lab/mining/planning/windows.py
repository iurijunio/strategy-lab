from dataclasses import dataclass

from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.time_value import minutes_value


@dataclass(frozen=True, slots=True)
class WindowWarning:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class FittedWindow:
    last_entry_time: str
    forced_close_time: str
    window_starts: tuple[str, ...]
    warnings: tuple[WindowWarning, ...]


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


def _rounded(first: int, value: int, step: int) -> int:
    return first + (value - first) // step * step


def _adjustment(
    field: str,
    configured: int,
    effective: int,
    step: int,
) -> WindowWarning:
    message = (
        f"{field} {_format_time(configured)} is not aligned with "
        f"time_step_minutes {step}; rounded down to {_format_time(effective)}."
    )
    return WindowWarning("window_time_adjusted", message)


def fit_window(
    first_entry_time: str,
    last_entry_time: str,
    forced_close_time: str,
    step_minutes: int,
    *,
    last_file: str | None = None,
    close_file: str | None = None,
) -> FittedWindow:
    first = minutes_value(first_entry_time)
    last = minutes_value(last_entry_time)
    close = minutes_value(forced_close_time)
    step = int(step_minutes)
    effective_last = _rounded(first, last, step)
    if effective_last - first < step:
        location = f" in '{last_file}'" if last_file is not None else ""
        raise _window_error(
            f"Invalid value for field 'last_entry_time'{location}: no window "
            "start fits at least one step before last_entry_time.",
            "Set last_entry_time at least one time step after first_entry_time "
            "or reduce time_step_minutes in the search configuration.",
            last_file,
            "last_entry_time",
        )
    if close < last:
        location = f" in '{close_file}'" if close_file is not None else ""
        raise _window_error(
            f"Invalid value for field 'forced_close_time'{location}: must not "
            "be earlier than last_entry_time.",
            "Set forced_close_time to last_entry_time or later.",
            close_file,
            "forced_close_time",
        )
    effective_close = _rounded(first, close, step)
    starts = tuple(
        _format_time(minute) for minute in range(first, effective_last, step)
    )
    warnings = []
    if effective_last != last:
        warnings.append(_adjustment("last_entry_time", last, effective_last, step))
    if effective_close != close:
        warnings.append(_adjustment("forced_close_time", close, effective_close, step))
    return FittedWindow(
        last_entry_time=_format_time(effective_last),
        forced_close_time=_format_time(effective_close),
        window_starts=starts,
        warnings=tuple(warnings),
    )
