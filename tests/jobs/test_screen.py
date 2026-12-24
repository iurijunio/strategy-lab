from dataclasses import dataclass

from strategy_lab.jobs.screen.model import RoundLine, TaskScreen
from strategy_lab.jobs.screen.render import render_screen
from strategy_lab.jobs.screen.terminal import TerminalScreen


def sample(**changes):
    values = {
        "task_id": 7,
        "strategy": "channel_breakout",
        "instrument": "alpha",
        "state": "running",
        "result_folder": "searches/alpha/channel_breakout/0007_2026-12-24",
        "folder_bytes": 1536,
        "memory_bytes": 512 * 1024 * 1024,
        "memory_limit_mb": 1024,
        "current_round": 2,
        "total_rounds": 4,
        "current_tests": 40,
        "tests_ceiling": 1000,
        "find_count": 3,
        "min_fr": 5.0,
        "elapsed_seconds": 12.5,
        "estimate_seconds": 75.0,
        "finished_rounds": (RoundLine(1, 100, 2, 10.0, "limit"),),
        "warnings": ("source_not_found: missing source",),
    }
    values.update(changes)
    return TaskScreen(**values)


def test_render_screen_shows_every_required_value():
    text = render_screen([sample()], 120)
    for expected in (
        "7",
        "channel_breakout",
        "alpha",
        "running",
        "searches/alpha/channel_breakout/0007_2026-12-24",
        "1.5 KB",
        "512.0/1024 MB",
        "2/4",
        "40/1000",
        "3",
        "5.0",
        "00:00:12",
        "00:01:15",
        "limit",
        "source_not_found",
    ):
        assert expected in text, expected


def test_render_screen_without_finished_round_says_estimate_unavailable():
    task = sample(
        estimate_seconds=None,
        elapsed_seconds=0.0,
        finished_rounds=(),
        current_tests=0,
    )
    text = render_screen([task], 120)
    assert "not available yet" in text
    assert "elapsed: 00:00:00" in text


def test_render_screen_changes_when_configuration_values_change():
    first = render_screen([sample()], 120)
    changed = render_screen(
        [
            sample(
                min_fr=2.5,
                tests_ceiling=200,
                total_rounds=9,
                memory_limit_mb=2048,
            )
        ],
        120,
    )
    assert first != changed
    for value in (
        "min FR 5.0",
        "tests: 40/1000",
        "round: 2/4",
        "512.0/1024 MB",
    ):
        assert value in first
        assert value not in changed
    for value in (
        "min FR 2.5",
        "tests: 40/200",
        "round: 2/9",
        "512.0/2048 MB",
    ):
        assert value in changed


def test_render_screen_fits_narrow_terminal_and_multiple_tasks():
    first = sample(
        task_id=1,
        result_folder="searches/alpha/channel_breakout/0001_2026-12-24",
    )
    second = sample(task_id=2, instrument="beta", state="paused")
    text = render_screen([first, second], 36)
    lines = text.splitlines()
    assert all(len(line) <= 36 for line in lines)
    assert any("1" in line and "channel_breakout" in line for line in lines)
    assert any("2" in line and "beta" in line for line in lines)
    assert any("paused" in line for line in lines)
    assert any("memory" in line for line in lines)
    assert any("left" in line or "estimate" in line for line in lines)


def test_terminal_width_uses_the_drawn_stream_with_current_fallback(monkeypatch):
    import os

    import strategy_lab.jobs.screen.terminal as terminal

    class Stream:
        def isatty(self):
            return True

        def fileno(self):
            return 2

    monkeypatch.setattr(
        os,
        "get_terminal_size",
        lambda fd: (
            os.terminal_size((37, 24)) if fd == 2 else os.terminal_size((100, 24))
        ),
    )
    monkeypatch.setattr(
        terminal.shutil,
        "get_terminal_size",
        lambda fallback: os.terminal_size((81, 24)),
    )
    assert terminal.TerminalScreen(Stream()).width == 37

    class PlainStream:
        def isatty(self):
            return True

    assert terminal.TerminalScreen(PlainStream()).width == 81


def test_terminal_width_falls_back_for_zero_columns_and_none_fileno(monkeypatch):
    import os

    import strategy_lab.jobs.screen.terminal as terminal

    class Stream:
        def isatty(self):
            return True

        def fileno(self):
            return 2

    monkeypatch.setattr(
        os,
        "get_terminal_size",
        lambda fd: os.terminal_size((0, 24)),
    )
    monkeypatch.setattr(
        terminal.shutil,
        "get_terminal_size",
        lambda fallback: os.terminal_size((81, 24)),
    )
    assert terminal.TerminalScreen(Stream()).width == 81

    class NoneFileno:
        def isatty(self):
            return True

        def fileno(self):
            return None

    def size_or_type_error(fd):
        if fd is None:
            raise TypeError("fileno must be an integer")
        return os.terminal_size((0, 24))

    monkeypatch.setattr(os, "get_terminal_size", size_or_type_error)
    assert terminal.TerminalScreen(NoneFileno()).width == 81

    monkeypatch.setattr(
        terminal.shutil,
        "get_terminal_size",
        lambda fallback: os.terminal_size((0, 24)),
    )
    assert terminal.TerminalScreen(NoneFileno()).width > 0


def test_terminal_draws_only_on_terminal_and_updates_in_place():
    class Stream:
        def __init__(self, terminal):
            self.terminal = terminal
            self.written = []

        def isatty(self):
            return self.terminal

        def write(self, text):
            self.written.append(text)

        def flush(self):
            pass

        def getvalue(self):
            return "".join(self.written)

    quiet = Stream(False)
    screen = TerminalScreen(quiet)
    assert quiet.getvalue() == ""
    screen.draw("first\nsecond\n")
    assert quiet.getvalue() == ""
    assert screen.enabled is False

    live = Stream(True)
    screen = TerminalScreen(live)
    assert screen.enabled is True
    screen.draw("first\nsecond\n")
    assert live.getvalue() == "first\nsecond\n"
    screen.draw("third\n")
    assert "\x1b[2F\x1b[Jthird\n" in live.getvalue()
    assert live.getvalue().startswith("first\nsecond\n\x1b[2F\x1b[J")
