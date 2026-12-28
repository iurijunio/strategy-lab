import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

import strategy_lab.strategies as strategy_registry
from strategy_lab.cli.main import main
from strategy_lab.config.paths import project_root
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy


def project_copy(tmp_path):
    root = tmp_path / "project"
    source = project_root() / "configs" / "defaults"
    shutil.copytree(source, root / "configs" / "defaults")
    return root


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def run(capsys):
    def invoke(argv, root):
        code = main(argv, root)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return invoke


def test_search_results_huge_integer_arguments_are_usage_error(tmp_path, run):
    huge = "9" * 4301
    for argv in (
        ["search", "results", "1", "--page", huge],
        ["search", "results", "1", "--round", huge],
        ["search", "results", "1", "--page-size", huge],
    ):
        code, out, err = run(argv, tmp_path)
        assert code == 2
        assert out == ""
        payload = json.loads(err)
        assert payload["code"] == "usage_error"
        assert payload["message"] and payload["hint"]


def test_search_plan_answers_without_candles(tmp_path, run):
    root = project_copy(tmp_path)
    code, out, err = run(["search", "plan", "channel_breakout", "win"], root)
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload["total_rounds"] == 182
    assert payload["total_combinations"] == sum(
        item["combinations"] for item in payload["rounds"]
    )
    assert len(payload["rounds"]) == 182
    first = payload["rounds"][0]
    assert set(first) >= {"key", "options", "combinations"}
    assert first["key"] == "M1:long:points:stop_multiple:opposite_signal"
    assert list(first["options"])[:3] == [
        "channel_period",
        "offset_ticks",
        "min_width_points",
    ]
    assert len(payload["removed"]) == 2
    for item in payload["removed"]:
        assert item["reason"]
        assert item["rounds_removed"] == 26
        assert item["combination"]["exit_mode"] == "reverse"
    assert not (root / "data").exists()


def test_search_plan_unknown_strategy_is_json_error(tmp_path, run):
    root = project_copy(tmp_path)
    code, out, err = run(["search", "plan", "missing", "win"], root)
    assert code == 1
    assert out == ""
    payload = json.loads(err)
    assert payload["code"] == "strategy_not_found"
    assert payload["message"] and payload["hint"]


def install_reserved_strategy(monkeypatch, reserved):
    strategy = Strategy(
        name="reserved_probe",
        label="Reserved probe",
        params=(
            ParamSpec(
                name=reserved,
                label="Reserved",
                kind="signal",
                type="int",
                min=1,
                max=None,
                default=1,
                step=1,
                step_mode="fixed",
            ),
        ),
        warmup=lambda values: 0,
        signal=lambda *args: None,
    )

    class Info:
        name = "reserved_probe"

    monkeypatch.setattr(
        strategy_registry.pkgutil,
        "iter_modules",
        lambda path: [Info()],
    )
    monkeypatch.setattr(
        strategy_registry.importlib,
        "import_module",
        lambda name: SimpleNamespace(
            declaration=strategy, build_strategy=lambda: strategy
        ),
    )


def test_search_plan_reserved_strategy_parameter_is_json_error(
    tmp_path, run, monkeypatch
):
    root = project_copy(tmp_path)
    install_reserved_strategy(monkeypatch, "stop")
    code, out, err = run(["search", "plan", "reserved_probe", "win"], root)
    assert code == 1
    assert out == ""
    assert "Traceback" not in err
    payload = json.loads(err)
    assert payload["code"] == "strategy_invalid"
    assert "reserved_probe" in payload["message"]
    assert "stop" in payload["message"]
    assert payload["hint"]


def test_search_plan_config_error_has_file_and_field(tmp_path, run):
    root = project_copy(tmp_path)
    win = json.loads(
        (root / "configs" / "defaults" / "instruments" / "win.json").read_text(
            encoding="utf-8"
        )
    )
    old = {
        key: value
        for key, value in win.items()
        if key
        not in {
            "timeframes",
            "trading_days",
            "first_entry_time",
            "last_entry_time",
            "forced_close_time",
            "stop_points",
        }
    }
    old.update({"source_folder": "BETA_N", "source_symbol": "BETA$N"})
    write_json(root / "configs" / "defaults" / "instruments" / "beta.json", old)
    code, out, err = run(["search", "plan", "channel_breakout", "beta"], root)
    assert code == 1
    assert out == ""
    payload = json.loads(err)
    assert payload["code"] == "config_invalid_value"
    assert payload["file"] == "configs/defaults/instruments/beta.json"
    assert payload["field"] == "timeframes"
    assert payload["message"] and payload["hint"]


def test_search_plan_and_start_share_rounded_time_warnings(tmp_path, run):
    root = project_copy(tmp_path)
    write_json(
        root / "configs" / "instruments" / "win.json",
        {"last_entry_time": "17:50", "forced_close_time": "18:10"},
    )
    code, out, err = run(["search", "plan", "channel_breakout", "win"], root)
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert len(payload["warnings"]) == 2
    assert "last_entry_time" in payload["warnings"][0]["message"]
    assert "17:50" in payload["warnings"][0]["message"]
    assert "17:30" in payload["warnings"][0]["message"]
    assert "30" in payload["warnings"][0]["message"]
    assert "forced_close_time" in payload["warnings"][1]["message"]
    assert "18:10" in payload["warnings"][1]["message"]
    assert "18:00" in payload["warnings"][1]["message"]
    code, out, err = run(["search", "start", "channel_breakout", "win"], root)
    assert (code, err) == (0, "")
    started = json.loads(out)
    assert started["warnings"] == payload["warnings"]
