import json
import sys

import pytest

from strategy_lab.cli.main import main


class Terminal:
    def __init__(self, stream, interactive):
        self.stream = stream
        self.interactive = interactive

    def isatty(self):
        return self.interactive

    def __getattr__(self, name):
        return getattr(self.stream, name)


@pytest.mark.parametrize("piped", ["stdin", "stdout"])
def test_panel_needs_an_interactive_terminal(tmp_path, monkeypatch, capsys, piped):
    for name in ("stdin", "stdout"):
        stream = Terminal(getattr(sys, name), interactive=name != piped)
        monkeypatch.setattr(sys, name, stream)
    assert main(["tui"], root=tmp_path) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["code"] == "usage_error"


def test_panel_opens_with_the_project_root(tmp_path, monkeypatch, capsys):
    opened = []
    for name in ("stdin", "stdout"):
        stream = Terminal(getattr(sys, name), interactive=True)
        monkeypatch.setattr(sys, name, stream)
    monkeypatch.setattr("strategy_lab.tui.app.run_tui", opened.append)
    assert main(["tui"], root=tmp_path) == 0
    assert opened == [tmp_path]
    assert capsys.readouterr().out == ""
