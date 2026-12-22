from datetime import datetime

import pytest

from strategy_lab.cli import candles_command
from strategy_lab.errors import SlabError


def test_huge_holdout_does_not_hide_other_instruments(run, env):
    root = env.make_project()
    env.add_sheet(root, "beta", {**env.beta_sheet, "holdout_months": 30000})
    rows = [env.row(datetime(2024, 1, 10, 9, 0), "BETA$P")]
    env.write_source(root, "BETA_P", 2024, rows)
    env.ok(run, ["candles", "import", "beta"], root)
    payload = env.ok(run, ["candles", "list"], root)
    alpha, beta = payload["instruments"]
    assert alpha == env.list_item("alpha", months=6)
    assert (beta["count"], beta["cut"], beta["error"]) == (
        1,
        None,
        "holdout_unavailable",
    )


@pytest.mark.parametrize("action", [["list"], ["verify", "alpha"], ["delete", "alpha"]])
def test_commands_refuse_blocked_data_path(run, env, monkeypatch, action):
    root = env.make_project()

    def refuse(path):
        raise SlabError("data_path_unusable", "blocked", "move")

    monkeypatch.setattr(candles_command, "check_data_path", refuse)
    env.fail(run, ["candles", *action], root, "data_path_unusable")
